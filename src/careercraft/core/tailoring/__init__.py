"""Fitting a resume to one job description."""

from careercraft.core.tailoring.keywords import extract_key_terms
from careercraft.core.tailoring.rank import prioritise
from careercraft.core.tailoring.rewrite import apply_rewrites, check_rewrites, rewrite_bullets
from careercraft.core.tailoring.skills import plan_skills, tailor_skills

__all__ = [
    "apply_rewrites",
    "check_rewrites",
    "extract_key_terms",
    "plan_skills",
    "prioritise",
    "rewrite_bullets",
    "tailor_skills",
]
