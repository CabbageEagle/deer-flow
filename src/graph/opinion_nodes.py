# Copyright (c) 2025 Bytedance Ltd. and/or its affiliates
# SPDX-License-Identifier: MIT

import json
import logging
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, interrupt

from src.config.agents import AGENT_LLM_MAP
from src.config.configuration import Configuration
from src.llms.llm import get_llm_by_type
from src.opinion.connectors import ConnectorConfig, WeiboConnector, XiaohongshuConnector
from src.opinion.utils import (
    build_evidence_list,
    build_cluster_evidence,
    dedupe_items,
    detect_opinion_mode,
    extract_topic,
    format_report_with_evidence,
    get_latest_user_text,
    is_topic_too_broad,
    normalize_items,
    normalize_opinion_plan,
    parse_time_range,
)
from src.prompts.template import apply_prompt_template
from src.utils.json_utils import repair_json_output

from .types import State

logger = logging.getLogger(__name__)


def _append_status_message(state: State, content: str) -> list:
    messages = list(state.get("messages", []) or [])
    messages.append(AIMessage(content=content, name="opinion_monitor"))
    return messages


def opinion_coordinator_node(
    state: State, config: RunnableConfig
) -> Command[
    Literal[
        "planner",
        "background_investigator",
        "opinion_planner",
        "__end__",
    ]
]:
    configurable = Configuration.from_runnable_config(config)
    latest_text = get_latest_user_text(state.get("messages", []))
    research_topic = state.get("research_topic", "")
    source_text = latest_text or research_topic

    if not detect_opinion_mode(source_text):
        goto = state.get("post_coordinator_goto") or "planner"
        return Command(
            update={
                "mode": "research",
                "post_coordinator_goto": None,
                "resources": configurable.resources,
            },
            goto=goto,
        )

    topic = extract_topic(source_text)
    time_range = parse_time_range(source_text)

    if is_topic_too_broad(topic):
        clarification = interrupt(
            "请提供更具体的舆情研究话题（品牌/事件/关键词），可选时间范围（如最近7天）。"
        )
        if clarification:
            topic = extract_topic(str(clarification))
            time_range = parse_time_range(str(clarification))

    return Command(
        update={
            "messages": _append_status_message(
                state, f"进入舆情研究模式：{topic}"
            ),
            "mode": "opinion_monitor",
            "opinion_topic": topic,
            "opinion_time_range": time_range,
            "opinion_platforms": ["weibo", "xiaohongshu"],
            "resources": configurable.resources,
            "post_coordinator_goto": None,
        },
        goto="opinion_planner",
    )


def opinion_planner_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Opinion planner node running.")
    configurable = Configuration.from_runnable_config(config)
    messages = apply_prompt_template(
        "opinion_planner",
        {
            "messages": [
                HumanMessage(
                    content=(
                        "生成舆情监测计划 JSON。"
                        f" 主题: {state.get('opinion_topic')}"
                        f" 时间范围: {state.get('opinion_time_range')}"
                    )
                )
            ],
            "topic": state.get("opinion_topic"),
            "time_range": state.get("opinion_time_range"),
            "max_posts_per_platform": state.get("max_posts_per_platform", 50),
            "max_comments_per_post": state.get("max_comments_per_post", 50),
        },
        configurable,
        state.get("locale", "zh-CN"),
    )
    response = get_llm_by_type(AGENT_LLM_MAP["planner"]).invoke(messages)
    plan_content = response.content or ""
    try:
        plan_json = json.loads(repair_json_output(plan_content))
    except json.JSONDecodeError:
        logger.warning("Failed to parse opinion plan JSON, using defaults.")
        plan_json = {}

    plan_json = normalize_opinion_plan(
        plan_json,
        state.get("opinion_topic"),
        state.get("max_posts_per_platform", 50),
        state.get("max_comments_per_post", 50),
    )

    return Command(
        update={
            "messages": _append_status_message(state, "舆情监测计划已生成。"),
            "opinion_plan": plan_json,
            "plan": plan_json,
        },
        goto="weibo_collector",
    )


def _collect_platform(
    state: State, platform: str
) -> tuple[list[dict], list[str]]:
    plan = state.get("opinion_plan") or {}
    guardrails = plan.get("guardrails", {})
    rate_limit_rps = guardrails.get("rate_limit_rps", 0.5)
    collection = plan.get("collection", {}).get(platform, {})
    max_posts = collection.get("max_posts", state.get("max_posts_per_platform", 50))
    max_comments = collection.get(
        "max_comments_per_post", state.get("max_comments_per_post", 50)
    )
    time_range = state.get("opinion_time_range", {})

    config = ConnectorConfig(
        platform=platform,
        max_posts=max_posts,
        max_comments_per_post=max_comments,
        rate_limit_rps=rate_limit_rps,
        time_range=time_range,
    )
    connector = (
        WeiboConnector(config) if platform == "weibo" else XiaohongshuConnector(config)
    )
    queries = []
    queries += plan.get("queries", {}).get("primary", []) or []
    queries += plan.get("queries", {}).get("expanded", []) or []
    queries += plan.get("queries", {}).get("counter", []) or []
    queries += state.get("additional_queries", []) or []
    queries = [query for query in queries if query]
    return connector.collect(queries)


def weibo_collector_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Weibo collector running.")
    items, logs = _collect_platform(state, "weibo")
    raw_items = list(state.get("raw_items", []) or [])
    raw_items.extend(items)
    collection_logs = list(state.get("collection_logs", []) or [])
    collection_logs.extend(logs)
    return Command(
        update={
            "messages": _append_status_message(
                state, f"微博采集完成，新增 {len(items)} 条。"
            ),
            "raw_items": raw_items,
            "collection_logs": collection_logs,
        },
        goto="xhs_collector",
    )


def xhs_collector_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Xiaohongshu collector running.")
    items, logs = _collect_platform(state, "xiaohongshu")
    raw_items = list(state.get("raw_items", []) or [])
    raw_items.extend(items)
    collection_logs = list(state.get("collection_logs", []) or [])
    collection_logs.extend(logs)
    return Command(
        update={
            "messages": _append_status_message(
                state, f"小红书采集完成，新增 {len(items)} 条。"
            ),
            "raw_items": raw_items,
            "collection_logs": collection_logs,
        },
        goto="normalize_dedupe",
    )


def normalize_dedupe_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Normalizing and deduplicating.")
    plan = state.get("opinion_plan") or {}
    similarity_threshold = (
        plan.get("analysis", {})
        .get("dedupe", {})
        .get("similarity_threshold", 0.9)
    )
    normalized = normalize_items(state.get("raw_items", []))
    deduped = dedupe_items(normalized, similarity_threshold)
    return Command(
        update={
            "messages": _append_status_message(
                state,
                f"归一化与去重完成：{len(normalized)} -> {len(deduped)}",
            ),
            "normalized_items": deduped,
        },
        goto="insight_cluster",
    )


def insight_cluster_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Clustering insights.")
    configurable = Configuration.from_runnable_config(config)
    items = state.get("normalized_items", [])
    messages = apply_prompt_template(
        "opinion_cluster",
        {
            "messages": [
                HumanMessage(
                    content="请对以下舆情内容进行主题/观点聚类，并返回 JSON。"
                )
            ],
            "items": items,
        },
        configurable,
        state.get("locale", "zh-CN"),
    )
    response = get_llm_by_type(AGENT_LLM_MAP["analyst"]).invoke(messages)
    clusters = []
    try:
        cluster_json = json.loads(repair_json_output(response.content or ""))
        clusters = cluster_json.get(
            "clusters", cluster_json if isinstance(cluster_json, list) else []
        )
    except json.JSONDecodeError:
        logger.warning("Failed to parse cluster output JSON.")

    for cluster in clusters:
        if not isinstance(cluster, dict):
            continue
        cluster.setdefault("stance_distribution", {})
        cluster.setdefault("key_points", [])
        if not cluster.get("representative_evidence"):
            cluster["representative_evidence"] = build_cluster_evidence(
                cluster, items, max_items=8
            )

    evidence = build_evidence_list(clusters, items)

    return Command(
        update={
            "messages": _append_status_message(state, "主题/观点聚类完成。"),
            "clusters": clusters,
            "evidence": evidence,
        },
        goto="sentiment_risk",
    )


def sentiment_risk_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Sentiment and risk analysis.")
    configurable = Configuration.from_runnable_config(config)
    messages = apply_prompt_template(
        "opinion_sentiment",
        {
            "messages": [HumanMessage(content="请基于聚类结果进行情绪与风险分析。")],
            "clusters": state.get("clusters", []),
            "items": state.get("normalized_items", []),
        },
        configurable,
        state.get("locale", "zh-CN"),
    )
    response = get_llm_by_type(AGENT_LLM_MAP["analyst"]).invoke(messages)
    sentiment = {}
    risks = []
    try:
        sentiment_json = json.loads(repair_json_output(response.content or ""))
        sentiment = sentiment_json.get("sentiment", sentiment_json)
        risks = sentiment_json.get("risks", [])
    except json.JSONDecodeError:
        logger.warning("Failed to parse sentiment output JSON.")

    for risk in risks:
        if isinstance(risk, dict):
            risk.setdefault("evidence_ids", [])

    return Command(
        update={
            "messages": _append_status_message(state, "情绪与风险分析完成。"),
            "sentiment": sentiment,
            "risks": risks,
        },
        goto="anti_echo_forum",
    )


def anti_echo_forum_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Anti-echo forum analysis.")
    configurable = Configuration.from_runnable_config(config)
    messages = apply_prompt_template(
        "opinion_forum",
        {
            "messages": [HumanMessage(content="生成正反方辩论与补证据清单。")],
            "clusters": state.get("clusters", []),
            "sentiment": state.get("sentiment", {}),
            "risks": state.get("risks", []),
        },
        configurable,
        state.get("locale", "zh-CN"),
    )
    response = get_llm_by_type(AGENT_LLM_MAP["analyst"]).invoke(messages)
    forum = {}
    try:
        forum = json.loads(repair_json_output(response.content or ""))
    except json.JSONDecodeError:
        logger.warning("Failed to parse forum output JSON.")

    missing_queries = []
    if isinstance(forum, dict):
        moderator = forum.get("moderator", {})
        missing_queries = moderator.get("missing_evidence_queries", [])
    collection_round = state.get("collection_round", 0)
    needs_more = bool(missing_queries) and collection_round < 1

    return Command(
        update={
            "messages": _append_status_message(state, "去茧房辩论完成。"),
            "forum": forum,
            "additional_queries": missing_queries if needs_more else [],
            "collection_round": collection_round + 1 if needs_more else collection_round,
        },
        goto="weibo_collector" if needs_more else "opinion_reporter",
    )


def opinion_reporter_node(state: State, config: RunnableConfig) -> Command:
    logger.info("Opinion reporter generating report.")
    configurable = Configuration.from_runnable_config(config)
    evidence = state.get("evidence", [])
    messages = apply_prompt_template(
        "opinion_reporter",
        {
            "messages": [
                HumanMessage(
                    content=(
                        "请生成舆情研究报告（Markdown）。"
                        "需要引用证据列表，并给出附录。"
                    )
                )
            ],
            "topic": state.get("opinion_topic"),
            "time_range": state.get("opinion_time_range"),
            "platforms": state.get("opinion_platforms"),
            "clusters": state.get("clusters", []),
            "sentiment": state.get("sentiment", {}),
            "risks": state.get("risks", []),
            "forum": state.get("forum", {}),
            "evidence": evidence,
            "collection_logs": state.get("collection_logs", []),
        },
        configurable,
        state.get("locale", "zh-CN"),
    )
    response = get_llm_by_type(AGENT_LLM_MAP["reporter"]).invoke(messages)
    report_markdown = format_report_with_evidence(
        response.content or "",
        evidence,
        state.get("collection_logs", []),
    )

    return Command(
        update={
            "messages": _append_status_message(state, "舆情报告生成完成。"),
            "report_markdown": report_markdown,
            "final_report": report_markdown,
            "artifacts": {"evidence_json": evidence},
        },
        goto="__end__",
    )
