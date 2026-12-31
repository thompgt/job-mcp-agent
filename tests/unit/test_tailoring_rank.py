"""Prioritising must be explainable, repeatable, and never silently drop text."""

from __future__ import annotations

import pytest

from careercraft.core.tailoring import extract_key_terms, prioritise
from careercraft.core.tailoring.evidence import supports
from careercraft.models import ExperienceEntry, KeyTerm, ParsedResume, ProjectEntry

POSTING = """Requirements
- Kubernetes and SQL
- Experience with demand forecasting
Nice to have
- Terraform
"""


def resume(extra: int = 0) -> ParsedResume:
    return ParsedResume(
        experience=[
            ExperienceEntry(
                title="Analyst",
                organization="Acme",
                period="2023 - Present",
                highlights=[
                    "Organised the summer party",
                    "Maintained Terraform modules",
                    "Ran k8s clusters and SQL reports",
                    *[f"Filed paperwork batch {i} for the archive" for i in range(extra)],
                ],
            ),
            ExperienceEntry(
                title="Clerk", organization="Beta", period="2020 - 2022", highlights=["Filed"]
            ),
        ],
        projects=[
            ProjectEntry(name="Garden", highlights=["Grew tomatoes"]),
            ProjectEntry(name="Sales", highlights=["Built demand forecasts"]),
        ],
    )


def tailor(source: ParsedResume, pages: int | None = None):
    return prioritise(source, extract_key_terms(POSTING), description=POSTING, pages=pages)


def test_bullets_are_ordered_by_relevance_within_their_role():
    draft = tailor(resume())
    assert draft.resume.experience[0].highlights == [
        "Ran k8s clusters and SQL reports",
        "Maintained Terraform modules",
        "Organised the summer party",
    ]


def test_roles_keep_their_order_and_projects_do_not():
    draft = tailor(resume())
    assert [e.organization for e in draft.resume.experience] == ["Acme", "Beta"]
    assert [p.name for p in draft.resume.projects] == ["Sales", "Garden"]


def test_every_move_says_why():
    moved = {c.text: c for c in tailor(resume()).changes}
    change = moved["Ran k8s clusters and SQL reports"]
    assert (change.from_position, change.to_position) == (3, 1)
    assert change.reason == "matches required: Kubernetes, SQL"
    assert moved["Sales"].reason == "matches required: demand forecasting"


def test_trimming_cuts_the_weakest_and_reports_it():
    source = resume(extra=60)
    draft = tailor(source, pages=1)
    assert draft.fits and draft.estimated_pages <= 1
    kept = draft.resume.experience[0].highlights
    trimmed = [c.text for c in draft.changes if c.action == "trimmed"]
    assert trimmed
    assert sorted(kept + trimmed) == sorted(source.experience[0].highlights)
    assert "Ran k8s clusters and SQL reports" in kept
    assert draft.resume.experience[1].highlights == ["Filed"]


def test_one_bullet_survives_even_when_it_cannot_fit():
    source = ParsedResume(
        experience=[
            ExperienceEntry(title=f"T{i}", highlights=["Did a thing", "Did another"])
            for i in range(40)
        ]
    )
    draft = tailor(source, pages=1)
    assert not draft.fits
    assert all(len(e.highlights) == 1 for e in draft.resume.experience)


def test_the_original_is_untouched_and_the_result_repeats():
    source = resume(extra=60)
    before = source.model_dump()
    assert tailor(source, pages=1) == tailor(source, pages=1)
    assert source.model_dump() == before


def test_reordering_alone_does_not_change_coverage():
    draft = tailor(resume())
    assert draft.coverage_before == draft.coverage_after == 1.0


def test_no_key_terms_changes_nothing():
    source = resume()
    draft = prioritise(source, [], pages=None)
    assert draft.resume == source
    assert draft.changes == []


def term(name: str, kind: str = "tool") -> KeyTerm:
    return KeyTerm(term=name, wording=name, kind=kind, requirement="required", weight=0.9)


@pytest.mark.parametrize(
    ("text", "wanted", "expected"),
    [
        ("Deployed to k8s", term("Kubernetes"), True),
        ("Services in Python and Go", term("Go"), True),
        ("Had to go home", term("Go"), False),
        ("Built demand forecasts", term("demand forecasting", "skill"), True),
        ("Demand was high; forecasting too", term("demand forecasting", "skill"), False),
        ("An epic migration", term("Epic"), False),
        ("Trained staff on Epic", term("Epic"), True),
        ("Wrote JavaScript", term("Java"), False),
        (
            "Checked invoices for each vendor",
            term("Reconcile vendor invoices", "responsibility"),
            True,
        ),
    ],
)
def test_supports(text, wanted, expected):
    assert supports(text, wanted) is expected


def test_a_resume_that_already_fits_its_page_is_not_trimmed():
    source = resume(extra=60)
    source.page_count = 1
    draft = tailor(source, pages=1)
    assert draft.estimated_pages == 1.0
    assert not [c for c in draft.changes if c.action == "trimmed"]


def test_a_two_page_resume_is_trimmed_to_one():
    source = resume(extra=120)
    source.page_count = 2
    draft = tailor(source, pages=1)
    assert draft.fits
    assert [c for c in draft.changes if c.action == "trimmed"]


def test_a_digit_inside_a_name_is_not_a_result():
    source = ParsedResume(
        experience=[ExperienceEntry(title="T", highlights=["Did chores", "Ran k8s", "Saved 40%"])]
    )
    draft = prioritise(source, [], pages=None)
    assert draft.resume.experience[0].highlights == ["Saved 40%", "Did chores", "Ran k8s"]
