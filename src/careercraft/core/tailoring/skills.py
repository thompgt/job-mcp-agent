"""Fit the skills section to a posting without claiming anything new.

Each skill the posting asks for lands in one of three groups: already listed,
shown by the resume but not listed, or not shown at all. The last is reported
as a gap and there is no way to add it from here.
"""

from __future__ import annotations

import re

from careercraft.core.resume.skills import find_skills
from careercraft.core.tailoring.evidence import supports
from careercraft.errors import ValidationFailed
from careercraft.models import (
    KeyTerm,
    ParsedResume,
    SkillGroup,
    SkillProposal,
    SkillsPlan,
    TailoringChange,
)

#: Spellings of exactly the same thing. The matching vocabulary is wider: it
#: files S3 under AWS and pytest under Testing, which must never be swapped.
_SAME_THING: tuple[tuple[str, ...], ...] = (
    ("Kubernetes", "k8s"),
    ("PostgreSQL", "Postgres"),
    ("JavaScript", "JS"),
    ("TypeScript", "TS"),
    ("Go", "Golang"),
    ("scikit-learn", "sklearn", "scikit learn"),
    ("AWS", "Amazon Web Services"),
    ("GCP", "Google Cloud", "Google Cloud Platform"),
    ("Azure", "Microsoft Azure"),
    ("Node.js", "NodeJS"),
    ("React", "React.js", "ReactJS"),
    ("Next.js", "NextJS"),
    ("Vue", "Vue.js", "VueJS"),
    ("Power BI", "PowerBI"),
    ("Hugging Face", "HuggingFace"),
    ("NLP", "Natural Language Processing"),
    ("LLMs", "LLM", "Large Language Models"),
    ("Machine Learning", "ML"),
    ("CI/CD", "CICD"),
    ("Spark", "Apache Spark"),
    ("Kafka", "Apache Kafka"),
    ("Airflow", "Apache Airflow"),
    ("MongoDB", "Mongo"),
    ("C++", "CPP"),
    ("C#", "CSharp"),
)
_SPELLINGS = {name.lower(): group for group in _SAME_THING for name in group}

#: Longest first, so "Google Cloud Platform" is not read as "Google Cloud". Short
#: names count only as written: "go" and "ts" are also ordinary text.
_ONE_SPELLING = [
    (
        re.compile(rf"(?<![\w+#.]){re.escape(name)}(?![\w+#]|\.\w)", re.I if len(name) > 2 else 0),
        group[0],
    )
    for group in _SAME_THING
    for name in sorted(group, key=len, reverse=True)
]

#: Where a newly listed skill goes, by words in the user's own category names.
_LANGUAGES = frozenset(
    [
        "python",
        "java",
        "javascript",
        "typescript",
        "c++",
        "c",
        "c#",
        "go",
        "rust",
        "ruby",
        "php",
        "swift",
        "kotlin",
        "scala",
        "r",
        "matlab",
        "sql",
        "bash",
        "html",
        "css",
    ]
)
_PLATFORMS = frozenset(
    "aws gcp azure docker kubernetes terraform linux ci/cd git ansible nginx".split()  # noqa: SIM905
)
_DATABASES = frozenset(
    "postgresql mysql sqlite mongodb redis elasticsearch dynamodb snowflake bigquery redshift "  # noqa: SIM905
    "databricks dbt kafka airflow spark hadoop etl".split()
)
_CATEGORY_HINTS = (
    (_LANGUAGES, ("language", "programming")),
    (_PLATFORMS, ("devops", "cloud", "infra", "platform", "tool")),
    (_DATABASES, ("data",)),
)
NEW_CATEGORY = "Additional"


def plan_skills(
    resume: ParsedResume, terms: list[KeyTerm], *, extra_terms: tuple[str, ...] = ()
) -> SkillsPlan:
    """Sort what the posting asks for into listed, shown and missing."""
    items = [item for group in listed_groups(resume) for item in group.items]
    listed: list[str] = []
    proposals: list[SkillProposal] = []
    gaps: list[str] = []

    for term in terms:
        if term.kind not in ("skill", "tool"):
            continue
        if any(supports(item, term, extra_terms=extra_terms) for item in items):
            listed.append(term.term)
        elif evidence := _evidence(resume, term, extra_terms):
            proposals.append(
                SkillProposal(
                    skill=_shown_name(term, evidence, extra_terms),
                    category=_category(resume, term),
                    requirement=term.requirement,
                    evidence=evidence,
                )
            )
        else:
            gaps.append(term.term)
    return SkillsPlan(listed=listed, proposals=proposals, gaps=gaps)


def tailor_skills(
    resume: ParsedResume,
    terms: list[KeyTerm],
    *,
    accept: tuple[str, ...] = (),
    extra_terms: tuple[str, ...] = (),
) -> tuple[ParsedResume, SkillsPlan, list[TailoringChange]]:
    """Reorder and respell the skills section, adding only accepted proposals.

    ``accept`` names proposals the user agreed to. Anything else is refused,
    which is what keeps a gap from ever reaching the resume.
    """
    plan = plan_skills(resume, terms, extra_terms=extra_terms)
    offered = {p.skill.lower(): p for p in plan.proposals}
    if unknown := [s for s in accept if s.lower() not in offered]:
        raise ValidationFailed(
            f"Not shown by this resume, so not added: {', '.join(unknown)}.",
            remedy="Only skills listed in proposals can be added. If you have this one, add it to "
            "your resume and parse it again.",
        )

    changes: list[TailoringChange] = []
    groups = [group.model_copy(deep=True) for group in listed_groups(resume)]

    for name in dict.fromkeys(s.lower() for s in accept):
        proposal = offered[name]
        group = next((g for g in groups if g.category == proposal.category), None)
        if group is None:
            group = SkillGroup(category=proposal.category)
            groups.append(group)
        group.items.append(proposal.skill)
        changes.append(
            TailoringChange(
                action="added",
                section="skills",
                entry=proposal.category,
                text=proposal.skill,
                reason=f"{proposal.requirement} by the posting; shown by: {proposal.evidence}",
            )
        )

    def weight(item: str) -> float:
        return max(
            (t.weight for t in terms if supports(item, t, extra_terms=extra_terms)), default=0
        )

    for group in groups:
        for index, item in enumerate(group.items):
            spelling = posting_spelling(item, terms)
            if spelling != item:
                group.items[index] = spelling
                changes.append(
                    TailoringChange(
                        action="respelled",
                        section="skills",
                        entry=group.category,
                        text=spelling,
                        reason=f"the posting's spelling of {item}",
                    )
                )
        ranked = sorted(group.items, key=weight, reverse=True)
        changes += _moves(group.items, ranked, group.category)
        group.items = ranked

    ordered = sorted(groups, key=lambda g: max(map(weight, g.items), default=0), reverse=True)
    if len(groups) > 1:
        changes += _moves([g.category for g in groups], [g.category for g in ordered], "")

    tailored = resume.model_copy(deep=True, update={"skill_groups": ordered})
    return tailored, plan, changes


def same_thing(name: str) -> tuple[str, ...]:
    """Other spellings of exactly ``name``."""
    return _SPELLINGS.get(name.lower(), ())


def one_spelling(text: str) -> str:
    """Write every skill that has several names with its first one."""
    for pattern, name in _ONE_SPELLING:
        text = pattern.sub(name, text)
    return text


def preferred_spelling(item: str, term: KeyTerm) -> str:
    """The posting's wording, but only when it is another name for ``item``."""
    names = _SPELLINGS.get(item.lower(), ())
    return next((n for n in names if n.lower() == term.wording.lower()), item)


def _shown_name(term: KeyTerm, evidence: str, extra_terms: tuple[str, ...]) -> str:
    """What to call the skill, given the line that shows it.

    The vocabulary files MariaDB under MySQL. That is close enough to match on,
    but listing MySQL would be a new claim, so the resume's own word is used.
    """
    for name in (term.term, *_SPELLINGS.get(term.term.lower(), ())):
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", evidence, re.I):
            return preferred_spelling(term.term, term)
    for name, start, end in find_skills(evidence, extra_terms=extra_terms):
        if name.lower() == term.term.lower():
            return evidence[start:end]
    return term.term


def posting_spelling(item: str, terms: list[KeyTerm]) -> str:
    names = {n.lower() for n in _SPELLINGS.get(item.lower(), ())}
    for term in terms:
        if term.term.lower() in names and term.wording.lower() != item.lower():
            return preferred_spelling(item, term)
    return item


def listed_groups(resume: ParsedResume) -> list[SkillGroup]:
    if resume.skill_groups:
        return resume.skill_groups
    # No skills section to preserve. ``skills`` was read from the whole resume,
    # so everything in it is already shown.
    return [SkillGroup(items=list(resume.skills))] if resume.skills else []


def _evidence(resume: ParsedResume, term: KeyTerm, extra_terms: tuple[str, ...]) -> str | None:
    """The line that shows ``term``, preferring work over credentials."""
    lines = [
        *(h for role in resume.experience for h in role.highlights),
        *(h for project in resume.projects for h in project.highlights),
        *resume.certifications,
        *(line for entry in resume.education for line in (entry.text, *entry.details)),
        resume.summary or "",
    ]
    return next((ln for ln in lines if ln and supports(ln, term, extra_terms=extra_terms)), None)


def _category(resume: ParsedResume, term: KeyTerm) -> str:
    categories = [g.category for g in listed_groups(resume)]
    if len(categories) == 1:
        return categories[0]
    for names, hints in _CATEGORY_HINTS:
        if term.term.lower() in names:
            for hint in hints:
                for category in categories:
                    if hint in category.lower():
                        return category
    return NEW_CATEGORY


def _moves(before: list[str], after: list[str], entry: str) -> list[TailoringChange]:
    return [
        TailoringChange(
            action="moved",
            section="skills",
            entry=entry,
            text=item,
            from_position=before.index(item) + 1,
            to_position=new + 1,
            reason="asked for by the posting",
        )
        for new, item in enumerate(after)
        if new < before.index(item)
    ]
