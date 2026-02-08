# Copyright (c) 2025 Bytedance Ltd. and/or its affiliates
# SPDX-License-Identifier: MIT

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from src.crawler import Crawler
from src.tools.search import get_web_search_tool

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_id(text: str) -> str:
    return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def _is_pdf_url(url: str) -> bool:
    return urlparse(url).path.lower().endswith(".pdf")


def _parse_search_results(raw_results: Any) -> list[dict[str, Any]]:
    if isinstance(raw_results, tuple):
        raw_results = raw_results[0]

    if isinstance(raw_results, str):
        try:
            parsed = json.loads(raw_results)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict) and "results" in parsed:
                return parsed["results"]
        except json.JSONDecodeError:
            logger.warning("Search results are not JSON parsable.")
            return []

    if isinstance(raw_results, list):
        return raw_results

    if isinstance(raw_results, dict):
        return raw_results.get("results", [])

    return []


@dataclass
class ConnectorConfig:
    platform: str
    max_posts: int
    max_comments_per_post: int
    rate_limit_rps: float
    time_range: dict[str, str]


class BaseConnector:
    def __init__(self, config: ConnectorConfig):
        self.config = config
        try:
            self.search_tool = get_web_search_tool(max_search_results=config.max_posts)
        except Exception as exc:
            logger.warning("Search tool unavailable: %s", exc)
            self.search_tool = None
        self.crawler = Crawler()

    def _rate_limit(self) -> None:
        delay = 1.0 / max(self.config.rate_limit_rps, 0.1)
        time.sleep(delay)

    def _search(self, query: str) -> list[dict[str, Any]]:
        if not self.search_tool:
            return []
        try:
            raw_results = self.search_tool.invoke(query)
            return _parse_search_results(raw_results)
        except Exception as exc:
            logger.warning("Search failed for %s: %s", query, exc)
            return []

    def _crawl(self, url: str) -> str:
        if _is_pdf_url(url):
            return ""
        try:
            article = self.crawler.crawl(url)
            return article.to_markdown()[:2000]
        except Exception as exc:
            logger.debug("Crawl failed for %s: %s", url, exc)
            return ""

    def collect(self, queries: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        items: list[dict[str, Any]] = []
        logs: list[str] = []
        seen_urls: set[str] = set()

        for query in queries:
            search_query = f"site:{self.domain} {query}".strip()
            self._rate_limit()
            results = self._search(search_query)
            logs.append(
                f"[{self.config.platform}] query='{search_query}' results={len(results)}"
            )
            for result in results[: self.config.max_posts]:
                url = result.get("url") or result.get("link") or ""
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                self._rate_limit()
                content = self._crawl(url)
                snippet = result.get("content") or result.get("snippet") or ""
                text = content or snippet or result.get("title") or ""
                if not text:
                    continue
                fetched_at = _utc_now_iso()
                item_id = _hash_id(f"{self.config.platform}:{url}:{text[:120]}")
                items.append(
                    {
                        "platform": self.config.platform,
                        "type": "post",
                        "id": item_id,
                        "parent_id": None,
                        "author": result.get("author"),
                        "created_at": result.get("published_date")
                        or result.get("date")
                        or None,
                        "url": url,
                        "text": text,
                        "metrics": {
                            "likes": result.get("likes", 0) or 0,
                            "comments": result.get("comments", 0) or 0,
                            "shares": result.get("shares", 0) or 0,
                            "views": result.get("views", 0) or 0,
                        },
                        "media": [],
                        "query": query,
                        "fetched_at": fetched_at,
                        "raw": {
                            "title": result.get("title"),
                            "snippet": snippet,
                            "search_result": result,
                        },
                    }
                )

        if self.config.max_comments_per_post > 0:
            logs.append(
                f"[{self.config.platform}] comments not collected (public page only)."
            )

        return items, logs


class WeiboConnector(BaseConnector):
    domain = "weibo.com"


class XiaohongshuConnector(BaseConnector):
    domain = "xiaohongshu.com"
