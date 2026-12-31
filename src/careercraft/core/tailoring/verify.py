"""Decide whether a reworded bullet still says only what the original said.

The writer is a language model, and may be reading instructions planted in a
job posting, so its word is not taken for anything. A rewrite with any problem
is dropped and the original kept.

This catches invented figures, skills, names and leadership. It cannot catch
every overstatement, so the user still reviews what passes.
"""

from __future__ import annotations

import re
import unicodedata

from careercraft.core.resume.skills import find_skills
from careercraft.core.tailoring.evidence import stems, supports
from careercraft.core.tailoring.keywords import FILLER, neighbour_skills
from careercraft.core.tailoring.skills import same_thing
from careercraft.models import KeyTerm

_NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        [
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ],
        start=2,
    )
}
_NUMBER_WORDS |= {
    word: str(value)
    for value, word in zip(
        range(20, 100, 10),
        ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"],
        strict=True,
    )
}
#: Quantities without a digit. Each must already be in the original.
_AMOUNTS = re.compile(
    r"\b(doubl|tripl|quadrupl|halv|half|dozen|hundred|thousand|million|billion|twice|tenfold)", re.I
)
_NUMBER_RE = re.compile(r"(?<![\w.])[$€£]?(\d[\d,]*(?:\.\d+)?)\s?(%|percent\b|[kmb]\b|x\b)?", re.I)

#: Words that raise the candidate's standing.
_STANDING = re.compile(
    r"\b(led|lead(?:ing)?|manag\w+|head(?:ed|ing)|direct(?:ed|ing)|spearhead\w*|own(?:ed|ing)"
    r"|oversaw|oversee\w*|supervis\w+|champion\w*|coordinat\w+|chair\w*|drove|driv(?:en|ing)|orchestrat\w+|architect(?:ed|ing)|pioneer\w*|found(?:ed|ing)|mentor\w*"
    r"|expert\w*|sole(?:ly)?|single-handed\w*|award\w*|certified|senior|principal|chief"
    r"|company-wide|enterprise-wide|global(?:ly)?|world-class|industry-leading)\b",
    re.I,
)
#: Words that say the candidate had a part in it rather than doing it alone.
_SHARED = re.compile(r"\b(help|assist|support|contribut|participat|collaborat|co-)", re.I)
_WORD_RE = re.compile(r"[A-Za-z][\w+#.&'-]*")
_MARKUP_RE = re.compile(r"[<>{}\[\]`]|https?:|www\.", re.I)
_IRREGULAR_VERBS = frozenset(
    [
        "built",
        "wrote",
        "ran",
        "made",
        "drove",
        "cut",
        "grew",
        "won",
        "sold",
        "taught",
        "held",
        "kept",
        "brought",
        "set",
        "put",
        "took",
        "gave",
        "found",
        "oversaw",
        "led",
        "spoke",
        "drew",
        "chose",
        "rebuilt",
        "rewrote",
    ]
)
_MAX_NEW_WORDS = 4


def verify_rewrite(
    original: str,
    proposed: str,
    terms: list[KeyTerm],
    *,
    extra_terms: tuple[str, ...] = (),
) -> list[str]:
    """Everything wrong with ``proposed``. An empty list means it may be used."""
    # Look-alike characters, such as full-width digits, must not dodge a check.
    before, after = (unicodedata.normalize("NFKC", t).strip() for t in (original, proposed))
    if not after:
        return ["is empty"]
    if "\n" in after or not after.isprintable():
        return ["is more than one line"]

    problems: list[str] = []
    if _MARKUP_RE.search(after) and not _MARKUP_RE.search(before):
        problems.append("contains markup or a link")
    if len(after) > len(before) * 1.4 + 30:
        problems.append("is much longer than the original")

    old, new = _numbers(before), _numbers(after)
    problems += [f"adds the figure {n}" for n in sorted(new - old)]
    problems += [f"drops the figure {n}" for n in sorted(old - new)]

    known: set[str] = set()
    for name, start, end in find_skills(after, extra_terms=extra_terms):
        wording = after[start:end]
        known |= set(wording.lower().split())
        # Compared by wording: the vocabulary files MariaDB under MySQL, and
        # swapping one for the other is a different claim.
        if not any(_contains(before, w) for w in (wording, *same_thing(wording))):
            problems.append(f"adds the skill {wording if wording else name}")
    problems += [
        f"adds the skill {s}"
        for s in sorted(set(neighbour_skills(after)) - set(neighbour_skills(before)))
        if not _contains(before, s)
    ]
    problems += [
        f"claims {t.term}"
        for t in terms
        if supports(after, t, extra_terms=extra_terms)
        and not supports(before, t, extra_terms=extra_terms)
    ]
    problems += [f"adds the name {w}" for w in _new_names(before, after) if w.lower() not in known]

    had = {m.group(0).lower() for m in _STANDING.finditer(before)}
    raised = {m.group(0).lower() for m in _STANDING.finditer(after)} - had
    problems += [f"raises the candidate's role with '{w}'" for w in sorted(raised)]

    if _SHARED.search(before) and not _SHARED.search(after):
        problems.append("no longer says the candidate had only a part in it")

    if strange := {c for c in after if c.isalpha() and not c.isascii()} - set(before):
        problems.append(f"uses unexpected letters: {' '.join(sorted(strange))}")

    if len(new_words(before, after)) > _MAX_NEW_WORDS:
        problems.append("says too much that the original does not")
    return list(dict.fromkeys(problems))


def new_words(original: str, proposed: str) -> list[str]:
    """Words of substance that the original does not have, for the user to judge.

    No rule can tell a harmless new word from a false one, so they are shown.
    """
    had = set(stems(original))
    words = [w for w in _WORD_RE.findall(proposed) if w.lower() not in FILLER]
    fresh = [w for w in words if not set(stems(w)) <= had]
    return list({w.lower(): w for w in fresh}.values())


def _contains(text: str, name: str) -> bool:
    return re.search(rf"(?<![\w+#]){re.escape(name)}(?![\w+#])", text, re.I) is not None


def _numbers(text: str) -> set[str]:
    found = set()
    for value, unit in _NUMBER_RE.findall(text):
        unit = {"percent": "%"}.get(unit.lower(), unit.lower())
        found.add(value.replace(",", "").rstrip(".") + unit)
    found |= {_NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBER_WORDS}
    return found | {m.group(1).lower() for m in _AMOUNTS.finditer(text)}


def _new_names(before: str, after: str) -> list[str]:
    """Capitalised words the original does not have."""
    had = {w.lower() for w in _words(before)}
    names = []
    for index, word in enumerate(_words(after)):
        if word.lower() in had or not any(c.isupper() for c in word):
            continue
        opens = index == 0 and word[1:].islower()
        if opens and (word.endswith("ed") or word.lower() in _IRREGULAR_VERBS):
            continue
        names.append(word)
    return names


def _words(text: str) -> list[str]:
    return [p for w in _WORD_RE.findall(text) for p in w.strip(".'-&").split("-") if p]
