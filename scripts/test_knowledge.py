"""Checks for the cleaning of topic files. No server or models needed.

Run:  python -m scripts.test_knowledge
"""
from app.knowledge_rules import (
    apply_keyword_bonus, apply_topic_boost, detect_topics, has_real_content, label_chunk,
    match_semantic_topics, meaningful_words, select_context, split_sections, strip_templates,
)

passed = total = 0


def check(ok: bool, label: str):
    global passed, total
    total += 1
    passed += bool(ok)
    print(("PASS  " if ok else "FAIL  ") + label)


template = "# Projects\n\n(For each project write: its name, what it does, your role.)\n"
check(not has_real_content(strip_templates(template)), "template-only file has no real content")
check(not has_real_content("# Skills"), "a bare heading is not real content")

real = "# Skills\n\nI am skilled in Python and I have built a RAG chatbot with FastAPI."
check(has_real_content(strip_templates(real)), "a file with sentences counts as real content")
check("(" not in strip_templates("Hello there\n(Write something here)\nMore real text"), "placeholder lines are removed")
check("Hello there" in strip_templates("Hello there\n(Write something)") and
      "More real text" in strip_templates("Hello there\n(Write something)\nMore real text"),
      "real lines next to placeholders are kept")
check("secret" not in strip_templates("<!-- secret instructions -->\nI like cricket and chess."),
      "HTML comments are removed")
check(label_chunk("skills", "I know Python.") == "[skills] I know Python.", "chunks are labelled with their topic")
mixed = "# Goals\n\n(Add what you want to learn.)\n\nI want to become a software engineer working on AI products."
check(has_real_content(strip_templates(mixed)), "real sentence under a template still counts")


# --- topic-aware ranking ---
check(detect_topics("What are your skills?") == ["skills"], "topic: skills")
check(detect_topics("Tell me about your projects") == ["projects"], "topic: projects")
check(detect_topics("What are you studying?") == ["education"], "topic: education")
check(detect_topics("What do you do in your free time?") == ["hobbies"], "topic: hobbies")
check(detect_topics("What are your goals?") == ["goals"], "topic: goals")
check(detect_topics("Who are you?") == ["about_me"], "topic: about_me (who are you)")
check(detect_topics("What is your name?") == ["about_me"], "topic: about_me (your name)")
check(detect_topics("Tell me about yourself") == ["about_me"], "topic: about_me (about yourself)")
check(detect_topics("Tell me about Smart Skill-to-Career Mapping") == [], "project title Skill-to-Career does not trigger skills topic")
check(detect_topics("What is your educational background?") == ["education"], "educational background maps to education, not about_me")
check(detect_topics("What is the weather today?") == [], "no topic for unrelated questions")

# --- semantic intent matching ---
anchors = {"goals": [[1.0, 0.0]], "hobbies": [[0.0, 1.0]]}
check(match_semantic_topics([0.95, 0.05], anchors) == ["goals"], "semantic intent picks matching topic")
check(match_semantic_topics([0.1, 0.1], anchors, threshold=0.20) == [], "far query returns no semantic topic")

hits = [  # the real numbers from a run: the generic hobbies chunk ranked first
    {"text": "h" * 300, "source": "hobbies.md", "distance": 0.522},
    {"text": "g" * 300, "source": "goals.md", "distance": 0.537},
    {"text": "p" * 300, "source": "projects.md", "distance": 0.561},
    {"text": "s" * 300, "source": "skills.md", "distance": 0.601},
]
ranked = apply_topic_boost(hits, ["projects"], 0.15)
check(ranked[0]["source"] == "projects.md", "boost puts the matching topic file first")
check(apply_topic_boost(hits, [], 0.15)[0]["source"] == "hobbies.md", "no topic means no change in order")
check(hits[0]["distance"] == 0.522, "boost does not modify the original list")

check(len(select_context(ranked, max_chunks=3, max_chars=5000)) == 3, "at most 3 chunks are kept")
check(len(select_context(ranked, max_chunks=3, max_chars=700)) == 2, "size budget limits the chunks")
check(len(select_context([{"text": "x" * 2000, "source": "a.md", "distance": 0.1}], 3, 100)) == 1,
      "the best chunk is kept even if it is long")
diverse_hits = [
    {"text": "[projects > Alpha] a1", "source": "projects.md", "distance": 0.10},
    {"text": "[projects > Alpha] a2", "source": "projects.md", "distance": 0.12},
    {"text": "[projects > Beta] b1", "source": "projects.md", "distance": 0.20},
    {"text": "[projects > Gamma] c1", "source": "projects.md", "distance": 0.25},
]
chosen_diverse = select_context(diverse_hits, max_chunks=3, max_chars=5000)
check(
    [h["text"] for h in chosen_diverse] == [
        "[projects > Alpha] a1",
        "[projects > Beta] b1",
        "[projects > Gamma] c1",
    ],
    "close distinct sections are covered before repeating the same section",
)

# --- keyword matching ---
check(meaningful_words("What are your skills?") == {"skill"}, "meaningful words drop filler words")
check(meaningful_words("What is your name?") == {"name"}, "meaningful words keep 'name'")
chunk = {"text": "[projects > Digital Me] Digital Me has a Presentation Mode and a Companion Mode. It works from public notes.",
         "source": "projects.md", "distance": 0.80}
boosted = apply_keyword_bonus([chunk], "How does presentation mode work in Digital Me?")
check(abs(boosted[0]["distance"] - 0.55) < 1e-9, "a detail question with matching words gets the full bonus")
check(boosted[0]["raw_distance"] == 0.80, "the original distance is kept for debugging")
far = {"text": "[education] I studied in Hyderabad, India.", "source": "education.md", "distance": 0.85}
check(apply_keyword_bonus([far], "Who is the prime minister of India?")[0]["distance"] == 0.85,
      "one shared word is not enough for a bonus (stays refused)")
check(apply_keyword_bonus([chunk], "")[0]["distance"] == 0.80, "empty question gives no bonus")
order = apply_keyword_bonus([{"text": "unrelated", "source": "a.md", "distance": 0.6}, chunk],
                            "How does presentation mode work in Digital Me?")
check(order[0]["source"] == "projects.md", "chunk with the question's words is ranked first")

# --- sections keep their titles ---
doc = ("Projects\n\nDigital Me \u2014 AI-Powered Digital Twin\n\nDigital Me is an AI-powered version of myself. It has two modes.\n\n"
       "Presentation Mode is for visitors.\n\nSmart Skill Mapper\n\nIt maps skills to careers.")
sections = split_sections(doc)
check(len(sections) == 2, "two project sections found (the empty 'Projects' title is dropped)")
check(sections[0][0].startswith("Digital Me") and "Presentation Mode" in sections[0][1], "first section keeps its title and all its text")
check(sections[1][0] == "Smart Skill Mapper", "second section has its own title")
check(split_sections("I love cricket")[0] == ("", "I love cricket"), "a one-line file is not lost")
check(split_sections("# Skills\n\nI know Python well enough to build apps.")[0][0] == "Skills", "# headings work")
check(label_chunk("projects", "text", "Digital Me") == "[projects > Digital Me] text", "label includes the section title")
check(label_chunk("about_me", "text") == "[about me] text", "underscores in stem become spaces in label")
long_title_doc = (
    "Digital Me \u2014 AI-Powered Digital Twin\n\nFirst project body.\n\n"
    "MarketAI Suite \u2014 Generative AI-Powered Sales and Marketing Intelligence\n\nSecond project body."
)
long_secs = split_sections(long_title_doc)
check(
    len(long_secs) == 2 and long_secs[1][0].startswith("MarketAI Suite"),
    "longer standalone project titles are detected as headings",
)

print(f"\nScore: {passed}/{total}")