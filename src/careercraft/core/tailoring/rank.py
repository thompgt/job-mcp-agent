"""Put the most relevant parts of a resume first, and make it fit.

Nothing is reworded here. Bullets move within their role, projects move within
their section, and whatever is trimmed to fit is reported.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from careercraft.core.matching.keyword import similarities
from careercraft.core.tailoring.evidence import supported_terms
from careercraft.models import (
    ExperienceEntry,
    KeyTerm,
    ParsedResume,
    ProjectEntry,
    TailoredDraft,
    TailoringChange,
)

#: A Letter page of 10pt text with narrow margins. Only a fallback: when the
#: original was a PDF, its own page count says how much fits.
LINES_PER_PAGE = 60
CHARS_PER_LINE = 115

#: A number standing alone, not the digit in "k8s" or "S3".
_METRIC_RE = re.compile(r"(?<![\w.-])[$€£]?\d")
#: Differences smaller than this are noise and do not justify a move.
_STEP = 0.05


@dataclass(slots=True)
class _Bullet:
    text: str
    position: int
    score: float
    terms: list[KeyTerm]


def prioritise(
    resume: ParsedResume,
    terms: list[KeyTerm],
    *,
    description: str = "",
    pages: int | None = 1,
    extra_terms: tuple[str, ...] = (),
) -> TailoredDraft:
    """Reorder and trim ``resume`` for the posting that ``terms`` came from.

    Roles keep their order, because readers and tracking systems expect a
    chronology. Projects have none, so they are ordered by relevance.
    """
    entries: list[ExperienceEntry | ProjectEntry] = [*resume.experience, *resume.projects]
    scored = _score(entries, terms, description, extra_terms)
    changes: list[TailoringChange] = []

    ordered = []
    for entry, bullets in zip(entries, scored, strict=True):
        ranked = sorted(bullets, key=lambda b: (-b.score, b.position))
        changes += _moves(ranked, "experience" if _is_role(entry) else "projects", _label(entry))
        ordered.append(ranked)

    split = len(resume.experience)
    roles = list(zip(resume.experience, ordered[:split], strict=True))
    projects = list(zip(resume.projects, ordered[split:], strict=True))
    by_relevance = sorted(range(len(projects)), key=lambda i: (-_strength(projects[i][1]), i))
    for new, old in enumerate(by_relevance):
        if new < old:
            project, bullets = projects[old]
            found = _unique([t for b in bullets for t in b.terms])
            changes.append(
                TailoringChange(
                    action="moved",
                    section="projects",
                    entry=_label(project),
                    text=project.name,
                    from_position=old + 1,
                    to_position=new + 1,
                    reason=_reason(found),
                )
            )
    projects = [projects[i] for i in by_relevance]

    def build() -> ParsedResume:
        return resume.model_copy(
            deep=True,
            update={
                "experience": [
                    e.model_copy(update={"highlights": [b.text for b in bs]}) for e, bs in roles
                ],
                "projects": [
                    p.model_copy(update={"highlights": [b.text for b in bs]}) for p, bs in projects
                ],
            },
        )

    per_page = _lines_per_page(resume)
    if pages is not None:
        changes += _trim(build, roles, projects, pages * per_page)

    tailored = build()
    estimated, fits = page_estimate(resume, tailored, pages)
    return TailoredDraft(
        resume=tailored,
        changes=changes,
        coverage_before=coverage(resume, terms, extra_terms=extra_terms),
        coverage_after=coverage(tailored, terms, extra_terms=extra_terms),
        estimated_pages=estimated,
        fits=fits,
    )


def page_estimate(
    original: ParsedResume, tailored: ParsedResume, pages: int | None
) -> tuple[float, bool]:
    """How many pages ``tailored`` takes, and whether that is within ``pages``."""
    lines, per_page = estimate_lines(tailored), _lines_per_page(original)
    return round(lines / per_page, 2), pages is None or lines <= pages * per_page


def coverage(
    resume: ParsedResume, terms: list[KeyTerm], *, extra_terms: tuple[str, ...] = ()
) -> float:
    """The share of what is asked for, by weight, that the resume shows.

    Read from the whole resume. The match score reads two bullets per role, so
    it would rise from reordering alone.
    """
    counted = [t for t in terms if t.kind != "responsibility"]
    total = sum(t.weight for t in counted)
    if not total:
        return 0.0
    found = supported_terms(resume.to_full_text(), counted, extra_terms=extra_terms)
    return round(sum(t.weight for t in found) / total, 3)


# ----------------------------------------------------------------- scoring


def _score(
    entries: list[ExperienceEntry | ProjectEntry],
    terms: list[KeyTerm],
    description: str,
    extra_terms: tuple[str, ...],
) -> list[list[_Bullet]]:
    texts = [h for entry in entries for h in entry.highlights]
    closeness = iter(similarities(description, texts))
    out = []
    for entry in entries:
        bullets = []
        for position, text in enumerate(entry.highlights):
            found = supported_terms(text, terms, extra_terms=extra_terms)
            raw = _combined([t.weight for t in found])
            raw += 0.1 * next(closeness) + (0.05 if _METRIC_RE.search(text) else 0.0)
            bullets.append(_Bullet(text, position, round(raw / _STEP) * _STEP, found))
        out.append(bullets)
    return out


def _combined(weights: list[float]) -> float:
    """Each further term counts for less, so a list of tools is not the best bullet."""
    return sum(w * 0.6**i for i, w in enumerate(sorted(weights, reverse=True)))


def _strength(bullets: list[_Bullet]) -> float:
    return _combined([b.score for b in bullets])


# ----------------------------------------------------------------- changes


def _is_role(entry: ExperienceEntry | ProjectEntry) -> bool:
    return isinstance(entry, ExperienceEntry)


def _label(entry: ExperienceEntry | ProjectEntry) -> str:
    if isinstance(entry, ProjectEntry):
        return entry.name
    return " at ".join(part for part in (entry.title, entry.organization) if part)


def _unique(terms: list[KeyTerm]) -> list[KeyTerm]:
    return list({t.term: t for t in terms}.values())


def _reason(terms: list[KeyTerm], text: str = "") -> str:
    parts = []
    for level in ("required", "preferred", "mentioned"):
        names = [t.term for t in terms if t.requirement == level]
        if names:
            parts.append(f"{level}: {', '.join(names[:5])}")
    if parts:
        return "matches " + "; ".join(parts)
    return "gives a figure" if _METRIC_RE.search(text) else "closer to the posting's wording"


def _moves(ranked: list[_Bullet], section: str, label: str) -> list[TailoringChange]:
    """Only upward moves: the others are the same change seen from below."""
    return [
        TailoringChange(
            action="moved",
            section=section,
            entry=label,
            text=bullet.text,
            from_position=bullet.position + 1,
            to_position=new + 1,
            reason=_reason(bullet.terms, bullet.text),
        )
        for new, bullet in enumerate(ranked)
        if new < bullet.position
    ]


# ---------------------------------------------------------------- trimming


def _wrapped(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_LINE))


def _lines_per_page(resume: ParsedResume) -> float:
    """What this resume's own layout fits on a page, if that is known.

    Without this, a dense one-page resume is judged too long and loses bullets
    that were already on the page.
    """
    if not resume.page_count:
        return LINES_PER_PAGE
    return max(LINES_PER_PAGE, estimate_lines(resume) / resume.page_count)


def estimate_lines(resume: ParsedResume) -> int:
    """Roughly how many printed lines this resume takes."""
    lines = 3  # name and contacts
    if resume.summary:
        lines += 1 + _wrapped(resume.summary)
    for entries in (resume.experience, resume.projects):
        if entries:
            lines += 1
        for entry in entries:
            lines += (2 if isinstance(entry, ExperienceEntry) else 1) + sum(
                _wrapped(h) for h in entry.highlights
            )
    if resume.education:
        lines += 1 + sum(
            _wrapped(e.text) + sum(_wrapped(d) for d in e.details) for e in resume.education
        )
    if resume.skill_groups:
        lines += 1 + sum(
            _wrapped(f"{g.category}: {', '.join(g.items)}") for g in resume.skill_groups
        )
    elif resume.skills:
        lines += 1 + _wrapped(", ".join(resume.skills))
    others = [resume.certifications, resume.awards, *(s.lines for s in resume.other_sections)]
    return lines + sum(1 + sum(_wrapped(x) for x in items) for items in others if items)


def _trim(
    build: Callable[[], ParsedResume],
    roles: list[tuple[ExperienceEntry, list[_Bullet]]],
    projects: list[tuple[ProjectEntry, list[_Bullet]]],
    budget: float,
) -> list[TailoringChange]:
    """Drop the weakest bullets until it fits, keeping one in every entry."""
    excess = estimate_lines(build()) - budget
    changes: list[TailoringChange] = []
    entry: ExperienceEntry | ProjectEntry
    while excess > 0:
        candidates: list[tuple[float, int, str, ExperienceEntry | ProjectEntry, list[_Bullet]]] = []
        for index, (role, bullets) in enumerate(roles):
            # An older role gives way before a recent one that is equally relevant.
            recency = 0.2 * (1 - index / len(roles))
            if len(bullets) > 1:
                candidates.append(
                    (bullets[-1].score + recency, -index, "experience", role, bullets)
                )
        for index, (project, bullets) in enumerate(projects):
            if len(bullets) > 1:
                candidates.append((bullets[-1].score, -index, "projects", project, bullets))
        if not candidates:
            break
        _, _, section, entry, bullets = min(candidates, key=lambda c: c[:3])
        dropped = bullets.pop()
        excess -= _wrapped(dropped.text)
        changes.append(
            TailoringChange(
                action="trimmed",
                section=section,
                entry=_label(entry),
                text=dropped.text,
                from_position=dropped.position + 1,
                reason=(
                    f"least relevant left to cut; {_reason(dropped.terms)}"
                    if dropped.terms
                    else "matches nothing the posting asks for"
                ),
            )
        )
    return changes
