"""Retrieval-augmented answers over the reconciliation rule documents in policies/.

Documents are split by section, embedded once with the local embedding model and cached.
Retrieval blends vector similarity with BM25 keyword scores (reciprocal rank fusion), which
helps with exact terms such as "0.50" or "REC-POL-02". The answer must cite numbered sources;
if the sources do not cover the question the model is told to say so, and the assistant reports
"not covered" instead of guessing.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .config import settings

NOT_COVERED = "NOT_IN_POLICY"


@dataclass
class Chunk:
    doc: str        # file name
    title: str      # document title (H1)
    section: str    # section heading (H2)
    text: str

    @property
    def label(self) -> str:
        return f"{self.title} > {self.section}"


def load_chunks(folder: Path | None = None) -> list[Chunk]:
    folder = folder or settings().policies_dir
    chunks: list[Chunk] = []
    for path in sorted(folder.glob("*.md")):
        title, section, buf = path.stem, None, []
        for line in path.read_text(encoding="utf-8").splitlines() + ["## __end__"]:
            if line.startswith("# ") and not line.startswith("## "):
                title = line[2:].strip()
            elif line.startswith("## "):
                body = "\n".join(buf).strip()
                if section and body:
                    chunks.append(Chunk(path.name, title, section, body))
                section, buf = line[3:].strip(), []
            elif section:
                buf.append(line)
    return chunks


_TOKEN = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class PolicyIndex:
    def __init__(self, llm=None, chunks: list[Chunk] | None = None):
        self.llm = llm
        self.chunks = chunks if chunks is not None else load_chunks()
        self._vectors: list[list[float]] | None = None
        # BM25 statistics
        self._docs = [_tokens(c.label + " " + c.text) for c in self.chunks]
        self._avg_len = sum(len(d) for d in self._docs) / max(1, len(self._docs))
        self._df: dict[str, int] = {}
        for d in self._docs:
            for t in set(d):
                self._df[t] = self._df.get(t, 0) + 1

    # -- embeddings (cached on disk) ---------------------------------------------------------
    def _load_vectors(self) -> list[list[float]]:
        if self._vectors is not None:
            return self._vectors
        texts = [f"search_document: {c.label}\n{c.text}" for c in self.chunks]
        key = hashlib.sha256((self.llm.embed_model + "\n".join(texts)).encode()).hexdigest()[:16]
        cache = settings().cache_dir / f"policy_index_{key}.json"
        if cache.exists():
            self._vectors = json.loads(cache.read_text())
        else:
            self._vectors = [_unit(v) for v in self.llm.embed(texts)]
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(self._vectors))
        return self._vectors

    def _vector_ranking(self, query: str) -> list[tuple[int, float]]:
        vectors = self._load_vectors()
        q = _unit(self.llm.embed(["search_query: " + query])[0])
        sims = [(i, sum(a * b for a, b in zip(q, v))) for i, v in enumerate(vectors)]
        return sorted(sims, key=lambda x: -x[1])

    def _bm25_ranking(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[tuple[int, float]]:
        n = len(self._docs)
        scores = []
        for i, doc in enumerate(self._docs):
            score = 0.0
            for term in set(_tokens(query)):
                tf = doc.count(term)
                if tf:
                    idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                    score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(doc) / self._avg_len))
            scores.append((i, score))
        return sorted(scores, key=lambda x: -x[1])

    def retrieve(self, query: str, k: int = 4) -> list[tuple[Chunk, float]]:
        """Top-k chunks by reciprocal rank fusion of vector and keyword rankings."""
        rankings = [self._bm25_ranking(query)]
        if self.llm is not None:
            try:
                rankings.append(self._vector_ranking(query))
            except Exception:  # embedding model unavailable: keyword search still works
                pass
        fused: dict[int, float] = {}
        for ranking in rankings:
            for rank, (i, score) in enumerate(ranking):
                if score > 0:
                    fused[i] = fused.get(i, 0.0) + 1.0 / (60 + rank)
        best = sorted(fused.items(), key=lambda x: -x[1])[:k]
        return [(self.chunks[i], round(score, 4)) for i, score in best]


SYSTEM = f"""You answer questions about payments reconciliation policy for finance staff.
Rules:
1. Use only the numbered sources. Do not add outside knowledge.
2. After each fact, cite the source number in square brackets, for example [2].
3. If the sources do not contain the answer, reply with exactly: {NOT_COVERED}
4. Answer in at most three sentences."""


def answer_policy_question(question: str, llm, index: PolicyIndex, k: int = 4) -> dict:
    hits = index.retrieve(question, k=k)
    if not hits:
        return {"answer": None, "covered": False, "sources": [], "retrieved": []}
    context = "\n\n".join(f"[{n}] {chunk.label}\n{chunk.text}" for n, (chunk, _) in enumerate(hits, start=1))
    reply = llm.chat(
        [{"role": "system", "content": SYSTEM},
         {"role": "user", "content": f"Sources:\n{context}\n\nQuestion: {question}"}],
        max_tokens=220,
    ).strip()
    retrieved = [{"n": n, "doc": c.doc, "title": c.title, "section": c.section, "score": s}
                 for n, (c, s) in enumerate(hits, start=1)]
    if NOT_COVERED in reply or not reply:
        return {"answer": None, "covered": False, "sources": [], "retrieved": retrieved}
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", reply) if 1 <= int(n) <= len(hits)})
    sources = [r for r in retrieved if r["n"] in cited]
    return {"answer": reply, "covered": True, "sources": sources, "retrieved": retrieved, "cited": bool(cited)}


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]
