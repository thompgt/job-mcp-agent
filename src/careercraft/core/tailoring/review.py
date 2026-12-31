"""Turn tailoring into decisions the user can accept or reject one at a time.

A saved version is the original resume plus these decisions. It is rebuilt from
the original on every change, so rejecting one always restores what was there.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from careercraft.core.tailoring.rank import prioritise
from careercraft.core.tailoring.skills import (
    listed_groups,
    plan_skills,
    posting_spelling,
    tailor_skills,
)
from careercraft.errors import NotFound
from careercraft.models import (
    KeyTerm,
    ParsedResume,
    ProjectEntry,
    RewriteCheck,
    SkillGroup,
    TailoringDecision,
)

Section = Literal["experience", "projects"]


def propose_decisions(
    resume: ParsedResume,
    terms: list[KeyTerm],
    *,
    description: str = "",
    pages: int | None = 1,
    extra_terms: tuple[str, ...] = (),
) -> list[TailoringDecision]:
    """Everything tailoring would change, before any rewording."""
    found = _skill_decisions(resume, terms, extra_terms)
    found += _bullet_decisions(resume, terms, description, pages, extra_terms)
    return [d.model_copy(update={"id": f"c{i}"}) for i, d in enumerate(found, start=1)]


def _bullet_decisions(
    resume: ParsedResume,
    terms: list[KeyTerm],
    description: str,
    pages: int | None,
    extra_terms: tuple[str, ...],
) -> list[TailoringDecision]:
    every = prioritise(resume, terms, description=description, pages=None, extra_terms=extra_terms)
    fitted = prioritise(
        resume, terms, description=description, pages=pages, extra_terms=extra_terms
    )
    moved_projects = _original_positions(resume.projects, every.resume.projects)
    entries: list[tuple[Section, int, str, list[str], list[str], list[str]]] = [
        (
            "experience",
            i,
            " at ".join(p for p in (role.title, role.organization) if p),
            role.highlights,
            every.resume.experience[i].highlights,
            fitted.resume.experience[i].highlights,
        )
        for i, role in enumerate(resume.experience)
    ]
    entries += [
        (
            "projects",
            old,
            project.name,
            resume.projects[old].highlights,
            project.highlights,
            fitted.resume.projects[new].highlights,
        )
        for new, (old, project) in enumerate(
            zip(moved_projects, every.resume.projects, strict=True)
        )
    ]

    out: list[TailoringDecision] = []
    if moved_projects != sorted(moved_projects):
        out.append(
            _decision(
                "reorder",
                "projects",
                before=[p.name for p in resume.projects],
                after=[p.name for p in every.resume.projects],
                reason="the most relevant projects first",
            )
        )
    for section, position, label, before, ranked, kept in entries:
        where: dict[str, Any] = {"entry": label, "position": position}
        reasons = {(c.action, c.text): c.reason for c in fitted.changes if c.entry == label}
        if ranked != before:
            top = next(
                (reasons[("moved", b)] for b in ranked if ("moved", b) in reasons), "relevance"
            )
            out.append(
                _decision(
                    "reorder", section, before=before, after=ranked, reason=f"first {top}", **where
                )
            )
        # Trimming only ever takes from the end of the ranked list.
        for bullet in ranked[len(kept) :]:
            out.append(
                _decision(
                    "trim",
                    section,
                    before=[bullet],
                    reason=reasons.get(("trimmed", bullet), "to fit the page"),
                    **where,
                )
            )
    return out


def _skill_decisions(
    resume: ParsedResume, terms: list[KeyTerm], extra_terms: tuple[str, ...]
) -> list[TailoringDecision]:
    plan = plan_skills(resume, terms, extra_terms=extra_terms)
    accept = tuple(p.skill for p in plan.proposals)
    tailored, _, _ = tailor_skills(resume, terms, accept=accept, extra_terms=extra_terms)
    groups = listed_groups(resume)
    categories = [g.category for g in groups]
    ranked = {g.category: g.items for g in tailored.skill_groups}

    out = [
        _decision(
            "add_skill",
            "skills",
            entry=p.category,
            position=categories.index(p.category) if p.category in categories else None,
            after=[p.skill],
            reason=f"{p.requirement} by the posting; shown by: {p.evidence}",
            accepted=False,
        )
        for p in plan.proposals
    ]
    if len(set(categories)) == len(categories):
        after = [g.category for g in tailored.skill_groups if g.category in categories]
        if after != categories:
            out.append(
                _decision(
                    "reorder",
                    "skills",
                    before=categories,
                    after=after,
                    reason="the most relevant categories first",
                )
            )
    for position, group in enumerate(groups):
        spelled = [posting_spelling(item, terms) for item in group.items]
        out += [
            _decision(
                "respell",
                "skills",
                entry=group.category,
                position=position,
                before=[old],
                after=[new],
                reason="another name for the same thing, as the posting writes it",
            )
            for old, new in zip(group.items, spelled, strict=True)
            if old != new
        ]
        after = [item for item in ranked[group.category] if item in spelled]
        if after != spelled and categories.count(group.category) == 1:
            out.append(
                _decision(
                    "reorder",
                    "skills",
                    entry=group.category,
                    position=position,
                    before=group.items,
                    after=after,
                    reason="skills the posting asks for first",
                )
            )
    return out


def add_rewrites(
    resume: ParsedResume, decisions: list[TailoringDecision], checks: Iterable[RewriteCheck]
) -> list[TailoringDecision]:
    """Offer checked rewrites, not yet accepted. A newer one replaces an older one."""
    out = list(decisions)
    number = max((int(d.id[1:]) for d in out), default=0)
    for check in checks:
        if not check.usable or check.proposed == check.original:
            continue
        section, position, label = _find_bullet(resume, check.original)
        out = [d for d in out if not (d.kind == "reword" and d.before == [check.original])]
        number += 1
        words = f"; new words: {', '.join(check.new_words)}" if check.new_words else ""
        out.append(
            _decision(
                "reword",
                section,
                id=f"c{number}",
                entry=label,
                position=position,
                before=[check.original],
                after=[check.proposed],
                reason=f"closer to the posting's wording{words}",
                accepted=False,
            )
        )
    return out


def decide(
    decisions: list[TailoringDecision], *, accept: Iterable[str], reject: Iterable[str]
) -> list[TailoringDecision]:
    """Record the user's answers. An unknown id is an error, not a no-op."""
    answers = dict.fromkeys(accept, True) | dict.fromkeys(reject, False)
    known = {d.id for d in decisions}
    if unknown := sorted(set(answers) - known):
        raise NotFound(
            "tailoring decision", unknown[0], remedy="Use the ids in this version's decisions."
        )
    return [d.model_copy(update={"accepted": answers.get(d.id, d.accepted)}) for d in decisions]


def apply_decisions(resume: ParsedResume, decisions: list[TailoringDecision]) -> ParsedResume:
    """The original with the accepted decisions applied."""
    result = resume.model_copy(deep=True)
    for position, role in enumerate(result.experience):
        mine = [d for d in decisions if (d.section, d.position) == ("experience", position)]
        role.highlights = _apply_to_bullets(role.highlights, mine)
    for position, project in enumerate(result.projects):
        mine = [d for d in decisions if (d.section, d.position) == ("projects", position)]
        project.highlights = _apply_to_bullets(project.highlights, mine)
    order = _accepted_order(decisions, "projects")
    result.projects.sort(key=lambda p: _rank(p.name, order))

    skills = [d for d in decisions if d.section == "skills"]
    if skills:
        result.skill_groups = _apply_to_skills(listed_groups(resume), skills)
    return result


def _apply_to_bullets(bullets: list[str], mine: list[TailoringDecision]) -> list[str]:
    accepted = [d for d in mine if d.accepted]
    order = next((d.after for d in accepted if d.kind == "reorder"), [])
    out = sorted(bullets, key=lambda b: _rank(b, order))
    for decision in accepted:
        if decision.kind == "trim" and decision.before[0] in out:
            # The last one, as trimming works upwards from the end.
            del out[len(out) - 1 - out[::-1].index(decision.before[0])]
    wording = {d.before[0]: d.after[0] for d in accepted if d.kind == "reword"}
    return [wording.get(b, b) for b in out]


def _apply_to_skills(
    groups: list[SkillGroup], decisions: list[TailoringDecision]
) -> list[SkillGroup]:
    out = [g.model_copy(deep=True) for g in groups]
    for position, group in enumerate(out):
        mine = [d for d in decisions if d.position == position]
        accepted = [d for d in mine if d.accepted]
        order = next((d.after for d in accepted if d.kind == "reorder"), [])
        # ``order`` uses the posting's spellings, whether or not they were accepted.
        ranks = {i: _rank(i, order) for i in group.items}
        ranks |= {d.before[0]: _rank(d.after[0], order) for d in mine if d.kind == "respell"}
        group.items = sorted(group.items, key=ranks.__getitem__)
        wanted = {d.before[0]: d.after[0] for d in accepted if d.kind == "respell"}
        # New skills go in front, since the posting asks for them.
        added = [d.after[0] for d in accepted if d.kind == "add_skill"]
        group.items = added + [wanted.get(i, i) for i in group.items]
    for decision in decisions:
        if decision.kind == "add_skill" and decision.accepted and decision.position is None:
            new = next((g for g in out[len(groups) :] if g.category == decision.entry), None)
            if new is None:
                out.append(new := SkillGroup(category=decision.entry))
            new.items += decision.after
    ranked = _accepted_order(decisions, "skills")
    return sorted(out, key=lambda g: _rank(g.category, ranked))


def _accepted_order(decisions: list[TailoringDecision], section: str) -> list[str]:
    for d in decisions:
        if d.kind == "reorder" and d.section == section and d.position is None and d.accepted:
            return d.after
    return []


def _rank(name: str, order: list[str]) -> int:
    """Sorting is stable, so anything not ranked keeps its place at the end."""
    return order.index(name) if name in order else len(order)


def _find_bullet(resume: ParsedResume, text: str) -> tuple[Section, int, str]:
    for i, role in enumerate(resume.experience):
        if text in role.highlights:
            return "experience", i, " at ".join(p for p in (role.title, role.organization) if p)
    for i, project in enumerate(resume.projects):
        if text in project.highlights:
            return "projects", i, project.name
    raise NotFound("bullet", text)


def _original_positions(before: list[ProjectEntry], after: list[ProjectEntry]) -> list[int]:
    left = list(range(len(before)))
    out = []
    for project in after:
        match = next(
            i
            for i in left
            if before[i].name == project.name
            and sorted(before[i].highlights) == sorted(project.highlights)
        )
        left.remove(match)
        out.append(match)
    return out


def _decision(kind: str, section: str, *, id: str = "", **fields: Any) -> TailoringDecision:
    return TailoringDecision.model_validate(
        {"id": id, "kind": kind, "section": section, "accepted": True, **fields}
    )
