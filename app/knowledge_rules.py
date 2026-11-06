"""Cleans your topic files before they are stored for search. Pure Python, easy to test."""
import re

MIN_REAL_CHARS = 40   # a chunk needs at least this much real text (not headings or templates)


def strip_templates(text: str) -> str:
    """Remove <!-- comments --> and template lines written as (...) so they are never searched."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("(") and stripped.endswith(")"):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def has_real_content(chunk: str) -> bool:
    """False for chunks that are only headings or empty."""
    body = "\n".join(l for l in chunk.splitlines() if not l.strip().startswith("#"))
    return len(body.strip()) >= MIN_REAL_CHARS


def label_chunk(stem: str, chunk: str, heading: str = "") -> str:
    """Prefix the topic (and section title) so a chunk always says what it is about."""
    return f"[{stem} > {heading}] {chunk}" if heading else f"[{stem}] {chunk}"


# ---- topic-aware ranking (the search model alone often ranks broad chunks too high) ----
TOPIC_PATTERNS = {
    "skills": r"\bskills?\b|\bskilled\b|\btech stack\b|\bprogramming languages?\b|\bwhat can you do\b",
    "projects": r"\bprojects?\b|\bportfolio\b|\bwhat have you (built|made)\b",
    "education": r"\bstudy(ing)?\b|\beducation\b|\bcollege\b|\buniversity\b|\bdegree\b|\bgraduat",
    "hobbies": r"\bhobb(y|ies)\b|\bfree time\b|\binterests?\b|\bfor fun\b",
    "goals": r"\bgoals?\b|\bfuture\b|\bbecome\b|\bplans?\b|\bambition",
    "communication": r"\bcommunicat|\bhow do you (talk|speak|explain)\b",
}


def detect_topics(question: str) -> list[str]:
    """Which of your topic files the question is clearly about (may be several, or none)."""
    return [name for name, pattern in TOPIC_PATTERNS.items() if re.search(pattern, question, re.IGNORECASE)]


def apply_topic_boost(hits: list[dict], topics: list[str], boost: float) -> list[dict]:
    """Lower the distance of chunks from the matching topic file, then sort best first."""
    boosted = []
    for hit in hits:
        stem = hit["source"].rsplit(".", 1)[0]
        distance = hit["distance"] - boost if stem in topics else hit["distance"]
        boosted.append({**hit, "distance": distance})
    return sorted(boosted, key=lambda h: h["distance"])


def select_context(hits: list[dict], max_chunks: int, max_chars: int) -> list[dict]:
    """Keep the best chunks while staying under a size budget (less text = faster answers)."""
    chosen, total = [], 0
    for hit in hits:
        if len(chosen) >= max_chunks:
            break
        if chosen and total + len(hit["text"]) > max_chars:
            continue
        chosen.append(hit)
        total += len(hit["text"])
    return chosen


# ---- keyword matching: catches detail questions whose wording the search model misses ----
STOPWORDS = {
    "what", "are", "your", "you", "the", "about", "tell", "how", "does", "did", "can", "could", "would",
    "this", "that", "with", "for", "and", "any", "there", "have", "has", "from", "which", "who", "when",
    "where", "why", "is", "do", "of", "in", "to", "a", "an", "it", "me", "my", "i", "on", "at", "by", "as",
    "be", "or", "please", "give", "explain", "describe", "detail", "details", "more", "information", "info",
    "know", "want", "like", "say", "show", "list", "name", "also", "its", "was", "were", "will", "get",
}
KEYWORD_WEIGHT = 0.25   # how much a strong word match lowers the distance
MIN_OVERLAP = 0.5       # at least half of the question's meaningful words must appear in the chunk


def normalize_word(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def meaningful_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {normalize_word(w) for w in words if len(w) >= 3 and w not in STOPWORDS}


def apply_keyword_bonus(hits: list[dict], question: str,
                        weight: float = KEYWORD_WEIGHT, min_overlap: float = MIN_OVERLAP) -> list[dict]:
    """Lower the distance of chunks that contain the question's own words, then sort best first."""
    q_words = meaningful_words(question)
    ranked = []
    for hit in hits:
        overlap = len(q_words & meaningful_words(hit["text"])) / len(q_words) if q_words else 0.0
        bonus = weight * overlap if overlap >= min_overlap else 0.0
        ranked.append({
            **hit,
            "raw_distance": hit.get("raw_distance", hit["distance"]),
            "keyword_overlap": round(overlap, 2),
            "distance": hit["distance"] - bonus,
        })
    return sorted(ranked, key=lambda h: h["distance"])


# ---- sections: every chunk keeps the title of the section it came from ----
def _is_heading(line: str, previous_blank: bool) -> bool:
    s = line.strip()
    if not s:
        return False
    if s.startswith("#"):
        return True
    if not previous_blank or len(s) > 70 or len(s.split()) > 9:
        return False
    if s[-1] in ".?!;,":
        return False
    if s[0] in "-*\u2022" or re.match(r"^\d+[.)]\s", s):
        return False
    return True


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split into (heading, body) pairs. Headings are '# ...' lines or short title-like lines."""
    sections, heading, body, previous_blank = [], "", [], True
    for line in text.splitlines():
        if _is_heading(line, previous_blank):
            joined = "\n".join(body).strip()
            if joined:
                sections.append((heading, joined))
            heading, body = line.strip().lstrip("#").strip(), []
        else:
            body.append(line)
        previous_blank = not line.strip()
    joined = "\n".join(body).strip()
    if joined:
        sections.append((heading, joined))
    if not sections and text.strip():
        sections = [("", text.strip())]   # e.g. a file that is a single short line
    return sections