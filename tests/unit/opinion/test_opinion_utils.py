# Copyright (c) 2025 Bytedance Ltd. and/or its affiliates
# SPDX-License-Identifier: MIT

from src.opinion.utils import (
    format_report_with_evidence,
    normalize_items,
    normalize_opinion_plan,
)


def test_normalize_opinion_plan_required_fields():
    plan = normalize_opinion_plan({}, topic="示例品牌", max_posts=30, max_comments=10)
    assert "queries" in plan
    assert "collection" in plan
    assert "analysis" in plan
    assert "guardrails" in plan
    assert "report_template" in plan
    assert "weibo" in plan["collection"]
    assert "xiaohongshu" in plan["collection"]


def test_normalize_items_schema_complete():
    items = normalize_items(
        [
            {
                "platform": "weibo",
                "id": "1",
                "url": "https://weibo.com/1",
                "text": "测试内容",
            }
        ]
    )
    item = items[0]
    assert item["platform"] == "weibo"
    assert item["metrics"]["likes"] == 0
    assert "fetched_at" in item
    assert "raw" in item


def test_format_report_with_evidence_includes_fields():
    report = "## Overview\n结论"
    evidence = [
        {
            "platform": "weibo",
            "created_at": "2025-01-01",
            "metrics": {"likes": 1, "comments": 2, "shares": 3, "views": 4},
            "url": "https://weibo.com/1",
            "quote": "示例引用",
        }
    ]
    output = format_report_with_evidence(report, evidence, ["log entry"])
    assert "不确定性与偏差" in output
    assert "平台: weibo" in output
    assert "https://weibo.com/1" in output
    assert "示例引用" in output
