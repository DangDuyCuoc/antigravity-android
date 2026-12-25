#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Research Engine for Free AI Pro Max V3.
- Sử dụng tool `web_search` và `fetch_url` hiện có trong agent_core.
- Tổng hợp nhiều nguồn, lưu URL nguồn thật, tách rõ Sự thật (facts) và Suy luận (inferences).
- Tuyệt đối không bịa nguồn khi truy cập thất bại.
"""

import time


class ResearchEngine:
    def __init__(self, core_module=None, store=None):
        self.core = core_module
        self.store = store

    def research_topic(self, query, urls=None, max_sources=3, project_name=""):
        sources = []
        facts = []
        errors = []

        # 1. Tìm kiếm qua web_search hiện có nếu không truyền sẵn URL
        target_urls = list(urls or [])
        if not target_urls and self.core is not None:
            try:
                sr = self.core.execute_tool("web_search", {"query": str(query)})
                if isinstance(sr, dict) and sr.get("error"):
                    errors.append(f"web_search: {sr['error']}")
                elif isinstance(sr, dict):
                    for item in (sr.get("results") or [])[:max_sources]:
                        u = item.get("url") or item.get("link") or ""
                        title = item.get("title", "")
                        snip = item.get("snippet") or item.get("body") or ""
                        if u:
                            sources.append({"url": u, "title": title, "status": "search_snippet"})
                            if snip:
                                facts.append({"fact": snip[:280], "source_url": u, "verified_from_tool": True})
                            target_urls.append(u)
            except Exception as ex:
                errors.append(f"web_search exception: {ex}")

        # 2. Đọc URL cụ thể nếu được cung cấp
        for u in target_urls[:max_sources]:
            if self.core is None:
                errors.append(f"fetch_url({u}): agent_core unavailable")
                continue
            try:
                fr = self.core.execute_tool("fetch_url", {"url": u})
                if isinstance(fr, dict) and fr.get("error"):
                    errors.append(f"fetch_url({u}): {fr['error']}")
                elif isinstance(fr, dict) and fr.get("content"):
                    snippet = str(fr["content"]).strip()[:400]
                    sources.append({"url": u, "status": fr.get("status", 200), "fetched": True})
                    facts.append({"fact": snippet, "source_url": u, "verified_from_tool": True})
            except Exception as ex:
                errors.append(f"fetch_url({u}) exception: {ex}")

        report = {
            "query": query,
            "ts": time.time(),
            "sources": sources,
            "facts": facts,
            "inferences": [],
            "errors": errors,
            "verified": len(facts) > 0,
        }

        if project_name and self.store is not None and facts:
            self.store.add_project_memory(
                project_name=project_name,
                category="research",
                content=f"Nghiên cứu '{query}': {len(facts)} dữ kiện từ {len(sources)} nguồn.",
                source=sources[0]["url"] if sources else "research",
                verified=True,
            )
        return report
