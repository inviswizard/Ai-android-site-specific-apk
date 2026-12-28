"""Persistent, typed memory with keyword + (optional) semantic retrieval and reranking.

Memory is split into conversation / user / project / knowledge / task types. Retrieval is hybrid:
a keyword (BM25-lite) pass plus an optional embedding/rerank pass supplied by the provider. If
embeddings are unavailable, retrieval falls back to keyword only — never failing the agent.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import get_config

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


class MemoryStore:
    def __init__(
        self,
        path: Optional[Path] = None,
        *,
        embed_fn: Optional[Callable[[list[str]], Any]] = None,
        rerank_fn: Optional[Callable[[str, list[str]], Any]] = None,
    ) -> None:
        self.path = path or (get_config().DATA_DIR / "memory.jsonl")
        self.embed_fn = embed_fn
        self.rerank_fn = rerank_fn
        self.records: list[dict] = []
        self._id_counter = 0
        self._df: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    self.records.append(json.loads(line))
                except Exception:
                    continue
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        self._df = {}
        for r in self.records:
            for tok in set(_tokens(r["content"])):
                self._df[tok] = self._df.get(tok, 0) + 1

    async def store(self, mtype: str, content: str, *, key: Optional[str] = None, tags: Optional[list[str]] = None) -> dict:
        if key:
            for r in self.records:
                if r.get("key") == key and r["type"] == mtype:
                    r["content"] = content
                    r["tags"] = tags or r.get("tags", [])
                    r["updated"] = time.time()
                    self._rewrite()  # rewrite (not append) so reload does not duplicate the record
                    self._rebuild_index()
                    return r
        rec = {
            "id": f"mem_{int(time.time()*1000)}_{self._id_counter}",
            "type": mtype,
            "content": content,
            "key": key,
            "tags": tags or [],
            "created": time.time(),
            "updated": time.time(),
        }
        self._id_counter += 1
        self.records.append(rec)
        self._persist_record(rec)
        self._rebuild_index()
        return rec

    def _persist_record(self, rec: dict) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    async def search(self, query: str, *, mtype: Optional[str] = None, top_k: int = 5) -> list[dict]:
        cfg = get_config()
        top_k = min(top_k, cfg.MEMORY_TOP_K)
        candidates = [r for r in self.records if mtype is None or r["type"] == mtype]
        if not candidates:
            return []

        # Keyword (BM25-lite) scoring.
        q_tokens = _tokens(query)
        scored: list[tuple[float, dict]] = []
        N = len(candidates)
        for r in candidates:
            doc_tokens = _tokens(r["content"])
            if not doc_tokens:
                continue
            tf = {}
            for t in doc_tokens:
                tf[t] = tf.get(t, 0) + 1
            score = 0.0
            for qt in set(q_tokens):
                if qt in tf:
                    idf = math.log(1 + N / (1 + self._df.get(qt, 0)))
                    score += (tf[qt] * (1 + math.log(tf[qt]))) * idf
            if score > 0:
                scored.append((score, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        top = [r for _, r in scored[: top_k * 3]] or [r for _, r in scored]

        # Optional semantic rerank.
        if self.rerank_fn is not None and top:
            try:
                scores = await self.rerank_fn(query, [r["content"] for r in top])
                order = sorted(range(len(top)), key=lambda i: scores[i], reverse=True)
                top = [top[i] for i in order]
            except Exception:
                pass
        return [{"type": r["type"], "content": r["content"], "key": r.get("key"), "tags": r.get("tags", [])} for r in top[:top_k]]

    def list_all(self, mtype: Optional[str] = None) -> list[dict]:
        return [r for r in self.records if mtype is None or r["type"] == mtype]

    def delete(self, mem_id: str) -> bool:
        before = len(self.records)
        self.records = [r for r in self.records if r["id"] != mem_id]
        if len(self.records) != before:
            self._rewrite()
            self._rebuild_index()
            return True
        return False

    def _rewrite(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            for r in self.records:
                f.write(json.dumps(r) + "\n")
        tmp.replace(self.path)
