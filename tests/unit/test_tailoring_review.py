"""Decisions replay onto the original, and rejecting one restores it."""

from __future__ import annotations

from itertools import product

import pytest

from careercraft.core.tailoring import extract_key_terms
from careercraft.core.tailoring.review import (
    add_rewrites,
    apply_decisions,
    decide,
    propose_decisions,
)
from careercraft.errors import NotFound
from careercraft.models import (
    ExperienceEntry,
    ParsedResume,
    ProjectEntry,
    RewriteCheck,
    SkillGroup,
)

TERMS = extract_key_terms("Requirements\n- Postgres\n- Python\n- Docker\n- Terraform\n")


def resume() -> ParsedResume:
    return ParsedResume(
        experience=[
            ExperienceEntry(
                title="Dev",
                organization="Acme",
                highlights=["Answered the phone", "Built Python services", "Ran Docker hosts"],
            )
        ],
        projects=[
            ProjectEntry(name="Poster", highlights=["Drew a poster"]),
            ProjectEntry(name="Loader", highlights=["Loaded PostgreSQL with Python"]),
        ],
        skill_groups=[
            SkillGroup(category="Tools", items=["Excel", "Figma"]),
            SkillGroup(category="Languages", items=["Java", "Python", "PostgreSQL"]),
        ],
    )


def content(r: ParsedResume) -> tuple:
    return r.experience, r.projects, r.skill_groups


def by(decisions, kind, section=None):
    return [d for d in decisions if d.kind == kind and section in (None, d.section)]


def test_every_kind_of_change_is_a_decision():
    source = resume()
    found = propose_decisions(source, TERMS)
    assert {(d.kind, d.section, d.position) for d in found} >= {
        ("reorder", "experience", 0),
        ("reorder", "projects", None),
        ("reorder", "skills", None),
        ("reorder", "skills", 1),
        ("respell", "skills", 1),
        ("add_skill", "skills", 0),
    }
    assert len({d.id for d in found}) == len(found)


def test_new_claims_start_rejected():
    assert not any(d.accepted for d in by(propose_decisions(resume(), TERMS), "add_skill"))


def test_applying_the_defaults():
    source = resume()
    result = apply_decisions(source, propose_decisions(source, TERMS))
    assert result.experience[0].highlights[-1] == "Answered the phone"
    assert [p.name for p in result.projects] == ["Loader", "Poster"]
    assert [g.category for g in result.skill_groups] == ["Languages", "Tools"]
    assert set(result.skill_groups[0].items[:2]) == {"Postgres", "Python"}
    assert "Docker" not in result.skill_groups[1].items
    assert content(source) == content(resume()), "the original must not change"


def test_rejecting_everything_restores_the_original():
    source = resume()
    found = propose_decisions(source, TERMS)
    rejected = decide(found, accept=[], reject=[d.id for d in found])
    assert content(apply_decisions(source, rejected)) == content(source)


def test_no_combination_loses_or_invents_anything():
    source = resume()
    found = propose_decisions(source, TERMS)
    assert len(found) <= 10
    for answers in product([True, False], repeat=len(found)):
        chosen = [d.model_copy(update={"accepted": a}) for d, a in zip(found, answers, strict=True)]
        result = apply_decisions(source, chosen)
        assert sorted(result.experience[0].highlights) == sorted(source.experience[0].highlights)
        assert {p.name for p in result.projects} == {"Loader", "Poster"}
        items = {i for g in result.skill_groups for i in g.items}
        assert items - {"Docker", "Postgres"} <= {"Excel", "Figma", "Java", "Python", "PostgreSQL"}
        assert len(items & {"Postgres", "PostgreSQL"}) == 1
        assert ("Docker" in items) == any(d.accepted for d in by(chosen, "add_skill"))


def test_a_trimmed_bullet_can_be_kept():
    bullets = [
        f"Filed paper form number {'x' * 200} {c}" for c in "abcdefghijklmnopqrstuvwxyzABCDEFGH"
    ]
    source = ParsedResume(
        experience=[ExperienceEntry(title="Clerk", highlights=["Built Python services", *bullets])]
    )
    found = propose_decisions(source, TERMS)
    trims = by(found, "trim")
    assert trims
    kept = decide(found, accept=[], reject=[trims[0].id])
    assert trims[0].before[0] not in apply_decisions(source, found).experience[0].highlights
    assert trims[0].before[0] in apply_decisions(source, kept).experience[0].highlights


def test_a_rewrite_waits_for_the_user_and_replaces_an_older_one():
    source, original = resume(), "Built Python services"
    found = propose_decisions(source, TERMS)
    for text in ("Made Python services", "Wrote Python services"):
        check = RewriteCheck(original=original, proposed=text, usable=True)
        found = add_rewrites(source, found, [check])
    (reword,) = by(found, "reword")
    assert original in apply_decisions(source, found).experience[0].highlights
    accepted = decide(found, accept=[reword.id], reject=[])
    assert "Wrote Python services" in apply_decisions(source, accepted).experience[0].highlights


def test_an_unusable_rewrite_is_never_offered():
    bad = RewriteCheck(original="Built Python services", proposed="Led all", usable=False)
    assert add_rewrites(resume(), [], [bad]) == []


def test_an_unknown_decision_is_an_error():
    with pytest.raises(NotFound):
        decide([], accept=["c99"], reject=[])


def test_a_resume_without_a_skills_section_is_unchanged():
    source = ParsedResume(experience=[ExperienceEntry(title="Dev", highlights=["Ran Docker"])])
    result = apply_decisions(source, propose_decisions(source, TERMS))
    assert result.skill_groups == []
