"""Key terms, checked against postings labelled by hand."""

from __future__ import annotations

import time

import pytest

from careercraft.core.tailoring import extract_key_terms

ANALYST = """About Acme
Acme Corp is based in New York and serves Fortune 500 clients. We run on Kafka.

What you'll do
- Own our data pipelines and reporting
- Reconcile vendor invoices across regions

Requirements
- 3+ years of experience with Salesforce CRM and HubSpot
- Strong SQL and Python; AWS experience a plus
- Experience with demand forecasting and inventory planning
- Python or Go
- Bachelor's degree in Finance or related field

Nice to have
- k8s, Looker
- SOC 2 audits

Benefits
- Health insurance, Snowflake-shaped cookies
"""

NURSE = (
    "Riverside Clinic is hiring. Must have BLS certification, ACLS; pediatric experience "
    "preferred. Knowledge of electronic medical records (Epic) is essential. "
    "Tableau, Excel required."
)


def levels(description: str, **kwargs) -> dict[str, str]:
    return {t.term: t.requirement for t in extract_key_terms(description, **kwargs)}


def test_a_structured_posting():
    found = levels(ANALYST, title="Data Analyst", company="Acme Corp")
    by_level = {
        level: {t for t, v in found.items() if v == level}
        for level in ("required", "preferred", "mentioned")
    }
    assert by_level["required"] == {
        "Salesforce CRM",
        "HubSpot",
        "SQL",
        "Python",
        "Go",
        "demand forecasting",
        "inventory planning",
        "Finance",
    }
    assert by_level["preferred"] == {"AWS", "Kubernetes", "Looker", "SOC 2"}
    assert by_level["mentioned"] == {
        "Kafka",
        "ETL",
        "Own data pipelines",
        "Reconcile vendor invoices",
    }


def test_a_prose_posting_outside_software():
    found = levels(NURSE, title="Registered Nurse", company="Riverside Clinic")
    assert {t for t, v in found.items() if v == "required"} == {
        "BLS",
        "ACLS",
        "Epic",
        "electronic medical records",
        "Tableau",
        "Excel",
    }
    assert found["pediatric"] == "preferred"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Must have Python, SQL; Docker nice to have.", ("required", "required", "preferred")),
        ("Python, SQL and Docker required.", ("required", "required", "required")),
        ("Python, SQL, Docker preferred.", ("preferred", "preferred", "preferred")),
        ("Bonus points for Python, SQL, Docker.", ("preferred", "preferred", "preferred")),
        ("Python and SQL required, Docker a plus.", ("required", "required", "preferred")),
        ("Python not required but helpful. SQL. Docker.", ("preferred", "mentioned", "mentioned")),
        ("No Python experience required. SQL. Docker.", ("mentioned", "mentioned", "mentioned")),
    ],
)
def test_wording_sets_the_requirement(text, expected):
    found = levels(text)
    assert (found["Python"], found["SQL"], found["Docker"]) == expected


def test_a_plus_only_covers_the_last_item():
    found = levels("Requirements\n- Strong SQL, Python, AWS a plus")
    assert found == {"SQL": "required", "Python": "required", "AWS": "preferred"}


def test_the_strongest_requirement_wins_and_is_quoted():
    text = "We use Terraform.\nRequirements\n- Terraform in production"
    (term,) = [t for t in extract_key_terms(text) if t.term == "Terraform"]
    assert (term.requirement, term.count) == ("required", 2)
    assert term.source_quote == "Terraform in production"


def test_requirement_level_always_outranks_repetition():
    text = "Requirements\n- Rust\nNice to have\n" + "- Docker\n" * 20
    ranked = {t.term: t.weight for t in extract_key_terms(text)}
    assert ranked["Rust"] > ranked["Docker"]


def test_a_skill_in_the_title_is_required():
    assert levels("Join us.", title="Python Developer") == {"Python": "required"}


def test_aliases_merge_and_keep_the_wording():
    terms = extract_key_terms("Requirements\n- Postgres\n- PostgreSQL tuning\n- ML models, ML")
    by_name = {t.term: t for t in terms}
    assert by_name["PostgreSQL"].count == 2
    assert by_name["PostgreSQL"].wording == "Postgres"
    assert "Machine Learning" in by_name and "ML" not in by_name


def test_custom_vocabulary_is_used():
    assert "zig" not in levels("we write zig here")
    assert levels("we write zig here", extra_terms=("zig",)) == {"zig": "mentioned"}


def test_quotes_are_exact_excerpts():
    for term in extract_key_terms(ANALYST):
        assert term.source_quote in ANALYST


def test_a_name_on_its_own_line_is_found():
    assert levels("Requirements\n- Epic\n- Cerner and Meditech\n") == {
        "Epic": "required",
        "Cerner": "required",
        "Meditech": "required",
    }


def test_nothing_to_find():
    assert extract_key_terms("") == []


@pytest.mark.parametrize(
    "unit", ["no ", "experience with a ", "Aa ", "(", "a, ", "x" * 50], ids=str.strip
)
def test_hostile_input_is_not_slow(unit):
    text = (unit * 50_000)[:50_000]
    start = time.perf_counter()
    extract_key_terms(text)
    assert time.perf_counter() - start < 10


def test_everyday_words_are_key_terms_only_when_they_name_a_skill():
    def names(text: str) -> set[str]:
        return {t.term for t in extract_key_terms(text)}

    everyday = {"Excel", "React", "Security"}
    assert not everyday & names("You will excel here and react quickly. We offer job security.")
    assert {"Python", "React", "Excel"} <= names("Python, react and excel required.")
