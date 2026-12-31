"""Read a resume kept as JSON, such as the data file behind a portfolio site.

It already has separate bullets and grouped skills, so none of the guesswork of
reading a PDF applies.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, ValidationError

from careercraft.core.resume.skills import extract_skills
from careercraft.errors import ValidationFailed
from careercraft.models import (
    EducationEntry,
    ExperienceEntry,
    ParsedResume,
    ProjectEntry,
    ResumeSection,
    SkillGroup,
)

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


class _Role(BaseModel):
    company: str
    title: str = ""
    dates: str = ""
    summary: str = ""
    points: list[str] = Field(default_factory=list)


class _Education(BaseModel):
    school: str
    degree: str = ""
    minor: str = ""
    graduation: str = ""


class _Interest(BaseModel):
    label: str


class _Profile(BaseModel):
    """The site's file. Fields it has only for display are ignored."""

    education: _Education | None = None
    experience: list[_Role]
    resumeProjects: list[_Role] = Field(default_factory=list)
    skills: list[SkillGroup]
    coursework: list[str] = Field(default_factory=list)
    interests: list[_Interest] = Field(default_factory=list)


def parse_profile(
    content: str, *, source_name: str | None = None, extra_skill_terms: tuple[str, ...] = ()
) -> ParsedResume:
    """Turn the JSON into a resume. It has no name or contact details."""
    try:
        profile = _Profile.model_validate_json(content)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "the file"
        raise ValidationFailed(
            f"This is not a usable profile: {where}: {first['msg']}.",
            remedy="It needs experience and skills lists, as in the portfolio's resume.json.",
        ) from exc

    resume = ParsedResume(
        experience=[
            ExperienceEntry(
                organization=role.company,
                title=role.title,
                period=role.dates or None,
                highlights=_points(role),
            )
            for role in profile.experience
        ],
        projects=[
            ProjectEntry(
                name=role.company,
                role=role.title or None,
                period=role.dates or None,
                highlights=_points(role),
            )
            for role in profile.resumeProjects
        ],
        education=_education(profile),
        skill_groups=profile.skills,
        section_order=["education", "experience", "projects", "skills"],
        backend="profile",
        source_name=source_name,
    )
    if profile.interests:
        resume.other_sections = [
            ResumeSection(name="interests", lines=[", ".join(i.label for i in profile.interests)])
        ]
    text = resume.to_full_text()
    resume.skills = extract_skills(text, extra_terms=extra_skill_terms)
    resume.raw_length = len(text)
    return resume


def _points(role: _Role) -> list[str]:
    # A role too new to have bullets still has its one-line summary.
    points = role.points or ([role.summary] if role.summary else [])
    return [_BOLD_RE.sub(r"\1", p) for p in points]


def _education(profile: _Profile) -> list[EducationEntry]:
    entry = profile.education
    if entry is None:
        return []
    details = [entry.degree]
    if entry.minor:
        details.append(f"Minor: {entry.minor}")
    if profile.coursework:
        details.append(f"Relevant coursework: {', '.join(profile.coursework)}")
    return [
        EducationEntry(
            text=", ".join(p for p in (entry.school, entry.graduation) if p),
            degree=entry.degree or None,
            years=re.findall(r"\b(?:19|20)\d{2}\b", entry.graduation),
            details=[d for d in details if d],
        )
    ]
