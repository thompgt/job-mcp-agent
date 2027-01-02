"""Decide whether a reworded bullet still says only what the original said.

The writer is a language model, and may be reading instructions planted in a
job posting, so its word is not taken for anything. A rewrite with any problem
is dropped and the original kept.

Every word of substance must be explained by the original: the same word, a form
of it, or a listed equivalent (see :mod:`wording`). On top of that, figures must
still describe the same things, and limits such as "helped", "not" or "tested"
must survive. It cannot catch every overstatement, so the user still reviews
what passes. ``evals/rewrites`` measures how often it is wrong.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from careercraft.core.resume.skills import find_skills
from careercraft.core.tailoring.evidence import stems, supports
from careercraft.core.tailoring.keywords import FILLER, neighbour_skills
from careercraft.core.tailoring.skills import one_spelling, same_thing
from careercraft.core.tailoring.wording import (
    PAST,
    is_plain,
    plain_phrases,
    root,
    same_meaning,
    unexplained,
    words,
)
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
#: Quantities without a digit, and what they equal. Each must already be there.
_AMOUNTS = re.compile(
    r"\b(doubl|tripl|quadrupl|halv|half|dozen|hundred|thousand|million|billion|twice|tenfold)", re.I
)
_AMOUNT_VALUES = {
    "doubl": "2x",
    "twice": "2x",
    "tripl": "3x",
    "quadrupl": "4x",
    "tenfold": "10x",
    "halv": "50%",
    "half": "50%",
    "dozen": "12",
}
_SHOWN_AS = {"2x": "doubled", "3x": "tripled", "4x": "quadrupled", "10x": "tenfold"}
_NUMBER_RE = re.compile(
    r"(?<![\w.])([$€£]?)(\d[\d,]*(?:\.\d+)?)\s?(%|percent\b|(?:k|m|b|thousand|million|billion)\b|x\b)?",
    re.I,
)
_SCALE = {"k": 3, "thousand": 3, "m": 6, "million": 6, "b": 9, "billion": 9}

#: Words that raise the candidate's standing.
_STANDING = re.compile(
    r"\b(led|lead(?:ing)?|manag\w+|head(?:ed|ing)|direct(?:ed|ing)|spearhead\w*|own(?:ed|ing)"
    r"|oversaw|oversee\w*|supervis\w+|champion\w*|coordinat\w+|chair\w*|drove|driv(?:en|ing)|orchestrat\w+|architect(?:ed|ing)|pioneer\w*|found(?:ed|ing)|mentor\w*"
    r"|expert\w*|sole(?:ly)?|single-handed\w*|award\w*|certified|senior|principal|chief"
    r"|company-wide|enterprise-wide|global(?:ly)?|world-class|industry-leading)\b",
    re.I,
)
#: What the original may say instead of a word above, without being raised.
_SAME_STANDING = (
    ("manage", "administer", "supervise", "oversee", "head", "lead", "direct"),
    ("coordinate", "organize", "arrange", "plan", "schedule"),
    ("mentor", "coach", "guide"),
)
#: Words that say the candidate had a part in it rather than doing it alone.
_SHARED = re.compile(r"\b(help|assist|support|contribut|participat|collaborat|co-)", re.I)
#: Work that stops short of doing the thing itself. Each line is one kind: the
#: words that mark it, then others that would still say so.
_TENTATIVE = tuple(
    (marks.split(), [*marks.split(), *also.split()])
    for marks, also in (
        ("research investigate explore study options", "analyze examine assess evaluate"),
        ("propose proposal recommend recommendation suggest suggestion", ""),
        ("draft", "write prepare author"),
        ("plan", "design organize schedule arrange"),
        ("prototype mockup pilot trial experiment", ""),
        ("test check verify validate qa", "review inspect examine audit"),
        ("review assess evaluate appraise", "analyze examine check"),
        ("shadow observe", ""),
        ("attend participate", "join"),
        ("document", "describe record write"),
        ("learn", "study train"),
        ("try attempt aim intend", ""),
    )
)
#: Words that make a statement smaller. Dropping one makes the claim bigger.
_LIMITS: tuple[tuple[str, str], ...] = (
    (r"up to|at most|no more than|maximum", "'up to'"),
    (r"estimated|projected|expected|potential(?:ly)?|forecasted", "that it is an estimate"),
    (r"planned|proposed|prototype|pilot|mock-?up|trial|proof of concept|beta", "how far it got"),
    (r"partial(?:ly)?|part of|some of", "that it was only part"),
    (r"attempted|tried|aimed", "that it was an attempt"),
)
_LIMIT_RES = [(re.compile(rf"\b(?:{rx})\b", re.I), name) for rx, name in _LIMITS]
#: Past this many unexplained words, a list of them is no help.
_MAX_LISTED = 4
_NEGATION = re.compile(
    r"\b(not|never|without|none|nobody|nothing|neither|nor|no|cannot|zero|avoid\w*|rather than"
    r"|others?|exclud\w*|except|lack\w*)\b|n't\b",
    re.I,
)
#: Verbs that claim a result or an authority. One of these never stands in for a
#: plainer verb unless the original has a word for it.
_BIG_ACTS = frozenset(
    root(w)
    for w in [
        "ship",
        "launch",
        "deploy",
        "release",
        "publish",
        "sign",
        "approve",
        "authorize",
        "win",
        "earn",
        "eliminate",
        "eradicate",
        "save",
        "close",
        "hire",
        "fire",
        "chair",
        "invent",
        "patent",
        "solve",
        "negotiate",
        "certify",
        "train",
        "teach",
        "lecture",
        "present",
        "design",
        "lead",
        "head",
        "run",
        "diagnose",
        "treat",
        "prescribe",
        "perform",
        "operate",
        "found",
        "secure",
        "achieve",
        "exceed",
        "outperform",
        "transform",
        "revolutionize",
        "implement",
        "deliver",
        "sell",
        "represent",
        "serve",
        "act",
        "qualify",
        "graduate",
        "sit",
        "join",
    ]
)
#: Too general to say what was measured: in "load time by 40%", it is the load.
_MEASURES = frozenset("time times rate rates level levels number numbers count".split())  # noqa: SIM905
_TOTAL = re.compile(
    r"\b(all|entire(?:ly)?|every|always|whole|full(?:y)?|complete(?:ly)|only)\b", re.I
)
_WORD_RE = re.compile(r"[A-Za-z][\w+#.&'-]*")
_MARKUP_RE = re.compile(r"[<>{}\[\]`]|https?:|www\.", re.I)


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

    before, after = (one_spelling(t) for t in (before, after))
    old, new = _numbers(before), _numbers(after)
    problems += [f"adds the figure {_SHOWN_AS.get(n, n)}" for n in sorted(new - old)]
    problems += [f"drops the figure {_SHOWN_AS.get(n, n)}" for n in sorted(old - new)]
    if not problems:
        problems += _moved_figures(before, after)

    known = _spelled_out(before, after)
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
    raised = {w for w in raised if not _had_standing(before, w)}
    problems += [f"raises the candidate's role with '{w}'" for w in sorted(raised)]

    problems += _lost_limits(before, after)

    if strange := {c for c in after if c.isalpha() and not c.isascii()} - set(before):
        problems.append(f"uses unexpected letters: {' '.join(sorted(strange))}")

    plain_before, plain_after = plain_phrases(before), plain_phrases(after)
    spare = _plain_swaps(plain_before, plain_after)
    unheard = [
        w
        for w in unexplained(plain_before, plain_after)
        if w not in known and w not in spare and w not in _NUMBER_WORDS and not _AMOUNTS.match(w)
    ]
    if len(unheard) > _MAX_LISTED:
        problems.append("says too much that the original does not")
    else:
        problems += [f"says '{w}', which the original does not" for w in unheard]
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


def _figures(text: str) -> list[tuple[str, int, int]]:
    """Each figure in one form, so "12k" is "12,000", with where it stands."""
    found = []
    for m in _NUMBER_RE.finditer(text):
        currency, digits, unit = m[1], m[2].replace(",", "").rstrip("."), (m[3] or "").lower()
        value = Decimal(digits).scaleb(_SCALE.get(unit, 0))
        unit = "%" if unit in ("%", "percent") else "x" if unit == "x" else ""
        found.append((f"{currency}{value.normalize():f}{unit}", m.start(), m.end()))
    for m in re.finditer(r"[a-z]+", text, re.I):
        if m[0].lower() in _NUMBER_WORDS:
            found.append((_NUMBER_WORDS[m[0].lower()], m.start(), m.end()))
    for m in _AMOUNTS.finditer(text):
        if not any(start <= m.start() < end for _, start, end in found):
            name = m[1].lower()
            found.append((_AMOUNT_VALUES.get(name, name), m.start(), m.end()))
    return sorted(found, key=lambda f: f[1])


def _numbers(text: str) -> set[str]:
    return {value for value, _, _ in _figures(text)}


_CLAUSE_END = re.compile(
    r"[,;:]\s|\b(?:while|whereas|whilst|after|before|by(?!\s+[$€£]?\d))\b", re.I
)
_CHANGE = tuple(
    "reduce cut lower decrease shrink trim drop increase raise grow boost improve lift".split()  # noqa: SIM905
)


def _moved_figures(before: str, after: str) -> list[str]:
    """Figures that are all still there but now describe something else."""
    old, new = _figures(before), _figures(after)
    problems = []
    for value, start, end in new:
        places = [f for f in old if f[0] == value]
        here = _place(after, start, end)
        theirs = [_place(before, s, e) for _, s, e in places]
        if not any(_fits(here, was) for was in theirs):
            problems.append(f"uses the figure {_SHOWN_AS.get(value, value)} for something else")
            continue
        # "4 cashiers and 12 lanes" must not become "12 cashiers and 4 lanes".
        counted = here.counts
        if counted and not any(w.counts and same_meaning(counted, w.counts) for w in theirs):
            others = [_place(before, s, e) for v, s, e in old if v != value]
            if any(o.counts and same_meaning(counted, o.counts) for o in others):
                problems.append(f"uses the figure {_SHOWN_AS.get(value, value)} for something else")
    return problems


@dataclass(frozen=True)
class _Place:
    """What surrounds a figure: its preposition, what it counts, what it measures."""

    preposition: str
    counts: str
    measures: str
    clause: tuple[str, ...]


def _place(text: str, start: int, end: int) -> _Place:
    breaks = list(_CLAUSE_END.finditer(text))
    left = text[max((b.end() for b in breaks if b.end() <= start), default=0) : start]
    right = text[end : min((b.start() for b in breaks if b.start() >= end), default=len(text))]
    preposition = re.search(r"\b(from|to|by)\s+[$€£]?$", left, re.I)
    before = [w for w in words(left) if _has_substance(w)]
    after = [w for w in words(right) if _has_substance(w)]
    follows = re.match(r"[\s-]*([a-z]+)", right, re.I)
    counts = follows[1].lower() if follows and _has_substance(follows[1]) else ""
    # "Cut costs by 9", not "used by 9 planners".
    changed = any(same_meaning(w, c) for w in words(left) for c in _CHANGE)
    measured = [w for w in before if w not in _MEASURES] or before
    role = preposition[1].lower() if preposition else ""
    return _Place(
        preposition=role,
        counts="" if text[:end].endswith("%") else counts,
        measures=measured[-1] if role == "by" and measured and changed else "",
        clause=(*before, *after),
    )


def _has_substance(word: str) -> bool:
    return (
        not is_plain(word)
        and word.lower() not in _NUMBER_WORDS
        and not any(same_meaning(word, c) for c in _CHANGE)
    )


def _fits(here: _Place, was: _Place) -> bool:
    if {here.preposition, was.preposition} == {"from", "to"}:
        return False
    if was.measures and here.measures:
        return same_meaning(was.measures, here.measures)
    if was.measures:
        return not here.clause or any(same_meaning(was.measures, w) for w in here.clause)
    return True


def _had_standing(before: str, raised: str) -> bool:
    had = {root(w) for w in words(before)}
    return root(raised) in had or any(
        root(raised) in {root(w) for w in line} and had & {root(w) for w in line}
        for line in _SAME_STANDING
    )


def _lost_limits(before: str, after: str) -> list[str]:
    """Parts of the original that kept the claim small, and are gone."""
    problems = []
    acts_before, acts_after = _acts(plain_phrases(before)), _acts(plain_phrases(after))
    new_acts = [a for a in acts_after if not any(same_meaning(a, b) for b in acts_before)]

    shared = _SHARED.search(before)
    if shared and not _SHARED.search(after):
        problems.append("no longer says the candidate had only a part in it")
    elif shared:
        # "Helped design and grade exams" is not "designed exams and helped grade".
        helped_with = words(before[shared.end() :])
        problems += [
            f"no longer says the candidate only helped with '{act}'"
            for act in new_acts
            if not _SHARED.match(act)
            and not is_plain(act)
            and any(same_meaning(act, w) for w in helped_with)
        ]

    had, have = ({root(w) for w in words(f"{t} {plain_phrases(t)}")} for t in (before, after))
    for marks, still_says in _TENTATIVE:
        if new_acts and had & {root(w) for w in marks} and not have & {root(w) for w in still_says}:
            problems.append(f"claims '{new_acts[0]}' where the original only says less")
            break

    for pattern, name in _LIMIT_RES:
        if pattern.search(plain_phrases(before)) and not pattern.search(after):
            problems.append(f"no longer says {name}")

    denied, still = _NEGATION.search(before), _NEGATION.search(after)
    if denied and not still:
        problems.append("drops a 'not' or 'without'")
    elif still and not denied:
        problems.append("adds a 'not' or 'without'")
    elif denied and still:
        about, now = _denied(before, denied), _denied(after, still)
        found = sum(any(same_meaning(a, b) for b in now) for a in about)
        if about and found <= len(about) / 2:
            problems.append("moves a 'not' or 'without' to something else")

    if (total := _TOTAL.search(after)) and not _TOTAL.search(before):
        frequency = (
            re.search(r"\bevery\b|\beach\b|ly\b", before, re.I) and total[0].lower() == "every"
        )
        if not frequency:
            problems.append(f"widens the claim with '{total[0].lower()}'")
    return problems


def _plain_swaps(before: str, after: str) -> set[str]:
    """New verbs that only replace an old word: "Fielded calls" for "Took calls".

    No list has every ordinary verb, and refusing all unknown ones refuses most
    honest rewrites. So an unknown verb is let through when something was taken
    out to make room for it, it claims no result or authority, and the original
    was not limited. What it was done to is still checked word by word.
    """
    was, now = words(before), words(after)
    acts = _acts(after)
    limits = {root(w) for marks, _ in _TENTATIVE for w in marks}
    gone = [
        w
        for w in dict.fromkeys(was)
        if not is_plain(w) and not any(same_meaning(w, n) for n in now)
    ]
    if _SHARED.search(before) or any(root(w) in limits for w in _acts(before)):
        return set()
    fresh = [w for w in unexplained(before, after) if w in acts or _reads_as_verb(after, w)]
    if len(fresh) > len(gone):
        return set()
    return {
        w
        for w in fresh
        if root(w) not in _BIG_ACTS
        and not _STANDING.fullmatch(w)
        and not any(same_meaning(w, c) for c in _CHANGE)
    }


def _reads_as_verb(text: str, word: str) -> bool:
    """ "to classify emails" or "by standardizing names"."""
    found = re.search(rf"\b(to|by|and|for)\s+{re.escape(word)}\s+\w", text, re.I)
    return found is not None and (found[1].lower() == "to" or word.endswith("ing"))


def _spelled_out(before: str, after: str) -> set[str]:
    """Words that spell out an abbreviation, or an abbreviation of words, in ``before``."""
    explained: set[str] = set()
    for short, long, wants in ((before, after, True), (after, before, False)):
        tokens = re.findall(r"[A-Za-z]+", long)
        for name in set(re.findall(r"\b[A-Z]{2,5}\b", short)):
            for i in range(len(tokens) - len(name) + 1):
                run = tokens[i : i + len(name)]
                if "".join(w[0] for w in run).upper() == name:
                    explained |= {w.lower() for w in run} if wants else {name.lower()}
    return explained


def _denied(text: str, match: re.Match[str]) -> list[str]:
    """What a negation is about: the words after it, or before it if it ends the text."""
    right = [w for w in words(text[match.end() :]) if not is_plain(w)][:3]
    return right or [w for w in words(text[: match.start()]) if not is_plain(w)][-4:]


def _acts(text: str) -> list[str]:
    """What the candidate says they did: past-tense verbs that open a clause."""
    acts = []
    opens = True
    for piece in re.findall(r"[A-Za-z][\w'-]*|[,;:]", text):
        word = piece.lower()
        if opens and (word.endswith("ed") or word in PAST):
            acts.append(word)
            opens = False
        else:
            # An adverb does not use up the opening: "then quickly built".
            opens = (
                piece in ",;:"
                or word in ("and", "then", "but", "also")
                or (opens and word.endswith("ly"))
            )
    return acts


def _new_names(before: str, after: str) -> list[str]:
    """Capitalised words the original does not have."""
    had = {w.lower() for w in _words(before)}
    names = []
    # The "K" of "5.5K" belongs to the figure.
    for index, word in enumerate(_words(_NUMBER_RE.sub(" ", after))):
        if word.lower() in had or not any(c.isupper() for c in word):
            continue
        opens = index == 0 and word[1:].islower()
        if opens and (word.endswith("ed") or word.lower() in PAST):
            continue
        names.append(word)
    return names


def _words(text: str) -> list[str]:
    return [p for w in _WORD_RE.findall(text) for p in w.strip(".'-&").split("-") if p]
