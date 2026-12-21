"""The emoji of a chapter or an activity.

It lives in ``extra_metadata["emoji"]`` (no column of its own), next to
whatever else that field holds. This module is the one place that reads it,
checks a new one, and picks a fitting default for content an assistant made
without choosing one.
"""

from __future__ import annotations

import re
import zlib
from typing import Annotated, Any

from pydantic import AfterValidator, Field

# The web component ignores anything longer. Counted in UTF-16 units, as
# JavaScript does, so what passes here always shows there.
MAX_EMOJI = 16

_VS16 = "️"
_PICTURE = (
    "[©®‼⁉™ℹ↔-↙↩↪⌚⌛⌨⏏"
    "⏩-⏳⏸-⏺Ⓜ▪▫▶◀◻-◾☀-➿"
    "⤴⤵⬅-⬇⬛⬜⭐⭕〰〽㊗㊙"
    "\U0001f004\U0001f0cf\U0001f170\U0001f171\U0001f17e\U0001f17f\U0001f18e\U0001f191-\U0001f19a"
    "\U0001f201\U0001f202\U0001f21a\U0001f22f\U0001f232-\U0001f23a\U0001f250\U0001f251"
    "\U0001f300-\U0001f3fa\U0001f400-\U0001f64f\U0001f680-\U0001f6ff\U0001f7e0-\U0001f7eb\U0001f7f0"
    "\U0001f90c-\U0001f9ff\U0001fa70-\U0001faff]"
)
_PART = f"{_PICTURE}(?:{_VS16}|[\U0001f3fb-\U0001f3ff])?"
_ONE_EMOJI = re.compile(
    "(?:"
    "[\U0001f1e6-\U0001f1ff]{2}"  # a flag
    f"|[0-9#*]{_VS16}?⃣"  # a keycap
    "|\U0001f3f4[\U000e0020-\U000e007e]+\U000e007f"  # a region's flag
    f"|{_PART}(?:‍{_PART})*"
    ")"
)
# Symbols drawn as plain text unless the emoji form is asked for.
_TEXT_STYLE = re.compile(
    "[©®‼⁉™ℹ↔-↙↩↪⌨⏏⏭-⏯⏱⏲"
    "⏸-⏺Ⓜ▪▫▶◀☀-☄☎☑☘☝☠☢☣"
    "☦☪☮☯☸-☺♀♂♟♠♣♥♦♨♻♾"
    "⚒⚔-⚗⚙⚛⚜⚠⚰⚱⛈⛏⛑⛓⛩⛰⛱"
    "⛴⛷-⛹✂✈✉✌✍✏✒✔✖✝✡✳✴"
    "❄❇❣❤➡⤴⤵⬅-⬇〰〽㊗㊙]"
)


def _fits(value: str) -> bool:
    return len(value.encode("utf-16-le", "surrogatepass")) // 2 <= MAX_EMOJI


def emoji_of(extra_metadata: Any) -> str | None:
    """The emoji stored on an item, by the same rule the web reads it with."""
    value = extra_metadata.get("emoji") if isinstance(extra_metadata, dict) else None
    if not isinstance(value, str) or not value.strip() or not _fits(value):
        return None
    return value.strip()


def clean_emoji(value: Any) -> str | None:
    """`value` when it is exactly one emoji, else None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not _ONE_EMOJI.fullmatch(value):
        return None
    if _TEXT_STYLE.fullmatch(value):
        value += _VS16
    return value if _fits(value) else None


def _checked(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    emoji = clean_emoji(value)
    if emoji is None:
        raise ValueError("must be exactly one emoji, without text around it")
    return emoji


def _checked_or_empty(value: str | None) -> str | None:
    return None if value is None else _checked(value) or ""


# Tool parameters: one emoji for a new item, or the emoji an update sets, where
# an empty string takes the current one away.
NewEmoji = Annotated[
    str | None,
    Field(
        max_length=MAX_EMOJI,
        description="One emoji shown as its icon, specific to the subject; omit to get a fitting default.",
    ),
    AfterValidator(_checked),
]
EmojiChange = Annotated[
    str | None,
    Field(max_length=MAX_EMOJI, description="One emoji shown as its icon; an empty string removes it."),
    AfterValidator(_checked_or_empty),
]


def emoji_patch(emoji: str) -> dict:
    """The ``extra_metadata`` that sets (or, when empty, removes) the emoji.
    The services merge it into what the item already holds."""
    return {"emoji": emoji or None}


# ─── defaults ────────────────────────────────────────────────────────────────

# Subjects first, then the part an item plays in a course. The first row with a
# word of the name wins; a trailing * matches any ending.
_WORDS: tuple[tuple[str, str], ...] = (
    ("🔐", "password* authentication encrypt* cryptograph* login mfa"),
    ("🎣", "phishing"),
    ("🛡️", "security cybersecurity cyber* privacy gdpr threat* malware firewall*"),
    ("🤖", "ai ml robot* chatbot* llm llms gpt automation neural"),
    ("🗄️", "database* sql postgres* mysql storage"),
    ("🌐", "network* internet web website* http dns browser* router* tcp ip"),
    ("🐍", "python"),
    ("💻", "code coding programming programmer* software developer* javascript typescript java html css api apis git computer* algorithm* debug*"),
    ("☁️", "cloud aws azure kubernetes docker devops"),
    ("📊", "data statistic* analytics chart* graph* spreadsheet* excel dashboard* metric* kpi kpis"),
    ("🎲", "probability chance"),
    ("📐", "geometry triangle* angle* trigonometr*"),
    ("🧮", "math maths mathematic* algebra calculus equation* arithmetic number* fraction*"),
    ("🐋", "whale* dolphin*"),
    ("🪸", "reef* coral*"),
    ("🐟", "fish fishing fishes"),
    ("🌊", "ocean* sea seas marine wave* tide* underwater"),
    ("💧", "water hydrat* river* lake*"),
    ("🌋", "volcano* geolog* earthquake*"),
    ("🌦️", "weather climate meteorolog*"),
    ("♻️", "recycl* sustainab* waste"),
    ("🔋", "battery batteries"),
    ("⚡", "energy electric* voltage solar"),
    ("🪐", "planet* space astronom* galax* star stars universe orbit*"),
    ("🧬", "dna gene genes genetic* biolog* cell cells evolution"),
    ("🌱", "plant* garden* botan* agricultur* farm* photosynthesis soil"),
    ("🐾", "animal* wildlife pet pets dog dogs cat cats"),
    ("⚗️", "chemi* molecul* reaction* acid*"),
    ("⚛️", "physic* atom* quantum nuclear"),
    ("🔬", "science scientific laborator* lab labs microscop* experiment*"),
    ("🧠", "brain* psycholog* memory mindset cognitive neuro*"),
    ("🫀", "heart cardio* anatomy"),
    ("🩺", "health* medic* clinic* nurs* patient* doctor* disease*"),
    ("⛑️", "safety emergency accident* aid"),
    ("🥗", "nutrition* diet* vitamin*"),
    ("🍳", "cook* recipe* kitchen food baking culinary"),
    ("☕", "coffee espresso barista"),
    ("🏃", "fitness sport* workout* marathon*"),
    ("🧘", "yoga meditat* mindful* wellbeing stress breath*"),
    ("💰", "money financ* budget* invest* accounting bank* tax taxes"),
    ("🏷️", "price pricing discount*"),
    ("🤝", "negotiat* partner* sales selling client* customer*"),
    ("📣", "marketing advert* brand* campaign* audience*"),
    ("🧭", "leader* strategy vision ethic* career*"),
    ("👥", "team* collaborat* people hr hiring recruit* community"),
    ("💬", "communicat* conversation* feedback speaking language* dialogue"),
    ("⚖️", "law legal compliance regulation* contract* rights"),
    ("🏛️", "history historical ancient rome roman greek government politic* empire*"),
    ("🗺️", "geograph* map maps travel"),
    ("🎵", "music* song* guitar piano rhythm melody"),
    ("📷", "photo* camera*"),
    ("🎨", "art arts design* paint* color* colour* drawing creativ* typography"),
    ("✍️", "writing write essay* grammar storytelling copywriting"),
    ("⏱️", "time productivity schedul* deadline*"),
    ("🔧", "repair* maintenance install* mechanic* engine* troubleshoot*"),
    ("📈", "growth economic* market* business startup* trend*"),
    ("🏁", "final finish"),
    ("👋", "welcome introduction intro introducing hello overview orientation onboarding"),
    ("🚀", "start started begin* basics fundamental* foundation* first launch*"),
    ("🔁", "recap review* summary summar* conclusion revision wrap takeaway*"),
    ("❓", "quiz* test tests check exam* question* assessment*"),
    ("📝", "assignment* homework project* essay worksheet* task*"),
    ("🎯", "practice practise exercise* challenge* goal* objective* drill* case"),
    ("🧰", "tool tools toolkit resource* template*"),
    ("🎬", "video* film* movie* watch*"),
    ("📚", "glossary reading vocabular* reference* book*"),
)


def _rows() -> list[tuple[str, frozenset[str], tuple[str, ...]]]:
    out = []
    for emoji, words in _WORDS:
        split = words.split()
        out.append((
            emoji,
            frozenset(w for w in split if not w.endswith("*")),
            tuple(w[:-1] for w in split if w.endswith("*")),
        ))
    return out


_RULES = _rows()
# What an item is, when its name says nothing about the subject.
_KINDS = {
    "chapter": "🗂️",
    "video": "🎬",
    "youtube": "🎬",
    "document": "📄",
    "pdf": "📄",
    "quiz": "❓",
    "flashcards": "🃏",
    "assignment": "📝",
    "practice": "🎯",
    "play": "🎮",
    "scorm": "📦",
}
_PAGES = ("📖", "📘", "💡", "🔎")


def default_emoji(name: str, kind: str = "page") -> str:
    """A fitting emoji for an item nobody chose one for: by the words of its
    name, else by its kind. The same name always gives the same one."""
    words = re.findall(r"[^\W_]+(?:['\u2019][^\W_]+)*", (name or "").lower())
    for emoji, exact, starts in _RULES:
        if any(w in exact or w.startswith(starts) for w in words):
            return emoji
    return _KINDS.get(kind) or _PAGES[zlib.crc32(" ".join(words).encode()) % len(_PAGES)]


def new_item_emoji(emoji: str | None, name: str, kind: str = "page") -> str:
    """The emoji a new item gets: the one given, else a default."""
    return clean_emoji(emoji) or default_emoji(name, kind)
