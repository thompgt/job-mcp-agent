"""The parser must not merge, misfile or drop what a resume says.

Tailoring and export build on this structure, so a bullet lost here is a
bullet missing from the document someone sends to an employer.
"""

from __future__ import annotations

import pytest

from careercraft.core.resume.extract import LayoutLine
from careercraft.core.resume.parse import parse_resume_text, split_sections
from careercraft.models import ParsedResume


def experience(body: str):
    return parse_resume_text(f"Jane Doe\n\nEXPERIENCE\n{body}").experience


def projects(body: str):
    return parse_resume_text(f"Jane Doe\n\nPROJECTS\n{body}").projects


@pytest.mark.parametrize("marker", ["- ", "• ", "* ", "● ", "▪ ", "  - ", "•\n"])
def test_bullets_without_full_stops_stay_separate(marker):
    bullets = [
        "Built data pipelines in Python",
        "Reduced query latency by 40%",
        "Mentored three juniors",
    ]
    body = "Acme Corp\nSoftware Engineer\nJan 2022 - Present\n"
    roles = experience(body + "\n".join(marker + b for b in bullets))
    assert [(r.organization, r.title) for r in roles] == [("Acme Corp", "Software Engineer")]
    assert roles[0].highlights == bullets


def test_a_wrapped_bullet_is_rejoined():
    roles = experience(
        "Acme Corp\nSoftware Engineer   Jan 2022 - Present\n"
        "- Moved the nightly reporting jobs from cron onto Airflow and\n"
        "Kubernetes so that failures page the right team\n"
        "- Cut costs\n"
    )
    assert roles[0].highlights == [
        "Moved the nightly reporting jobs from cron onto Airflow and "
        "Kubernetes so that failures page the right team",
        "Cut costs",
    ]


def test_adjacent_employers_without_blank_lines():
    roles = experience(
        "Acme Corp\nSoftware Engineer   Jan 2022 - Present\n- Built the billing service\n"
        "- Ran on-call\n"
        "Beta Labs\nData Analyst   Jan 2020 - Dec 2021\n- Wrote dashboards\n"
    )
    assert [(r.organization, r.title, r.highlights) for r in roles] == [
        ("Acme Corp", "Software Engineer", ["Built the billing service", "Ran on-call"]),
        ("Beta Labs", "Data Analyst", ["Wrote dashboards"]),
    ]


def test_title_before_employer():
    roles = experience(
        "Software Engineer   Jan 2022 - Present\nAcme Corp\n- Built things\n\n"
        "Data Analyst   Jan 2020 - Dec 2021\nBeta Labs\n- Wrote dashboards\n"
    )
    assert [(r.organization, r.title) for r in roles] == [
        ("Acme Corp", "Software Engineer"),
        ("Beta Labs", "Data Analyst"),
    ]


def test_employer_and_dates_before_title():
    roles = experience("Acme Corp   Jan 2022 - Present\nSoftware Engineer\n- Built things\n")
    assert [(r.organization, r.title, r.period) for r in roles] == [
        ("Acme Corp", "Software Engineer", "Jan 2022 - Present")
    ]


def test_a_promotion_keeps_both_titles():
    roles = experience(
        "Acme Corp\nSenior Engineer   Jan 2022 - Present\n- Led the platform\n"
        "Software Engineer   Jan 2020 - Dec 2021\n- Built the platform\n"
    )
    assert [(r.organization, r.title, r.highlights) for r in roles] == [
        ("Acme Corp", "Senior Engineer", ["Led the platform"]),
        ("Acme Corp", "Software Engineer", ["Built the platform"]),
    ]


def test_plus_signs_survive():
    roles = experience(
        "Acme Corp\nSoftware Engineer   Jan 2022 - Present\n- Led 20+ people writing C++ and SQL\n"
    )
    assert roles[0].highlights == ["Led 20+ people writing C++ and SQL"]


def test_project_bullets_do_not_become_projects(resume_text):
    found = parse_resume_text(resume_text).projects
    assert [p.name for p in found] == ["Transit Delay Forecaster", "Grocery Price Tracker"]
    assert [len(p.highlights) for p in found] == [2, 1]
    assert (
        found[1]
        .highlights[0]
        .endswith("PostgreSQL snapshot, with an Airflow DAG orchestrating the run.")
    )


def test_projects_without_blank_lines_between_them():
    found = projects("Tracker\n- Scraped prices\n- Stored them\nForecaster\n- Trained a model\n")
    assert [(p.name, p.highlights) for p in found] == [
        ("Tracker", ["Scraped prices", "Stored them"]),
        ("Forecaster", ["Trained a model"]),
    ]


FULL = """Jane Doe
jane@example.com

Summary
Engineer who likes data.

EXPERIENCE
Acme Corp
Software Engineer
Jan 2022 - Present
- Built pipelines

EDUCATION
State University
B.S. in Data Science, 2021 - 2025
Relevant coursework: databases, statistics

SKILLS
Languages: Python, C++
Data: Apache Iceberg, dbt,
PostgreSQL (PostGIS, pgvector)

CERTIFICATIONS
- AWS Solutions Architect
- CKA

AWARDS
Dean's List

PUBLICATIONS
Doe, J. A Paper About Things

INTERESTS
Chess
"""


def test_no_section_is_dropped():
    resume = parse_resume_text(FULL)
    assert resume.summary == "Engineer who likes data."
    assert resume.certifications == ["AWS Solutions Architect", "CKA"]
    assert resume.awards == ["Dean's List"]
    assert [(s.name, s.lines) for s in resume.other_sections] == [
        ("publications", ["Doe, J. A Paper About Things"]),
        ("interests", ["Chess"]),
    ]
    assert resume.education[0].details == [
        "State University",
        "Relevant coursework: databases, statistics",
    ]


def test_skill_groups_keep_category_wording_and_order():
    groups = parse_resume_text(FULL).skill_groups
    assert [(g.category, g.items) for g in groups] == [
        ("Languages", ["Python", "C++"]),
        ("Data", ["Apache Iceberg", "dbt", "PostgreSQL (PostGIS, pgvector)"]),
    ]


def test_the_last_skill_does_not_keep_its_and():
    resume = parse_resume_text("Jane Doe\n\nSKILLS\nLanguages: Java, SQL, and Bash\n")
    assert resume.skill_groups[0].items == ["Java", "SQL", "Bash"]


def test_skills_one_per_line():
    resume = parse_resume_text("Jane Doe\n\nSKILLS\nPython\nSQL\nDocker\n")
    assert resume.skill_groups[0].items == ["Python", "SQL", "Docker"]


def test_two_experience_sections_are_both_kept():
    sections = split_sections("EXPERIENCE\nAcme\n\nEDUCATION\nBSc\n\nWORK EXPERIENCE\nBeta\n")
    assert "Acme" in sections["experience"]
    assert "Beta" in sections["experience"]


def test_a_bold_job_title_is_not_a_section():
    lines = [
        LayoutLine("Experience", 11, True),
        LayoutLine("Project Lead", 11, True),
        LayoutLine("• Ran it", 11, False),
        LayoutLine("Education", 11, True),
        LayoutLine("BSc 2020", 11, False),
    ]
    resume = parse_resume_text("\n".join(ln.text for ln in lines), layout_lines=lines)
    assert resume.sections_detected == ["education", "experience"]


def test_resumes_stored_before_these_fields_still_load():
    old = parse_resume_text(FULL).model_dump(
        exclude={"summary", "skill_groups", "certifications", "awards", "other_sections"}
    )
    assert ParsedResume.model_validate(old).certifications == []


def test_a_president_is_a_title_not_an_employer():
    roles = experience(
        "Beta Society   Feb 2024 - Present\nChapter President\n- Led a team of 5\n- Ran events\n"
    )
    assert [(r.organization, r.title, r.period) for r in roles] == [
        ("Beta Society", "Chapter President", "Feb 2024 - Present")
    ]


def test_a_project_date_is_not_part_of_its_name():
    found = projects("Price Tracker   Sept 2025 - Dec 2025\n- Scraped prices\n- Stored them\n")
    assert [(p.name, p.period) for p in found] == [("Price Tracker", "Sept 2025 - Dec 2025")]


def test_skills_in_two_columns():
    lines = [
        LayoutLine("SKILLS", 14, True),
        LayoutLine("Languages   Python, SQL", 11, False),
        LayoutLine("Data   dbt, DuckDB", 11, False),
        LayoutLine("EDUCATION", 14, True),
        LayoutLine("BSc 2020", 11, False),
    ]
    groups = parse_resume_text("x", layout_lines=lines).skill_groups
    assert [(g.category, g.items) for g in groups] == [
        ("Languages", ["Python", "SQL"]),
        ("Data", ["dbt", "DuckDB"]),
    ]


@pytest.mark.requires_pdf
def test_pdf_keeps_right_aligned_dates_on_their_line(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    pytest.importorskip("pypdf")
    from careercraft.core.resume.extract import extract_text

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "EXPERIENCE", fontsize=14, fontname="hebo")
    page.insert_text((50, 80), "Software Engineer", fontsize=11, fontname="hebo")
    page.insert_text((400, 80), "Jun 2024 - Aug 2025", fontsize=11)
    page.insert_text((50, 95), "Acme Corp", fontsize=11)
    page.insert_text((50, 110), "- Built things", fontsize=11)
    path = tmp_path / "resume.pdf"
    doc.save(str(path))
    doc.close()

    lines = extract_text(path).layout_lines
    assert [ln.text for ln in lines][1] == "Software Engineer   Jun 2024 - Aug 2025"
    assert [ln.bold for ln in lines] == [True, True, False, False]


def test_the_rest_of_the_header_and_the_section_order_are_kept():
    resume = parse_resume_text(
        "Jane Doe\nLeeds, UK | jane@example.com | https://janedoe.dev | github.com/janedoe\n\n"
        "SKILLS\nPython\n\nEDUCATION\nState University, B.S. 2021\n"
    )
    assert resume.contacts.other == ["Leeds, UK", "https://janedoe.dev"]
    assert resume.section_order == ["skills", "education"]
