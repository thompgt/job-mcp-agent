"""Domain models.

These are the tool return types, so their field names are part of the public
MCP contract: FastMCP derives each tool's ``outputSchema`` from them, and the
host model reads the field names as documentation. Prefer clarity over
brevity here.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Tone = Literal["professional", "enthusiastic", "concise", "academic"]
Length = Literal["short", "medium", "long"]
Strategy = Literal["auto", "embedding", "keyword"]
Requirement = Literal["required", "preferred", "mentioned"]
KeyTermKind = Literal["skill", "tool", "domain", "responsibility"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --------------------------------------------------------------------- jobs


class Job(Base):
    """A single job posting, normalised across sources."""

    id: str = Field(description="Stable content hash; the same posting always gets the same id.")
    title: str
    company: str = ""
    location: str = "Remote"
    description: str = ""
    url: str = ""
    source: str = ""
    level: str = ""
    job_type: str = ""
    salary: str = ""
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=_utcnow)

    @staticmethod
    def make_id(title: str, company: str, url: str) -> str:
        """Content-address a posting so refetching does not duplicate it.

        v1 hashed the entire raw payload, which meant an upstream tweak to any
        field — a view counter, a reformatted description — minted a new id and
        the same job reappeared. Hashing only the identity triple is stable.
        """
        raw = f"{title.strip().lower()}|{company.strip().lower()}|{url.strip().lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_search_text(self) -> str:
        """Flatten into the text used for matching."""
        fields = [
            ("Title", self.title),
            ("Company", self.company),
            ("Level", self.level),
            ("Type", self.job_type),
            ("Location", self.location),
            ("Description", self.description),
        ]
        return "\n".join(f"{k}: {v}" for k, v in fields if v)


class JobSearchResult(Base):
    jobs: list[Job]
    total: int
    query: str = ""
    location: str = ""
    from_cache: bool = False
    source: str = ""


# ------------------------------------------------------------------ resumes


class Contacts(Base):
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None
    github: str | None = None
    other: list[str] = Field(
        default_factory=list, description="Anything else in the header, such as a city or website."
    )


class EducationEntry(Base):
    text: str
    degree: str | None = None
    years: list[str] = Field(default_factory=list)
    details: list[str] = Field(
        default_factory=list,
        description="Other lines of this entry, such as the school or courses.",
    )


class ExperienceEntry(Base):
    organization: str = ""
    title: str = ""
    period: str | None = None
    highlights: list[str] = Field(default_factory=list)


class ProjectEntry(Base):
    name: str = ""
    role: str | None = None
    location: str | None = None
    period: str | None = None
    highlights: list[str] = Field(default_factory=list)


class SkillGroup(Base):
    """One line of a skills section, in the candidate's own words and order."""

    category: str = ""
    items: list[str] = Field(default_factory=list)


class ResumeSection(Base):
    """A section with no structure of its own, kept so that nothing is lost."""

    name: str
    lines: list[str] = Field(default_factory=list)


class ParsedResume(Base):
    """The output of resume parsing, and the input to matching."""

    id: str = ""
    name: str | None = None
    contacts: Contacts = Field(default_factory=Contacts)
    skills: list[str] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    summary: str | None = None
    skill_groups: list[SkillGroup] = Field(
        default_factory=list,
        description="The skills section as written. ``skills`` is the normalised list.",
    )
    certifications: list[str] = Field(default_factory=list)
    awards: list[str] = Field(default_factory=list)
    other_sections: list[ResumeSection] = Field(default_factory=list)

    raw_length: int = 0
    sections_detected: list[str] = Field(default_factory=list)
    section_order: list[str] = Field(
        default_factory=list, description="The same sections, in the order the resume has them."
    )
    parse_warnings: list[str] = Field(default_factory=list)
    backend: str = "regex"
    """Which parsing backend produced this: ``regex``, ``spacy``, or
    ``spacy+layout``. Useful when a result looks thin — a regex-only parse
    cannot find a name that is not on one of the first lines."""
    used_ocr: bool = False
    page_count: int | None = Field(default=None, description="Pages in the original PDF.")
    source_name: str | None = None
    parsed_at: datetime = Field(default_factory=_utcnow)

    def to_search_text(self) -> str:
        """Flatten into the text used for matching."""
        parts: list[str] = []
        if self.name:
            parts.append(f"Name: {self.name}")
        if self.skills:
            parts.append("Skills: " + ", ".join(sorted(self.skills)))

        snippets = []
        for role in self.experience:
            header_bits = [b for b in (role.title, role.organization) if b]
            header = " at ".join(header_bits)
            if role.period:
                header = f"{header} ({role.period})" if header else role.period
            body = " ".join(h.strip() for h in role.highlights[:2])
            snippet = ": ".join(s for s in (header, body) if s)
            if snippet:
                snippets.append(snippet)
        if snippets:
            parts.append("Experience: " + " | ".join(snippets))

        if self.education:
            parts.append("Education: " + " | ".join(e.text for e in self.education if e.text))

        proj = []
        for p in self.projects[:3]:
            if not p.name:
                continue
            proj.append(f"{p.name} - {p.highlights[0]}" if p.highlights else p.name)
        if proj:
            parts.append("Projects: " + " | ".join(proj))

        return "\n".join(parts)

    def to_full_text(self) -> str:
        """Everything the resume says, for checking what it supports."""
        parts = [self.summary or ""]
        for role in self.experience:
            parts += [role.title, role.organization, *role.highlights]
        for project in self.projects:
            parts += [project.name, *project.highlights]
        for entry in self.education:
            parts += [entry.text, *entry.details]
        if self.skill_groups:
            parts += [", ".join(group.items) for group in self.skill_groups]
        else:
            parts.append(", ".join(self.skills))
        parts += [*self.certifications, *self.awards]
        for section in self.other_sections:
            parts += section.lines
        return "\n".join(p for p in parts if p)


class ResumeSummary(Base):
    """A row in ``list_resumes`` — enough to pick one, not the whole document."""

    id: str
    name: str | None = None
    source_name: str | None = None
    skills_count: int = 0
    experience_count: int = 0
    parsed_at: datetime


# ----------------------------------------------------------------- matching


class JobMatch(Base):
    job: Job
    score: float = Field(ge=0.0, le=1.0, description="0-1; comparable only within one strategy.")
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(
        default_factory=list,
        description="Skills the posting emphasises that the resume does not mention.",
    )
    rationale: str = ""


class MatchResult(Base):
    matches: list[JobMatch]
    strategy_used: Literal["embedding", "keyword"]
    candidate_is_junior: bool = False
    jobs_considered: int = 0
    jobs_filtered_out: int = 0
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------- tailoring


class KeyTerm(Base):
    """Something a job description asks for."""

    term: str = Field(description="Normalised name, so 'k8s' and 'Kubernetes' are one term.")
    wording: str = Field(
        description="As the posting writes it. Can be narrower than ``term``: 'pytest' for "
        "'Testing'. So it is not always a safe replacement."
    )
    kind: KeyTermKind
    requirement: Requirement
    weight: float = Field(
        ge=0.0,
        le=1.0,
        description="Importance. Every required term outweighs every preferred one.",
    )
    count: int = 1
    source_quote: str = Field(default="", description="The line of the posting it came from.")


class JobKeyTerms(Base):
    job_id: str | None = None
    title: str = ""
    terms: list[KeyTerm] = Field(default_factory=list)


class TailoringChange(Base):
    """One difference between the original resume and the tailored one."""

    action: Literal["moved", "trimmed", "added", "respelled"]
    section: str
    entry: str = Field(default="", description="The role or project it belongs to.")
    text: str
    from_position: int | None = None
    to_position: int | None = None
    reason: str


class SkillProposal(Base):
    """A skill the resume shows but does not list. Added only if accepted."""

    skill: str
    category: str = ""
    requirement: Requirement
    evidence: str = Field(description="The line of the resume that shows it.")


class SkillsPlan(Base):
    listed: list[str] = Field(default_factory=list)
    proposals: list[SkillProposal] = Field(default_factory=list)
    gaps: list[str] = Field(
        default_factory=list,
        description="Asked for but not shown anywhere in the resume. Never added to it.",
    )


class RewriteTask(Base):
    entry: str = Field(description="The role or project the bullet belongs to.")
    original: str
    terms: list[str] = Field(
        description="Terms the bullet already shows, as the posting puts them."
    )


class RewriteBrief(Base):
    """Bullets to reword, for a calling model to write."""

    rules: list[str]
    tasks: list[RewriteTask]


class RewriteProposal(Base):
    original: str = Field(description="The bullet being replaced, copied exactly.")
    proposed: str


class RewriteCheck(Base):
    original: str
    proposed: str
    usable: bool = Field(description="False means keep the original.")
    problems: list[str] = Field(default_factory=list)
    new_words: list[str] = Field(
        default_factory=list,
        description="Words the original does not have. Show these to the user before applying.",
    )


class RewriteResult(Base):
    generated_by: Literal["ollama", "brief"]
    checks: list[RewriteCheck] = Field(default_factory=list)
    brief: RewriteBrief | None = None


class TailoredDraft(Base):
    """A resume fitted to one job. The stored original is never altered."""

    resume: ParsedResume
    changes: list[TailoringChange] = Field(default_factory=list)
    key_terms: list[KeyTerm] = Field(default_factory=list)
    skills: SkillsPlan = Field(default_factory=SkillsPlan)
    coverage_before: float = Field(
        default=0.0, description="Share of what the posting asks for, by weight, 0-1."
    )
    coverage_after: float = Field(
        default=0.0, description="Can only fall here, since trimming removes text."
    )
    estimated_pages: float = 0.0
    fits: bool = True


class TailoringDecision(Base):
    """One change the user can accept or reject. Rejecting restores the original."""

    id: str
    kind: Literal["reorder", "trim", "add_skill", "respell", "reword"]
    section: Literal["experience", "projects", "skills"]
    entry: str = Field(default="", description="The role, project or skill category.")
    position: int | None = Field(
        default=None,
        description="Which entry of the original section, from 0. Null for the section itself.",
    )
    before: list[str] = Field(default_factory=list)
    after: list[str] = Field(default_factory=list)
    reason: str
    accepted: bool = Field(
        description="Moves and trims start accepted. New wording and new skills start rejected."
    )


class TailoredResume(Base):
    """A saved version of a resume for one job. The original is never altered."""

    id: str
    resume_id: str
    job_id: str
    job_title: str = ""
    company: str = ""
    pages: int | None = 1
    resume: ParsedResume = Field(description="The original with the accepted decisions applied.")
    decisions: list[TailoringDecision] = Field(default_factory=list)
    key_terms: list[KeyTerm] = Field(default_factory=list)
    shown_terms: list[str] = Field(
        default_factory=list, description="The key terms this version shows."
    )
    gaps: list[str] = Field(
        default_factory=list, description="Skills asked for that the resume does not show."
    )
    coverage_before: float = 0.0
    coverage_after: float = 0.0
    estimated_pages: float = 0.0
    fits: bool = True
    created_at: datetime = Field(default_factory=_utcnow)


class TailoredSummary(Base):
    id: str
    resume_id: str
    job_id: str
    job_title: str = ""
    company: str = ""
    created_at: datetime


class TailoringUpdate(Base):
    tailored: TailoredResume
    rewrite_checks: list[RewriteCheck] = Field(
        default_factory=list,
        description="One per submitted rewrite. Usable ones are now decisions, not yet accepted.",
    )


class JobFit(Base):
    """How a resume compares with one posting, before anything is changed."""

    job_id: str
    title: str = ""
    company: str = ""
    coverage: float = Field(description="Share of what the posting asks for, by weight, 0-1.")
    key_terms: list[KeyTerm] = Field(default_factory=list)
    shown_terms: list[str] = Field(default_factory=list)
    skills: SkillsPlan
    rewrite_brief: RewriteBrief


class SkillDemand(Base):
    skill: str
    jobs: int = Field(default=0, description="How many of the jobs ask for it.")
    required: int = Field(default=0, description="How many of those require it.")
    evidence: str = Field(default="", description="The resume line that shows it, if any.")


class SkillsReport(Base):
    jobs: int
    unlisted: list[SkillDemand] = Field(
        default_factory=list, description="Shown by the resume, but not in its skills list."
    )
    gaps: list[SkillDemand] = Field(
        default_factory=list, description="Asked for, but not shown by the resume."
    )


ExportFormat = Literal["markdown", "html", "docx"]


class ExportedResume(Base):
    format: ExportFormat
    filename: str
    content: str | None = Field(default=None, description="The document, for text formats.")
    path: str | None = Field(default=None, description="Where a Word file was saved.")


# ------------------------------------------------------------ cover letters


class LetterBrief(Base):
    """What to say, when no language model is available to say it.

    Returned instead of prose when Ollama is unreachable. The MCP host's own
    model is generally *better* at writing the letter than a local 1B model —
    it just needs the grounded material, which is what this is.
    """

    company: str
    role: str
    opening_hook: str
    themes: list[str]
    evidence: list[str]
    company_hooks: list[str]
    closing: str
    paragraph_plan: list[str]


class CoverLetter(Base):
    job_id: str
    resume_id: str | None = None
    tone: Tone = "professional"
    length: Length = "medium"
    text: str | None = None
    brief: LetterBrief | None = None
    generated_by: Literal["ollama", "template", "brief"] = "template"
    model: str | None = None
    word_count: int = 0
    created_at: datetime = Field(default_factory=_utcnow)


# ------------------------------------------------------------- capabilities


class Capability(Base):
    name: str
    available: bool
    detail: str = ""
    enable_with: str | None = None


class Capabilities(Base):
    """What this particular install can actually do.

    Exposed as the ``careercraft://capabilities`` resource so a host model can
    read it once and stop offering features that would only fail.
    """

    version: str
    python: str
    transport: str
    capabilities: list[Capability]
    default_match_strategy: Literal["embedding", "keyword"]

    def as_dict(self) -> dict[str, Any]:
        return {c.name: c.available for c in self.capabilities}
