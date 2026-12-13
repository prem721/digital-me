"""Context Manager: gathers everything the prompt may need, from every source."""
import re

from app.config import ROOT
from app.knowledge_rules import (
    apply_keyword_bonus, has_real_content, label_chunk, select_context, split_sections,
    strip_templates,
)
from app.long_term import search_memory
from app.memory import recent_messages
from app.rag import _chroma, chunk_text, select_hits

PRIVATE_DIR = ROOT / "data" / "private"
STYLE_FILE = "style_samples.md"      # how I talk (examples, not searched)
PROFILE_FILE = "personality.md"      # who I am (always included)
PRIVATE_MAX_DISTANCE = 0.85
STYLE_MAX_CHARS = 2000
PROFILE_MAX_CHARS = 1500

private_collection = _chroma.get_or_create_collection(
    "private_me", metadata={"hnsw:space": "cosine"}
)


def _read_clean(path) -> str:
    text = path.read_text(encoding="utf-8")
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL).strip()  # drop template comments


def ingest_private() -> int:
    """Rebuild the private collection from data/private (owner only)."""
    existing = private_collection.get()["ids"]
    if existing:
        private_collection.delete(ids=existing)

    count = 0
    for path in sorted(PRIVATE_DIR.glob("*")):
        if path.suffix.lower() not in {".md", ".txt"} or path.name in {STYLE_FILE, PROFILE_FILE}:
            continue
        text = strip_templates(path.read_text(encoding="utf-8"))
        pieces = []
        for heading, body in split_sections(text):
            pieces += [(heading, c) for c in chunk_text(body) if has_real_content(c)]
        if not pieces:
            continue
        private_collection.add(
            ids=[f"{path.name}-{i}" for i in range(len(pieces))],
            documents=[label_chunk(path.stem, c, h) for h, c in pieces],
            metadatas=[{"source": path.name, "visibility": "private"}] * len(pieces),
        )
        count += len(pieces)
    return count


def _load_file(name: str, limit: int, empty: str) -> str:
    path = PRIVATE_DIR / name
    if not path.exists():
        return empty
    return _read_clean(path)[:limit] or empty


def _retrieve_private(question: str, k: int = 3) -> list[str]:
    total = private_collection.count()
    if total == 0:
        return []
    result = private_collection.query(query_texts=[question], n_results=min(15, total))
    hits = [
        {"text": doc, "source": meta["source"], "distance": dist}
        for doc, meta, dist in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0]
        )
    ]
    ranked = [h for h in apply_keyword_bonus(hits, question) if h["distance"] <= PRIVATE_MAX_DISTANCE]
    return [h["text"] for h in select_context(ranked, max_chunks=k, max_chars=2400)]


def build_context(message: str, session_id: str) -> dict:
    return {
        "profile": _load_file(PROFILE_FILE, PROFILE_MAX_CHARS, "(no profile written yet)"),
        "style": _load_file(STYLE_FILE, STYLE_MAX_CHARS, "(no style examples yet)"),
        "personal": _retrieve_private(message),
        "public": [h["text"] for h in select_hits(message, max_chunks=3, max_chars=1800)],
        "long_term": search_memory(message),
        "history": recent_messages(session_id),
    }