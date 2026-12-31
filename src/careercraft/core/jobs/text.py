"""Reading the text of a posting.

A posting's layout carries meaning: the same skill is a requirement under
"What you'll need" and a bonus under "Nice to have". This module keeps that
layout when HTML is cleaned, and works out which section each line is in.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Literal

Section = Literal["general", "required", "preferred", "duties", "about", "ignored"]

_HIDDEN_RE = re.compile(r"<(script|style)\b.*?</\1\s*>?", re.I | re.S)
_LIST_ITEM_RE = re.compile(r"<li\b[^<>]*>", re.I)
_BLOCK_RE = re.compile(
    r"</?(?:p|div|br|ul|ol|li|h[1-6]|tr|table|section|article|header|footer|blockquote|hr)\b[^<>]*>",
    re.I,
)
_TAG_RE = re.compile(r"<[^<>]+>")


def html_to_text(raw: str) -> str:
    """Strip tags but keep paragraphs, headings and list items on their own lines."""
    if not raw:
        return ""
    text = raw
    if _BLOCK_RE.search(text):
        # In HTML a source newline is only a space; the tags carry the layout.
        if re.search(r"</(?:script|style)", text, re.I):
            text = _HIDDEN_RE.sub(" ", text)
        text = re.sub(r"\s+", " ", text)
        text = _LIST_ITEM_RE.sub("\n- ", text)
        text = _BLOCK_RE.sub("\n", text)
    text = html.unescape(_TAG_RE.sub(" ", text))
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    # An <li> wrapping a <p> leaves its marker on a line of its own.
    return re.sub(r"^-\n", "- ", "\n".join(ln for ln in lines if ln), flags=re.M).strip(" -\n")


# ---------------------------------------------------------------- sections

#: Checked in order, so "preferred qualifications" is not read as "qualifications".
_HEADINGS: tuple[tuple[Section, str], ...] = (
    (
        "ignored",
        r"benefits|perks|what we offer|we offer|compensation|salary|pay range|equal opportunity"
        r"|how to apply|to apply|application process|interview process|why join|diversity"
        r"|privacy|legal",
    ),
    (
        "preferred",
        r"nice[\s-]to[\s-]haves?|preferred|bonus|plus(?:es)?\b|desir(?:ed|able)|good to have"
        r"|great to have|optional|extra credit|even better",
    ),
    (
        "required",
        r"requirements?|required|qualifications?|must[\s-]haves?|what you(?:'ll| will)? (?:need|bring)"
        r"|what you have|what we(?:'re| are) looking for|who you are|about you|you have$"
        r"|you bring$|skills\b|your (?:background|experience|profile|skills)",
    ),
    (
        "duties",
        r"responsibilit(?:y|ies)|what you(?:'ll| will) (?:do|be doing|work on)|duties"
        r"|the role|about the (?:role|job|position)|your role|day[\s-]to[\s-]day"
        r"|you will$|job description|in this role",
    ),
    ("about", r"about (?:us|the company|the team|[A-Z]\w+)|who we are|our (?:mission|story|team)"),
)
#: What may come before the words above. Anything else, as in "Excellent
#: communication skills", makes the line content rather than a heading.
_LEAD_IN = (
    r"(?:(?:the|our|your|key|core|basic|minimum|main|job|role|technical|essential|additional"
    r"|other|position|general|and|skills|qualifications|experience)\s+)*"
)
_HEADING_RES = tuple((name, re.compile(rf"{_LEAD_IN}(?:{rx})", re.I)) for name, rx in _HEADINGS)

#: Headings that may sit inside a run of text that has lost its line breaks.
_INLINE_HEADING_RE = re.compile(
    r"(?<=[.!?;] )(?=(?:(?:Minimum|Basic|Preferred|Key|Required|Desired)\s+)?"
    r"(?:Requirements|Qualifications|Responsibilities|Skills|Nice[ -]to[ -]have|Must[ -]have"
    r"|Bonus(?: points)?|Benefits|What [Yy]ou(?:'ll| will)? \w+|What [Ww]e [Oo]ffer|About [Uu]s"
    r"|About the \w+)\s*:)"
)
_MARKER_RE = re.compile(r"^(?:[•‣◦⁃∙●○▪■◆➢➤·*\-–—]+\s+|\d{1,2}[.)]\s+)")


@dataclass(frozen=True, slots=True)
class Statement:
    """One line of a posting and the section it falls under."""

    text: str
    section: Section = "general"


def heading_section(line: str) -> Section | None:
    """The section a heading opens, or ``None`` when the line is not one."""
    text = line.strip(" #*_:").replace("’", "'")
    if not text or len(text.split()) > 8 or text.endswith((".", ",", ";")):
        return None
    for name, rx in _HEADING_RES:
        if rx.match(text):
            return name
    return None


def read_posting(text: str) -> list[Statement]:
    """Split a posting into statements, each labelled with its section."""
    out: list[Statement] = []
    section: Section = "general"
    for line in _INLINE_HEADING_RE.sub("\n", text).splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        body = _MARKER_RE.sub("", stripped)
        marked = body != stripped
        head, colon, rest = body.partition(":")

        if colon and not marked and (named := heading_section(head)):
            # "Requirements: Python, SQL" is a heading and its content.
            section = named
            body = rest.strip(" *_")
        elif not marked and (named := heading_section(body)) and not _reads_as_content(body):
            section = named
            continue
        if body:
            out.append(Statement(body, section))
    return out


def _reads_as_content(line: str) -> bool:
    """A short line that names something specific, such as "Python preferred"."""
    if line.startswith("#") or line.endswith(":") or line.startswith("**"):
        return False
    text = line.strip(" *_")
    return "," in text or bool(
        re.search(r"\S+ (?:is )?(?:an? )?(?:required|preferred|plus|bonus|desired)$", text, re.I)
        and not re.match(r"(?:skills|qualifications|experience)\b", text, re.I)
    )
