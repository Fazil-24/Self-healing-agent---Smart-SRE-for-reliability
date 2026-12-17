"""Episodic memory: incident episodes in a local ChromaDB collection.

The symptom signature is the embedded document (all-MiniLM-L6-v2 through
Chroma's default local embedding function, no API key). Everything else about
the episode lives in metadata; lists and dicts are stored as JSON strings
because Chroma metadata only holds scalars.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from pathlib import Path

import chromadb
from chromadb.config import Settings
from chromadb.utils import embedding_functions

from .seeds import SEED_EPISODES

log = logging.getLogger("memory")
COLLECTION = "incident_episodes"
_JSON_FIELDS = ("failed_attempts", "winning_fix")


def _to_meta(ep: dict) -> dict:
    meta = {}
    for k, v in ep.items():
        if k == "symptom_signature":
            continue
        meta[k] = json.dumps(v) if k in _JSON_FIELDS else v
    return meta


def _from_meta(meta: dict, document: str) -> dict:
    ep = dict(meta)
    for k in _JSON_FIELDS:
        if isinstance(ep.get(k), str):
            ep[k] = json.loads(ep[k])
    ep["symptom_signature"] = document
    return ep


class EpisodicMemory:
    """One collection of episodes. Simulated mode uses the seeded collection; Live mode
    learns into its own empty collection, so live memories come only from live incidents."""

    def __init__(self, path: Path, collection: str = COLLECTION, seeds: list[dict] | None = None, client=None) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self._client = client or chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))
        self._ef = embedding_functions.DefaultEmbeddingFunction()
        self.collection = collection
        self.seeds = SEED_EPISODES if seeds is None else seeds
        self._col = self._open()
        self._lock = asyncio.Lock()

    def _open(self):
        return self._client.get_or_create_collection(
            self.collection, embedding_function=self._ef, metadata={"hnsw:space": "cosine"}
        )

    # ---- sync internals (run in a thread) -------------------------------------
    def _seed(self) -> int:
        if self._col.count() > 0 or not self.seeds:
            return 0
        eps = copy.deepcopy(self.seeds)
        self._col.add(
            ids=[e["incident_id"] for e in eps],
            documents=[e["symptom_signature"] for e in eps],
            metadatas=[_to_meta(e) for e in eps],
        )
        return len(eps)

    def _reset(self) -> int:
        self._client.delete_collection(self.collection)
        self._col = self._open()
        return self._seed()

    def _search(self, signature: str, k: int) -> list[tuple[dict, float]]:
        n = self._col.count()
        if n == 0:
            return []
        res = self._col.query(query_texts=[signature], n_results=min(k, n), include=["metadatas", "documents", "distances"])
        out = []
        for meta, doc, dist in zip(res["metadatas"][0], res["documents"][0], res["distances"][0]):
            out.append((_from_meta(meta, doc), round(max(0.0, 1.0 - dist), 4)))
        return out

    def _all(self) -> list[dict]:
        res = self._col.get(include=["metadatas", "documents"])
        eps = [_from_meta(m, d) for m, d in zip(res["metadatas"], res["documents"])]
        return sorted(eps, key=lambda e: e.get("memory_no", 0))

    def _add(self, ep: dict) -> None:
        self._col.add(ids=[ep["incident_id"]], documents=[ep["symptom_signature"]], metadatas=[_to_meta(ep)])

    def _update(self, ep: dict) -> None:
        self._col.update(ids=[ep["incident_id"]], metadatas=[_to_meta(ep)])

    # ---- async API -----------------------------------------------------------
    async def seed_if_empty(self) -> int:
        return await asyncio.to_thread(self._seed)

    async def reset(self) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._reset)

    async def search(self, signature: str, k: int = 3) -> list[tuple[dict, float]]:
        return await asyncio.to_thread(self._search, signature, k)

    async def all(self) -> list[dict]:
        return await asyncio.to_thread(self._all)

    async def count(self) -> int:
        return await asyncio.to_thread(self._col.count)

    async def next_memory_no(self) -> int:
        eps = await self.all()
        return max((e.get("memory_no", 0) for e in eps), default=0) + 1

    async def add(self, ep: dict) -> dict:
        async with self._lock:
            ep = {**ep, "memory_no": await self.next_memory_no()}
            await asyncio.to_thread(self._add, ep)
            return ep

    async def reinforce(self, ep: dict, last_seen: str, resolution_time_sec: float) -> dict:
        async with self._lock:
            updated = {
                **ep,
                "occurrences": int(ep.get("occurrences", 1)) + 1,
                "last_seen": last_seen,
                "last_resolution_time_sec": round(resolution_time_sec, 1),
            }
            await asyncio.to_thread(self._update, updated)
            return updated
