"""Retrieval over runbooks and past postmortems with BM25 (keyword ranking).

Runbooks are split into chunks by "## " sections so the agent gets the relevant
section, not the whole document. Each chunk has a stable id like
"rb-psp-timeouts#mitigate" that the agent must cite.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from rank_bm25 import BM25Okapi

from app.config import KNOWLEDGE_DIR

_WORD = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """'payments-gateway OOMKilled' -> ['payments-gateway', 'payments', 'gateway', 'oomkilled']."""
    tokens: list[str] = []
    for word in _WORD.findall(text.lower()):
        tokens.append(word)
        if "-" in word or "_" in word:
            tokens.extend(p for p in re.split(r"[-_]", word) if p)
    return tokens


@dataclass(frozen=True)
class Chunk:
    id: str
    title: str
    text: str


def _slug(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def chunk_runbook(path: Path) -> list[Chunk]:
    doc_id = path.stem
    content = path.read_text(encoding="utf-8")
    title = content.splitlines()[0].lstrip("# ").strip()
    chunks = []
    for part in re.split(r"\n(?=## )", content):
        lines = part.strip().splitlines()
        if not lines or lines[0].startswith("# "):  # document title / intro
            continue
        heading = lines[0].lstrip("# ").strip()
        # Title is repeated in each chunk so a section still matches on the topic words.
        chunks.append(Chunk(id=f"{doc_id}#{_slug(heading)}", title=f"{title} — {heading}",
                            text="\n".join(lines[1:]).strip()))
    return chunks


def load_postmortem(path: Path) -> Chunk:
    content = path.read_text(encoding="utf-8")
    title = content.splitlines()[0].lstrip("# ").strip()
    return Chunk(id=path.stem, title=title, text="\n".join(content.splitlines()[1:]).strip())


# Runbooks describe problem TYPES, not services. Service names in a query
# ("starting payments-gateway version=...") made BM25 rank the PSP runbook first
# just because it mentions payments-gateway often. Found by
# tests/test_agent.py::test_rag_finds_expected_runbook_for_every_key_log_line.
SERVICE_TOKENS = set(tokenize("wallet-service payments-gateway player-account game-session"))


class Index:
    def __init__(self, chunks: list[Chunk], ignore_tokens: set[str] | None = None) -> None:
        self.chunks = chunks
        self.ignore = ignore_tokens or set()
        self._bm25 = BM25Okapi([self._tokens(c.title + " " + c.text) for c in chunks])

    def _tokens(self, text: str) -> list[str]:
        return [t for t in tokenize(text) if t not in self.ignore]

    def search(self, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        scores = self._bm25.get_scores(self._tokens(query))
        ranked = sorted(zip(self.chunks, scores), key=lambda pair: pair[1], reverse=True)
        return [(c, round(float(s), 3)) for c, s in ranked[:k] if s > 0]


@lru_cache(maxsize=1)
def runbook_index() -> Index:
    chunks = [c for p in sorted((KNOWLEDGE_DIR / "runbooks").glob("*.md")) for c in chunk_runbook(p)]
    return Index(chunks, ignore_tokens=SERVICE_TOKENS)


@lru_cache(maxsize=1)
def postmortem_index() -> Index:
    return Index([load_postmortem(p) for p in sorted((KNOWLEDGE_DIR / "postmortems").glob("*.md"))])
