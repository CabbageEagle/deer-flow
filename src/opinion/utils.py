# Copyright (c) 2025 Bytedance Ltd. and/or its affiliates
# SPDX-License-Identifier: MIT

import difflib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

OPINION_KEYWORDS = {
    "舆情",
    "舆论",
    "口碑",
    "负面",
    "爆料",
    "热搜",
    "微博",
    "小红书",
    "opinion monitor",
    "opinion",
}


def detect_opinion_mode(text: str) -> bool:
    lowered = (text or "").lower()
    return any(keyword in lowered for keyword in OPINION_KEYWORDS)


def extract_topic(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(
        r"(舆情研究|舆情|舆论|口碑|负面|热搜|爆料|opinion monitor|opinion)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"[，。,:：;；\n]+", " ", cleaned).strip()
    return cleaned or text.strip()


def parse_time_range(text: str, default_days: int = 7) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    lowered = text.lower() if text else ""
    relative_match = re.search(r"近(\d+)\s*天|最近(\d+)\s*天|(\d+)\s*天内", lowered)
    if relative_match:
        days = next(
            int(val) for val in relative_match.groups() if val and val.isdigit()
        )
        start = now - timedelta(days=days)
        return {"start": start.date().isoformat(), "end": now.date().isoformat()}

    date_range_match = re.search(
        r"(\d{4}-\d{2}-\d{2})\s*[~至\-]\s*(\d{4}-\d{2}-\d{2})",
        lowered,
    )
    if date_range_match:
        return {"start": date_range_match.group(1), "end": date_range_match.group(2)}

    start = now - timedelta(days=default_days)
    return {"start": start.date().isoformat(), "end": now.date().isoformat()}


def normalize_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def ensure_item_schema(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "platform": item.get("platform", ""),
        "type": item.get("type", "post"),
        "id": item.get("id", ""),
        "parent_id": item.get("parent_id"),
        "author": item.get("author"),
        "created_at": item.get("created_at"),
        "url": item.get("url", ""),
        "text": item.get("text", ""),
        "metrics": item.get("metrics", {"likes": 0, "comments": 0, "shares": 0, "views": 0}),
        "media": item.get("media", []),
        "query": item.get("query", ""),
        "fetched_at": item.get("fetched_at", ""),
        "raw": item.get("raw", {}),
    }


def normalize_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in items:
        cleaned = ensure_item_schema(dict(item))
        cleaned["text"] = normalize_text(cleaned.get("text", ""))
        normalized.append(cleaned)
    return normalized


def dedupe_items(
    items: list[dict[str, Any]], similarity_threshold: float = 0.9
) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for item in items:
        url = item.get("url")
        if url and url in seen_urls:
            continue
        text = item.get("text") or ""
        is_duplicate = False
        for existing in deduped:
            existing_text = existing.get("text") or ""
            ratio = difflib.SequenceMatcher(
                None, text[:500], existing_text[:500]
            ).ratio()
            if ratio >= similarity_threshold:
                is_duplicate = True
                break
        if is_duplicate:
            continue
        if url:
            seen_urls.add(url)
        deduped.append(item)

    return deduped


def build_evidence_list(
    clusters: list[dict[str, Any]], items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    item_map = {item.get("id"): item for item in items}
    evidence: list[dict[str, Any]] = []
    for cluster in clusters:
        representative_ids = [
            entry.get("item_id")
            for entry in cluster.get("representative_evidence", [])
            if isinstance(entry, dict) and entry.get("item_id")
        ]
        item_ids = cluster.get("item_ids", []) or representative_ids
        for item_id in item_ids:
            item = item_map.get(item_id)
            if not item:
                continue
            evidence.append(
                {
                    "claim_id": cluster.get("id"),
                    "section": cluster.get("label"),
                    "url": item.get("url"),
                    "quote": (item.get("text") or "")[:200],
                    "platform": item.get("platform"),
                    "created_at": item.get("created_at"),
                    "metrics": item.get("metrics", {}),
                    "fetched_at": item.get("fetched_at"),
                }
            )
    return evidence


def get_latest_user_text(messages: list[Any]) -> str:
    for message in reversed(messages or []):
        if _is_user_message(message):
            content = _get_message_content(message)
            if content:
                return content
    return ""


def _get_message_content(message: Any) -> str:
    if isinstance(message, dict):
        return message.get("content", "")
    return getattr(message, "content", "")


def _is_user_message(message: Any) -> bool:
    if isinstance(message, dict):
        role = (message.get("role") or "").lower()
        if role in {"user", "human"}:
            return True
        if role in {"assistant", "system"}:
            return False
        return False

    message_type = (getattr(message, "type", "") or "").lower()
    if message_type == "human":
        return True

    role_attr = getattr(message, "role", None)
    if isinstance(role_attr, str) and role_attr.lower() in {"user", "human"}:
        return True

    additional_role = getattr(message, "additional_kwargs", {}).get("role")
    if isinstance(additional_role, str) and additional_role.lower() in {
        "user",
        "human",
    }:
        return True

    return False


def is_topic_too_broad(topic: str) -> bool:
    if not topic:
        return True
    stripped = re.sub(r"\s+", "", topic)
    return len(stripped) < 2 or stripped in {"舆情", "舆论", "口碑"}


def default_opinion_plan(
    topic: str,
    max_posts: int = 50,
    max_comments: int = 50,
) -> dict[str, Any]:
    return {
        "queries": {
            "primary": [topic] if topic else [],
            "expanded": [f"{topic} 质量", f"{topic} 争议"] if topic else [],
            "counter": [f"{topic} 澄清", f"{topic} 反转"] if topic else [],
        },
        "collection": {
            "weibo": {
                "max_posts": max_posts,
                "max_comments_per_post": max_comments,
                "sort": "hot",
            },
            "xiaohongshu": {
                "max_posts": max_posts,
                "max_comments_per_post": max_comments,
                "sort": "hot",
            },
        },
        "analysis": {
            "dedupe": {"enabled": True, "similarity_threshold": 0.9},
            "clustering": {"enabled": True, "target_clusters": 6},
            "sentiment_risk": {"enabled": True},
        },
        "report_template": [
            "overview",
            "timeline",
            "clusters",
            "sentiment_risk",
            "anti_echo",
            "recommendations",
            "appendix",
            "uncertainty",
        ],
        "guardrails": {
            "rate_limit_rps": 0.5,
            "respect_robots": True,
            "no_auth_bypass": True,
        },
    }


def normalize_opinion_plan(
    plan: dict[str, Any],
    topic: str,
    max_posts: int,
    max_comments: int,
) -> dict[str, Any]:
    defaults = default_opinion_plan(topic, max_posts, max_comments)
    merged = {**defaults, **(plan or {})}
    merged["queries"] = {**defaults["queries"], **merged.get("queries", {})}
    merged["collection"] = {**defaults["collection"], **merged.get("collection", {})}
    merged["analysis"] = {**defaults["analysis"], **merged.get("analysis", {})}
    merged["guardrails"] = {**defaults["guardrails"], **merged.get("guardrails", {})}
    merged["report_template"] = merged.get("report_template") or defaults[
        "report_template"
    ]
    return merged


def build_cluster_evidence(
    cluster: dict[str, Any], items: list[dict[str, Any]], max_items: int = 5
) -> list[dict[str, Any]]:
    item_map = {item.get("id"): item for item in items}
    evidence_entries: list[dict[str, Any]] = []
    for item_id in (cluster.get("item_ids", []) or [])[:max_items]:
        item = item_map.get(item_id)
        if not item:
            continue
        evidence_entries.append(
            {
                "item_id": item_id,
                "platform": item.get("platform"),
                "created_at": item.get("created_at"),
                "metrics": item.get("metrics", {}),
                "url": item.get("url"),
                "quote": (item.get("text") or "")[:200],
            }
        )
    return evidence_entries


def format_report_with_evidence(
    report_markdown: str,
    evidence: list[dict[str, Any]],
    collection_logs: list[str],
) -> str:
    report_markdown = report_markdown or ""
    evidence_lines = []
    for idx, entry in enumerate(evidence, 1):
        metrics = entry.get("metrics", {})
        metrics_str = (
            f"likes={metrics.get('likes', 0)}, comments={metrics.get('comments', 0)}, "
            f"shares={metrics.get('shares', 0)}, views={metrics.get('views', 0)}"
        )
        evidence_lines.append(
            (
                f"- [E{idx}] 平台: {entry.get('platform')} | 时间: {entry.get('created_at')} | "
                f"互动: {metrics_str} | 链接: {entry.get('url')} | 摘录: {entry.get('quote')}"
            )
        )
    appendix = "\n\n## Appendix: Evidence List\n" + "\n".join(evidence_lines)

    uncertainty_section = "\n\n## 不确定性与偏差\n"
    if collection_logs:
        uncertainty_section += "\n".join(f"- {log}" for log in collection_logs)
    else:
        uncertainty_section += (
            "- 数据来源仅限公开页面，评论/互动数据可能不完整。\n"
            "- 搜索结果偏向热帖与可检索页面，存在样本偏差。\n"
        )

    return report_markdown + uncertainty_section + appendix
