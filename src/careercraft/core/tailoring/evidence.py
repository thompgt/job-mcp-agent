"""Whether a piece of a resume supports something a posting asks for."""

from __future__ import annotations

import re

from careercraft.core.resume.skills import extract_skills
from careercraft.core.tailoring.keywords import neighbour_skills
from careercraft.models import KeyTerm

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+#]*")


def stem(word: str) -> str:
    """Enough to equate "forecasting" with "forecasts". Not a real stemmer."""
    for suffix in ("ingly", "ing", "ies", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word.removesuffix("e") if len(word) > 4 else word


def stems(text: str) -> list[str]:
    return [stem(w) for w in _WORD_RE.findall(text.lower())]


def skills_in(text: str, extra_terms: tuple[str, ...] = ()) -> set[str]:
    """Known skills in ``text``, lower-cased, including "Python or Go"."""
    return {
        s.lower() for s in [*extract_skills(text, extra_terms=extra_terms), *neighbour_skills(text)]
    }


def supports(text: str, term: KeyTerm, *, extra_terms: tuple[str, ...] = ()) -> bool:
    """Does ``text`` show ``term``?

    Deliberately literal. A near miss is reported as a gap, which the user can
    correct; a false match would put a claim in their resume.
    """
    name = term.term
    if extract_skills(name, extra_terms=extra_terms) or neighbour_skills(f"x, {name}"):
        return name.lower() in skills_in(text, extra_terms)

    if term.kind == "responsibility":
        # The verb is the posting's; what matters is the thing being done.
        wanted = stems(name)[1:]
        return bool(wanted) and set(wanted) <= set(stems(text))

    if " " not in name and name[:1].isupper() and name[1:].islower():
        # "Epic" the product is not "epic" the adjective.
        return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None

    wanted, have = stems(name), stems(text)
    return bool(wanted) and any(
        have[i : i + len(wanted)] == wanted for i in range(len(have) - len(wanted) + 1)
    )


def supported_terms(
    text: str, terms: list[KeyTerm], *, extra_terms: tuple[str, ...] = ()
) -> list[KeyTerm]:
    return [t for t in terms if supports(text, t, extra_terms=extra_terms)]
