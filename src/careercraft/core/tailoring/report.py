"""Compare a skills list with what a set of jobs asks for."""

from __future__ import annotations

from careercraft.core.tailoring.skills import plan_skills
from careercraft.models import KeyTerm, ParsedResume, SkillDemand, SkillsReport


def skills_report(
    resume: ParsedResume,
    jobs: list[list[KeyTerm]],
    *,
    extra_terms: tuple[str, ...] = (),
) -> SkillsReport:
    """Count, over ``jobs``, the skills the resume does not list."""
    unlisted: dict[str, SkillDemand] = {}
    gaps: dict[str, SkillDemand] = {}
    for terms in jobs:
        plan = plan_skills(resume, terms, extra_terms=extra_terms)
        required = {t.term for t in terms if t.requirement == "required"}
        for proposal in plan.proposals:
            _count(unlisted, proposal.skill, proposal.requirement == "required", proposal.evidence)
        for gap in plan.gaps:
            _count(gaps, gap, gap in required)
    return SkillsReport(jobs=len(jobs), unlisted=_ranked(unlisted), gaps=_ranked(gaps))


def _count(found: dict[str, SkillDemand], skill: str, required: bool, evidence: str = "") -> None:
    entry = found.setdefault(skill.lower(), SkillDemand(skill=skill, evidence=evidence))
    entry.jobs += 1
    entry.required += required


def _ranked(found: dict[str, SkillDemand]) -> list[SkillDemand]:
    return sorted(found.values(), key=lambda s: (-s.jobs, -s.required, s.skill.lower()))
