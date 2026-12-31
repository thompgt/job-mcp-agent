"""Exports hold everything the resume says, and nothing executable."""

from __future__ import annotations

import io

import pytest

from careercraft.core.export import export_filename, export_resume, to_html, to_markdown
from careercraft.core.resume import parse_resume_text
from careercraft.models import ExperienceEntry, ParsedResume, TailoredResume


def test_every_format_keeps_the_whole_resume(resume_text):
    resume = parse_resume_text(resume_text)
    lines = [line for line in resume.to_full_text().splitlines() if ", " not in line]
    page = to_html(resume)
    for text in (to_markdown(resume), page):
        for line in lines:
            assert line in text.replace("\\", "").replace("&#x27;", "'").replace("&amp;", "&")
        assert "jane.doe@example.com" in text.replace("\\", "")


def test_sections_keep_the_original_order():
    resume = parse_resume_text("Jane Doe\n\nSKILLS\nPython\n\nEDUCATION\nState University 2021\n")
    text = to_markdown(resume)
    assert text.index("## Skills") < text.index("## Education")


def test_html_is_escaped():
    attack = '<script>alert(1)</script><img src=x onerror="x">'
    resume = ParsedResume(name=attack, experience=[ExperienceEntry(title=attack, period=attack)])
    page = to_html(resume)
    assert "<script" not in page and "<img" not in page
    assert "<script" not in to_markdown(resume).replace("\\<", "")


def test_markdown_syntax_is_escaped():
    resume = ParsedResume(summary="# Not a *heading*")
    assert "\\# Not a \\*heading\\*" in to_markdown(resume)


@pytest.mark.parametrize("fmt", ["markdown", "html", "docx"])
def test_an_empty_resume_still_exports(fmt):
    if fmt == "docx":
        pytest.importorskip("docx")
    assert export_resume(ParsedResume(), fmt)


def test_the_filename_is_safe():
    tailored = TailoredResume(
        id="t",
        resume_id="r",
        job_id="j",
        company="../../Evil\r\n: Co",
        resume=ParsedResume(name="Zoë"),
    )
    assert export_filename(tailored, "docx") == "zo-resume-evil-co.docx"


def test_word_round_trips_through_the_parser(resume_text, tmp_path):
    docx = pytest.importorskip("docx")
    from careercraft.core.resume import extract_text

    original = parse_resume_text(resume_text)
    original.experience[0].highlights[0] += "\x0b"
    content = export_resume(original, "docx")
    assert not docx.Document(io.BytesIO(content)).tables

    path = tmp_path / "resume.docx"
    path.write_bytes(content)
    again = parse_resume_text(extract_text(path).text)
    assert again.name == original.name
    assert [len(e.highlights) for e in again.experience] == [
        len(e.highlights) for e in original.experience
    ]
    assert [(e.title, e.organization, e.period) for e in again.experience] == [
        (e.title, e.organization, e.period) for e in original.experience
    ]
    assert [p.name for p in again.projects] == [p.name for p in original.projects]
    assert [g.items for g in again.skill_groups] == [g.items for g in original.skill_groups]
