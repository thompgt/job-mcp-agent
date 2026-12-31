"""Fit a resume to one job description."""

from careercraft.core.tailoring.keywords import extract_key_terms
from careercraft.core.tailoring.rank import prioritise
from careercraft.core.tailoring.report import skills_report
from careercraft.core.tailoring.review import (
    add_rewrites,
    apply_decisions,
    decide,
    propose_decisions,
)
from careercraft.core.tailoring.rewrite import check_rewrites, rewrite_bullets
from careercraft.core.tailoring.skills import plan_skills, tailor_skills

__all__ = [
    "add_rewrites",
    "apply_decisions",
    "check_rewrites",
    "decide",
    "extract_key_terms",
    "plan_skills",
    "prioritise",
    "propose_decisions",
    "rewrite_bullets",
    "skills_report",
    "tailor_skills",
]
