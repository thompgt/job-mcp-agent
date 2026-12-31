"""Cleaning a posting must keep the layout that says what is required."""

from __future__ import annotations

import pytest

from careercraft.core.jobs.text import html_to_text, read_posting
from careercraft.core.matching.heuristics import job_requires_masters
from careercraft.models import Job


def test_html_blocks_become_lines():
    raw = (
        "<h3>Requirements</h3>\n<ul><li>Python &amp; <b>SQL</b></li>\n<li><p>Docker</p></li></ul>"
        "<p>Nice to have<br>Go</p><script>var x = 1;</script>"
    )
    assert html_to_text(raw) == "Requirements\n- Python & SQL\n- Docker\nNice to have\nGo"


def test_plain_text_keeps_its_lines():
    assert html_to_text("Requirements\n-  Python\n\n- SQL") == "Requirements\n- Python\n- SQL"


@pytest.mark.parametrize(
    ("heading", "section"),
    [
        ("Requirements", "required"),
        ("What you'll need:", "required"),
        ("What you’ll bring", "required"),
        ("## Minimum Qualifications", "required"),
        ("Preferred Qualifications", "preferred"),
        ("**Nice to have**", "preferred"),
        ("Bonus points", "preferred"),
        ("What you'll do", "duties"),
        ("Benefits", "ignored"),
        ("About Acme", "about"),
    ],
)
def test_headings(heading, section):
    assert [(s.text, s.section) for s in read_posting(f"{heading}\n- Item")] == [("Item", section)]


def test_a_short_line_about_a_skill_is_not_a_heading():
    found = read_posting("Requirements\nPython required\nTerraform is a plus")
    assert [s.text for s in found] == ["Python required", "Terraform is a plus"]


def test_headings_inside_flat_text():
    found = read_posting("We sell tea. Requirements: Python. Nice to have: Go.")
    assert [(s.text, s.section) for s in found] == [
        ("We sell tea.", "general"),
        ("Python.", "required"),
        ("Go.", "preferred"),
    ]


def _job(description: str) -> Job:
    return Job(id="x", title="Analyst", description=description)


def test_a_degree_under_nice_to_have_is_not_a_gate():
    assert not job_requires_masters(_job("Requirements\n- SQL\nNice to have\n- Master's degree"))
    assert job_requires_masters(_job("Nice to have\n- SQL\nRequirements\n- Master's degree"))


def test_unbulleted_content_is_not_mistaken_for_a_heading():
    lines = [
        "Excellent communication skills",
        "You have shipped Python services",
        "Annual bonus target 10%",
        "Python and data skills",
    ]
    found = read_posting("Preferred\n" + "\n".join(lines))
    assert [(s.text, s.section) for s in found] == [(ln, "preferred") for ln in lines]
