"""The skills section may be reordered, but must never claim something new."""

from __future__ import annotations

import pytest

from careercraft.core.tailoring import extract_key_terms, tailor_skills
from careercraft.errors import ValidationFailed
from careercraft.models import ExperienceEntry, ParsedResume, SkillGroup

POSTING = """Requirements
- Postgres and SQL
- Docker
- Terraform
- Epic
Nice to have
- pytest
"""
TERMS = extract_key_terms(POSTING)


def resume(**kwargs) -> ParsedResume:
    return ParsedResume(
        **{
            "skill_groups": [
                SkillGroup(category="Hobby tools", items=["Blender"]),
                SkillGroup(category="Languages", items=["Java", "SQL"]),
                SkillGroup(category="Data", items=["DuckDB", "PostgreSQL"]),
                SkillGroup(category="DevOps", items=["Git"]),
            ],
            "experience": [
                ExperienceEntry(title="Dev", highlights=["Shipped Docker images", "Filed forms"])
            ],
            **kwargs,
        }
    )


def groups(r: ParsedResume) -> list[tuple[str, list[str]]]:
    return [(g.category, g.items) for g in r.skill_groups]


def test_the_three_groups():
    _, plan, _ = tailor_skills(resume(), TERMS)
    assert set(plan.listed) == {"PostgreSQL", "SQL"}
    assert [(p.skill, p.category, p.evidence) for p in plan.proposals] == [
        ("Docker", "DevOps", "Shipped Docker images")
    ]
    assert set(plan.gaps) == {"Terraform", "Epic", "Testing"}


def test_relevant_skills_and_categories_move_forward():
    tailored, _, _ = tailor_skills(resume(), TERMS)
    assert groups(tailored) == [
        ("Data", ["Postgres", "DuckDB"]),
        ("Languages", ["SQL", "Java"]),
        ("Hobby tools", ["Blender"]),
        ("DevOps", ["Git"]),
    ]


def test_a_proposal_is_added_only_when_accepted():
    without, _, _ = tailor_skills(resume(), TERMS)
    assert "Docker" not in without.to_full_text().split("Shipped Docker images")[1]
    tailored, _, changes = tailor_skills(resume(), TERMS, accept=("docker",))
    assert ("DevOps", ["Docker", "Git"]) in groups(tailored)
    (added,) = [c for c in changes if c.action == "added"]
    assert "Shipped Docker images" in added.reason


@pytest.mark.parametrize("skill", ["Terraform", "Epic", "Testing", "pytest", "Fortran"])
def test_a_gap_can_never_be_added(skill):
    with pytest.raises(ValidationFailed, match=skill):
        tailor_skills(resume(), TERMS, accept=(skill,))


def test_nothing_unsupported_reaches_the_output():
    source = resume()
    tailored, plan, _ = tailor_skills(source, TERMS, accept=("Docker",))
    before = {i.lower() for g in source.skill_groups for i in g.items}
    after = {i.lower() for g in tailored.skill_groups for i in g.items}
    assert after - before == {"docker", "postgres"}  # one accepted, one respelled
    assert not {g.lower() for g in plan.gaps} & after


@pytest.mark.parametrize(
    ("listed", "posting", "expected"),
    [
        ("Kubernetes", "k8s", "k8s"),
        ("Postgres", "PostgreSQL", "PostgreSQL"),
        ("AWS", "S3", "AWS"),
        ("Git", "GitHub", "Git"),
        ("MySQL", "MariaDB", "MySQL"),
        ("TensorFlow", "Keras", "TensorFlow"),
    ],
)
def test_only_true_aliases_are_respelled(listed, posting, expected):
    source = resume(skill_groups=[SkillGroup(items=[listed])])
    tailored, _, _ = tailor_skills(source, extract_key_terms(f"Requirements\n- {posting}"))
    assert tailored.skill_groups[0].items == [expected]


@pytest.mark.parametrize(
    ("bullet", "posting", "proposed"),
    [
        ("Ran MariaDB in production", "MySQL", "MariaDB"),
        ("Trained Keras models", "TensorFlow", "Keras"),
        ("Moved Postgres to new hosts", "PostgreSQL", "PostgreSQL"),
        ("Ran Kubernetes", "k8s", "k8s"),
    ],
)
def test_a_proposal_uses_what_the_resume_says(bullet, posting, proposed):
    source = resume(
        skill_groups=[SkillGroup(items=["Excel"])],
        experience=[ExperienceEntry(title="Dev", highlights=[bullet])],
    )
    _, plan, _ = tailor_skills(source, extract_key_terms(f"Requirements\n- {posting}"))
    assert [p.skill for p in plan.proposals] == [proposed]


def test_a_resume_without_a_skills_section():
    source = resume(skill_groups=[], skills=["Docker", "SQL"])
    tailored, plan, _ = tailor_skills(source, TERMS)
    assert groups(tailored) == [("", ["SQL", "Docker"])]
    assert plan.proposals == []


def test_the_original_is_untouched():
    source = resume()
    before = source.model_dump()
    tailor_skills(source, TERMS, accept=("Docker",))
    assert source.model_dump() == before
