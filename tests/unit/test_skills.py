"""Skill extraction.

The interesting cases are all about *not* matching: the vocabulary contains
one- and two-letter entries ("c", "r", "go", "ml") that appear inside ordinary
English constantly, so most of this file is false-positive regression tests.
"""

from __future__ import annotations

import pytest

from careercraft.core.resume.skills import extract_skills, skill_overlap


def test_finds_canonical_skills():
    found = extract_skills("Experienced with Python, PostgreSQL and Docker.")
    assert {"Python", "PostgreSQL", "Docker"} <= set(found)


def test_aliases_map_to_one_canonical_name():
    found = extract_skills("Worked in JS and TypeScript, deploying to k8s.")
    assert "JavaScript" in found
    assert "TypeScript" in found
    assert "Kubernetes" in found


def test_results_are_deduplicated():
    found = extract_skills("python Python PYTHON py3 Python3")
    assert found.count("Python") == 1


def test_ambiguous_single_letters_need_delimiters():
    """'c' and 'r' must not fire on ordinary prose."""
    prose = "I can go there and see the results of our research."
    found = extract_skills(prose)
    assert "C" not in found
    assert "R" not in found
    assert "Go" not in found


def test_ambiguous_terms_do_fire_in_a_skills_list():
    found = extract_skills("Languages: C, R, Go, Python")
    assert {"C", "R", "Go", "Python"} <= set(found)


@pytest.mark.parametrize(
    "prose",
    [
        "You will excel in a fast-paced team and react quickly. We offer job security.",
        "Excel in a fast-paced team.\n- React quickly to change.\n- Spark innovation.",
        "People who excel and react well under pressure.",
        "Use Python and excel at communication.",
        "You Will Excel Here",
        "We value stability, security, and growth.",
        "Job Security and a Social Security contribution.",
        "Work as a security guard. Ideas that spark joy.",
    ],
)
def test_everyday_words_are_not_skills(prose):
    assert not {"Excel", "React", "Spark", "Security"} & set(extract_skills(prose))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Excel", {"Excel"}),
        ("Security", {"Security"}),
        ("Built dashboards in Excel for finance.", {"Excel"}),
        ("MS Excel and ms excel", {"Excel"}),
        ("Advanced excel skills", {"Excel"}),
        ("Moved reports from Excel to Postgres.", {"Excel"}),
        ("Excel, including pivot tables", {"Excel"}),
        ("React.js front ends", {"React"}),
        ("Migrated an Angular app to React", {"React"}),
        ("React developer needed", {"React"}),
        ("python, react, excel", {"Python", "React", "Excel"}),
        ("Skills: python, react and excel.", {"Python", "React", "Excel"}),
        ("experience with react and typescript", {"React", "TypeScript"}),
        ("figma, excel, notion", {"Excel"}),
        ("Tools: git, security, spark", {"Git", "Security", "Spark"}),
        ("react and excel required", {"React", "Excel"}),
        ("Exported the data to excel", {"Excel"}),
        ("Hardened the security of our services", {"Security"}),
        ("Tuned Spark jobs", {"Spark"}),
        ("apache spark", {"Spark"}),
        ("Experience in information security", {"Security"}),
        ("application and network security", {"Security"}),
        ("Security Engineer", {"Security"}),
        ("knowledge of security", {"Security"}),
    ],
)
def test_everyday_words_are_skills_in_context(text, expected):
    assert expected <= set(extract_skills(text))


def test_no_substring_matches_inside_longer_words():
    found = extract_skills("We used Airflow and Sparkling water in Javanese docs.")
    assert "AI" not in found
    assert "Java" not in found


def test_plus_and_hash_names_survive_word_boundaries():
    found = extract_skills("Strong in C++ and C#.")
    assert "C++" in found
    assert "C#" in found


def test_skill_overlap_splits_matched_and_missing():
    matched, missing = skill_overlap(
        ["Python", "SQL"],
        "We need Python, Kubernetes and Terraform experience.",
    )
    assert matched == ["Python"]
    assert {"Kubernetes", "Terraform"} <= set(missing)
    assert "SQL" not in missing


def test_skill_overlap_on_empty_inputs():
    matched, missing = skill_overlap([], "")
    assert matched == []
    assert missing == []


def test_extra_terms_extend_the_vocabulary():
    assert "Splunk" not in extract_skills("Monitored with Splunk daily.")
    assert "Splunk" in extract_skills("Monitored with Splunk daily.", extra_terms=("Splunk",))


def test_custom_terms_count_on_the_job_side_too():
    matched, missing = skill_overlap(
        ["Splunk"], "Splunk and Zig needed.", extra_terms=("Splunk", "Zig")
    )
    assert (matched, missing) == (["Splunk"], ["Zig"])


def test_a_custom_term_that_is_already_an_alias_is_one_skill():
    assert extract_skills("k8s and Postgres", extra_terms=("K8s", "Postgres")) == [
        "Kubernetes",
        "PostgreSQL",
    ]
