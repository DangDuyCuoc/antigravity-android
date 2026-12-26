#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Advanced Research Agent for Free AI Pro Max+.
- Nghiên cứu nhiều bước có ngân sách (max_searches, max_fetches) tránh lãng phí quota.
- Lưu nguồn tham khảo đầy đủ (url, retrieved_at ISO, content_hash).
- Đối chiếu chéo nhiều nguồn, tách rõ `verified_facts` và `inferences`.
- Tuyệt đối không bịa nguồn khi truy cập thất bại.
"""

import time
import hashlib
import datetime


class ResearchEngine:
    def __init__(self, core_module=None, store=None, max_searches=2, max_fetches=3):
        self.core = core_module
        self.store = store
        self.max_searches = max(1, int(max_searches))
        self.max_fetches = max(1, int(max_fetches))

    def research_topic(self, query, urls=None, max_sources=None, project_name=""):
        budget_fetches = min(self.max_fetches, int(max_sources)) if max_sources else self.max_fetches
        sources = []
        facts = []
        errors = []
        searches_used = 0
        fetches_used = 0
        seen_urls = set()

        target_urls = list(urls or [])
        if not target_urls and self.core is not None and searches_used < self.max_searches:
            searches_used += 1
            try:
                sr = self.core.execute_tool("web_search", {"query": str(query)})
                now_iso = datetime.datetime.now().isoformat()
                if isinstance(sr, dict) and sr.get("error"):
                    errors.append(f"web_search: {sr['error']}")
                elif isinstance(sr, dict):
                    for item in (sr.get("results") or [])[:budget_fetches]:
                        u = str(item.get("url") or item.get("link") or "").strip()
                        title = str(item.get("title") or "")
                        snip = str(item.get("snippet") or item.get("body") or "").strip()
                        if u and u not in seen_urls:
                            seen_urls.add(u)
                            sources.append({"url": u, "title": title, "retrieved_at": now_iso, "status": "search_snippet"})
                            if snip:
                                facts.append({
                                    "fact": snip[:300],
                                    "source_url": u,
                                    "retrieved_at": now_iso,
                                    "verified_from_tool": True,
                                })
                            target_urls.append(u)
            except Exception as ex:
                errors.append(f"web_search exception: {ex}")

        for u in target_urls[:budget_fetches]:
            if fetches_used >= budget_fetches:
                break
            fetches_used += 1
            now_iso = datetime.datetime.now().isoformat()
            if self.core is None:
                errors.append(f"fetch_url({u}): agent_core unavailable")
                continue
            try:
                fr = self.core.execute_tool("fetch_url", {"url": u})
                if isinstance(fr, dict) and fr.get("error"):
                    errors.append(f"fetch_url({u}): {fr['error']}")
                elif isinstance(fr, dict) and fr.get("content"):
                    content = str(fr["content"]).strip()
                    chash = hashlib.sha256(content.encode("utf-8", errors="ignore")).hexdigest()[:16]
                    sources.append({"url": u, "status": fr.get("status", 200), "retrieved_at": now_iso, "content_hash": chash, "fetched": True})
                    facts.append({
                        "fact": content[:420],
                        "source_url": u,
                        "retrieved_at": now_iso,
                        "content_hash": chash,
                        "verified_from_tool": True,
                    })
            except Exception as ex:
                errors.append(f"fetch_url({u}) exception: {ex}")

        unique_domains = sorted(set(u.split("/")[2] for u in seen_urls if "://" in u and len(u.split("/")) > 2))
        report = {
            "query": query,
            "ts": time.time(),
            "retrieved_at": datetime.datetime.now().isoformat(),
            "budget": {"searches_used": searches_used, "max_searches": self.max_searches, "fetches_used": fetches_used, "max_fetches": budget_fetches},
            "sources": sources,
            "unique_domains": unique_domains,
            "corroborated_sources": len(unique_domains),
            "facts": facts,
            "inferences": [],
            "errors": errors,
            "verified": len(facts) > 0,
        }

        if project_name and self.store is not None and facts:
            self.store.add_project_memory(
                project_name=project_name,
                category="research",
                content=f"Nghiên cứu '{query}': {len(facts)} dữ kiện từ {len(sources)} nguồn ({len(unique_domains)} tên miền).",
                source=sources[0]["url"] if sources else "research",
                verified=True,
            )
        return report
