#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Project Intelligence Engine for Free AI Pro Max+.
- Incremental Project Index (cache theo mtime + sha256, chỉ quét lại file thay đổi).
- Symbol Index (classes, functions dùng Python AST).
- Dependency Graph (import nội bộ giữa các module).
- API Map (tự động trích các endpoint `/api/...`, `/status`).
- Impact Analysis: xác định phạm vi file/module bị ảnh hưởng trước khi sửa code.
100% Python Standard Library.
"""

import os
import re
import ast
import json
import time
import hashlib
import threading

SKIP_DIRS = {".git", ".snapshots", "__pycache__", "node_modules", "build", "dist", "file_backups", ".cache", "sessions"}
API_ROUTE_RX = re.compile(r"""['"](/api/[a-zA-Z0-9_\-/{}<>]+|/status)['"]""")


def _file_sha256_short(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()[:16]


class ProjectIntelligence:
    def __init__(self, cache_path=None):
        self.cache_path = cache_path
        self._lock = threading.RLock()
        self._cache = {"roots": {}}
        if cache_path and os.path.isfile(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    self._cache = json.load(f) or {"roots": {}}
            except Exception:
                self._cache = {"roots": {}}

    def _save_cache(self):
        if not self.cache_path:
            return
        try:
            parent = os.path.dirname(os.path.abspath(self.cache_path))
            os.makedirs(parent, exist_ok=True)
            tmp = f"{self.cache_path}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False)
            os.replace(tmp, self.cache_path)
            try:
                os.chmod(self.cache_path, 0o600)
            except OSError:
                pass
        except Exception:
            pass

    def _analyze_python_file(self, abs_path, rel_path):
        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            src = f.read()
        symbols = []
        imports = []
        routes = sorted(set(API_ROUTE_RX.findall(src)))
        try:
            tree = ast.parse(src)
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    symbols.append({"type": "class", "name": node.name, "line": node.lineno, "methods": methods[:30]})
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append({"type": "function", "name": node.name, "line": node.lineno})
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        imports.append(a.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.append(node.module.split(".")[0])
                    elif node.level > 0:
                        for a in node.names:
                            imports.append(a.name.split(".")[0])
        except SyntaxError:
            pass
        return {
            "rel_path": rel_path,
            "lines": src.count("\n") + 1,
            "symbols": symbols,
            "imports": sorted(set(imports)),
            "api_routes": routes,
        }

    def index_project(self, root_dir, max_files=250):
        """Lập chỉ mục tăng dần (chỉ đọc lại file có mtime thay đổi)."""
        root = os.path.abspath(root_dir)
        with self._lock:
            prev_root = (self._cache.get("roots") or {}).get(root) or {}
            prev_files = prev_root.get("files") or {}
            new_files = {}
            reindexed = 0
            reused = 0

            scanned = 0
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS and not d.startswith(".trashed")]
                for fn in sorted(filenames):
                    if scanned >= max_files:
                        break
                    if not fn.endswith(".py"):
                        continue
                    abs_p = os.path.join(dirpath, fn)
                    rel_p = os.path.relpath(abs_p, root).replace("\\", "/")
                    try:
                        st = os.stat(abs_p)
                        mtime = round(st.st_mtime, 3)
                        size = st.st_size
                    except OSError:
                        continue
                    scanned += 1
                    old = prev_files.get(rel_p)
                    if old and old.get("mtime") == mtime and old.get("size") == size:
                        new_files[rel_p] = old
                        reused += 1
                    else:
                        info = self._analyze_python_file(abs_p, rel_p)
                        info["mtime"] = mtime
                        info["size"] = size
                        info["sha256"] = _file_sha256_short(abs_p)
                        new_files[rel_p] = info
                        reindexed += 1

            # Xây dựng dependency graph nội bộ & API map
            mod_to_path = {}
            for rp in new_files:
                mod_name = os.path.splitext(os.path.basename(rp))[0]
                mod_to_path[mod_name] = rp
                pkg_name = rp.split("/")[0] if "/" in rp else ""
                if pkg_name:
                    mod_to_path.setdefault(pkg_name, rp)

            dep_graph = {}
            reverse_deps = {rp: [] for rp in new_files}
            api_map = {}
            symbol_count = 0

            for rp, info in new_files.items():
                symbol_count += len(info.get("symbols") or [])
                internal_deps = []
                for imp in info.get("imports") or []:
                    target = mod_to_path.get(imp)
                    if target and target != rp:
                        internal_deps.append(target)
                        if rp not in reverse_deps[target]:
                            reverse_deps[target].append(rp)
                dep_graph[rp] = sorted(set(internal_deps))
                for route in info.get("api_routes") or []:
                    api_map.setdefault(route, []).append(rp)

            idx_data = {
                "root": root,
                "updated_at": time.time(),
                "file_count": len(new_files),
                "symbol_count": symbol_count,
                "reindexed": reindexed,
                "reused_cache": reused,
                "files": new_files,
                "dependency_graph": dep_graph,
                "reverse_dependencies": reverse_deps,
                "api_map": api_map,
            }
            self._cache.setdefault("roots", {})[root] = idx_data
            self._save_cache()
            return idx_data

    def analyze_impact(self, root_dir, target_rel_path):
        """Xác định phạm vi ảnh hưởng (module phụ thuộc trực tiếp & gián tiếp + API liên quan) trước khi sửa file."""
        idx = self.index_project(root_dir)
        norm = target_rel_path.replace("\\", "/").lstrip("./")
        if norm not in idx["files"]:
            # Thử tìm theo basename
            for rp in idx["files"]:
                if rp.endswith("/" + norm) or rp == norm:
                    norm = rp
                    break
        if norm not in idx["files"]:
            return {"found": False, "target": target_rel_path, "affected_files": [], "affected_apis": []}

        rev = idx["reverse_dependencies"]
        visited = set()
        queue = list(rev.get(norm) or [])
        while queue:
            cur = queue.pop(0)
            if cur in visited or cur == norm:
                continue
            visited.add(cur)
            for nxt in rev.get(cur) or []:
                if nxt not in visited:
                    queue.append(nxt)

        affected_apis = []
        check_set = visited | {norm}
        for route, rfiles in idx["api_map"].items():
            if any(f in check_set for f in rfiles):
                affected_apis.append(route)

        return {
            "found": True,
            "target": norm,
            "direct_dependents": sorted(rev.get(norm) or []),
            "transitive_dependents": sorted(visited),
            "affected_files": sorted(check_set),
            "affected_apis": sorted(affected_apis),
            "symbols_in_target": [s["name"] for s in idx["files"][norm].get("symbols") or []][:25],
        }

    def find_symbol(self, root_dir, symbol_name):
        idx = self.index_project(root_dir)
        q = str(symbol_name or "").lower()
        hits = []
        for rp, info in idx["files"].items():
            for sym in info.get("symbols") or []:
                if q in sym["name"].lower():
                    hits.append({"file": rp, **sym})
        return hits[:30]
