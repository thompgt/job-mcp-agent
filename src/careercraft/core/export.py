"""Write a resume as Markdown, HTML or Word.

One column, standard headings and no tables, because applicant tracking
systems read those reliably. PDF is printed from the HTML.
"""

from __future__ import annotations

import html
import io
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

from careercraft.errors import DependencyMissing
from careercraft.models import ExportFormat, ParsedResume, TailoredResume

_HEADINGS = {
    "profile": "Summary",
    "experience": "Experience",
    "projects": "Projects",
    "skills": "Skills",
    "education": "Education",
    "certifications": "Certifications",
    "awards": "Awards",
}
#: Sections the parser merges into experience.
_MERGED = {"internship experience": "experience", "extra-curricular": "experience"}
#: XML, and so Word, cannot hold these.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

SUFFIXES: dict[ExportFormat, str] = {"markdown": "md", "html": "html", "docx": "docx"}


@dataclass(frozen=True, slots=True)
class Block:
    kind: Literal["name", "contact", "heading", "entry", "role", "bullet", "text", "skills"]
    text: str
    #: Dates for an entry or role, or the items of a skills line.
    side: str = ""


def export_resume(resume: ParsedResume, fmt: ExportFormat) -> bytes:
    writers: dict[ExportFormat, Callable[[ParsedResume], bytes]] = {
        "markdown": lambda r: to_markdown(r).encode(),
        "html": lambda r: to_html(r).encode(),
        "docx": to_docx,
    }
    return writers[fmt](resume)


def export_filename(tailored: TailoredResume, fmt: ExportFormat) -> str:
    """Letters, digits and hyphens only: the job title comes from a job board."""
    words = [tailored.resume.name or "", "resume", tailored.company or tailored.job_title]
    slug = re.sub(r"[^A-Za-z0-9]+", "-", " ".join(words)).strip("-").lower()
    return f"{slug[:80].strip('-')}.{SUFFIXES[fmt]}"


def _blocks(resume: ParsedResume) -> Iterator[Block]:
    """The resume in reading order, with its own section order kept."""
    if resume.name:
        yield Block("name", resume.name)
    contacts = resume.contacts
    known = [contacts.email, contacts.phone, contacts.linkedin, contacts.github, *contacts.other]
    if any(known):
        yield Block("contact", " | ".join(_short_link(c) for c in known if c))

    bodies = {
        "profile": [Block("text", resume.summary)] if resume.summary else [],
        "experience": list(_experience(resume)),
        "projects": list(_projects(resume)),
        "skills": [Block("skills", g.category, ", ".join(g.items)) for g in resume.skill_groups],
        "education": list(_education(resume)),
        "certifications": [Block("bullet", c) for c in resume.certifications],
        "awards": [Block("bullet", a) for a in resume.awards],
    }
    headings = dict(_HEADINGS)
    for section in resume.other_sections:
        bodies[section.name] = [Block("bullet", line) for line in section.lines]
        headings[section.name] = section.name.title()

    order = [_MERGED.get(name, name) for name in resume.section_order]
    for name in dict.fromkeys([n for n in order if n in bodies] + list(bodies)):
        if bodies[name]:
            yield Block("heading", headings[name])
            yield from bodies[name]


def _experience(resume: ParsedResume) -> Iterator[Block]:
    for role in resume.experience:
        # Employer and title on separate lines: on one line, parsers have to
        # guess where the title stops.
        if role.organization and role.title:
            yield Block("entry", role.organization)
            yield Block("role", role.title, role.period or "")
        else:
            yield Block("entry", role.title or role.organization, role.period or "")
        yield from (Block("bullet", h) for h in role.highlights)


def _projects(resume: ParsedResume) -> Iterator[Block]:
    for project in resume.projects:
        title = ", ".join(p for p in (project.name, project.role, project.location) if p)
        yield Block("entry", title, project.period or "")
        yield from (Block("bullet", h) for h in project.highlights)


def _education(resume: ParsedResume) -> Iterator[Block]:
    for entry in resume.education:
        yield Block("entry", entry.text)
        yield from (Block("text", d) for d in entry.details)


def _short_link(value: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", value)


# --------------------------------------------------------------- markdown


def _md(text: str) -> str:
    # HTML in Markdown is live in most viewers, so it is escaped too.
    text = re.sub(r"([\\`*_\[\]<>])", r"\\\1", " ".join(text.split()))
    return re.sub(r"^(#+|[-+]|\d+(?=[.)]))(?=[\s.)])", r"\\\1", text)


def to_markdown(resume: ParsedResume) -> str:
    out: list[str] = []
    previous = ""
    for block in _blocks(resume):
        text, side = _md(block.text), _md(block.side)
        if block.kind == "role":
            out[-1] += "  "  # a line break, not a new paragraph
        elif out and not (block.kind == previous and block.kind in ("bullet", "skills")):
            out.append("")
        if block.kind == "name":
            out.append(f"# {text}")
        elif block.kind == "heading":
            out.append(f"## {text}")
        elif block.kind == "entry":
            out.append(f"**{text}**" + (f" ({side})" if side else ""))
        elif block.kind == "role":
            out.append(f"*{text}*" + (f" ({side})" if side else ""))
        elif block.kind == "bullet":
            out.append(f"- {text}")
        elif block.kind == "skills":
            out.append(f"- **{text}:** {side}" if text else f"- {side}")
        else:
            out.append(text)
        previous = block.kind
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------- html

_CSS = """
@page { margin: 0.5in; }
body { font: 10.5pt/1.35 Calibri, Arial, sans-serif; color: #111; background: #fff;
       max-width: 7.5in; margin: 0.5in auto; padding: 0 16px; }
h1 { font-size: 18pt; margin: 0; text-align: center; }
.contact { text-align: center; margin: 2pt 0 0; }
h2 { font-size: 11.5pt; margin: 10pt 0 3pt; border-bottom: 1px solid #444; }
h3 { font-size: 10.5pt; margin: 5pt 0 0; break-after: avoid; }
h3 span, .role span { float: right; font-weight: normal; font-style: normal; }
.role { margin: 0; font-style: italic; break-after: avoid; }
p { margin: 2pt 0; }
ul { margin: 2pt 0; padding-left: 16pt; }
@media print { body { margin: 0; padding: 0; max-width: none; } }
"""


def to_html(resume: ParsedResume) -> str:
    body: list[str] = []
    in_list = False
    for block in _blocks(resume):
        text, side = html.escape(block.text), html.escape(block.side)
        if in_list != (block.kind == "bullet"):
            body.append("</ul>" if in_list else "<ul>")
            in_list = not in_list
        if block.kind == "name":
            body.append(f"<h1>{text}</h1>")
        elif block.kind == "contact":
            body.append(f'<p class="contact">{text}</p>')
        elif block.kind == "heading":
            body.append(f"<h2>{text}</h2>")
        elif block.kind == "entry":
            body.append(f"<h3>{f'<span>{side}</span>' if side else ''}{text}</h3>")
        elif block.kind == "role":
            body.append(f'<p class="role">{f"<span>{side}</span>" if side else ""}{text}</p>')
        elif block.kind == "bullet":
            body.append(f"<li>{text}</li>")
        elif block.kind == "skills":
            body.append(f"<p>{f'<strong>{text}:</strong> ' if text else ''}{side}</p>")
        else:
            body.append(f"<p>{text}</p>")
    if in_list:
        body.append("</ul>")
    title = html.escape(resume.name or "Resume")
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )


# ------------------------------------------------------------------- docx


def to_docx(resume: ParsedResume) -> bytes:
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:
        raise DependencyMissing("Word export", "pdf") from exc

    document = Document()
    page = document.sections[0]
    page.left_margin = page.right_margin = Inches(0.6)
    page.top_margin = page.bottom_margin = Inches(0.5)
    width = (page.page_width or Inches(8.5)) - Inches(1.2)
    for style, size in (("Normal", 10.5), ("Title", 18), ("Heading 1", 12), ("List Bullet", 10.5)):
        font = document.styles[style].font
        font.name, font.size, font.color.rgb = "Calibri", Pt(size), RGBColor(0x11, 0x11, 0x11)
        document.styles[style].paragraph_format.space_after = Pt(2)
    document.styles["Heading 1"].paragraph_format.space_before = Pt(8)

    for block in _blocks(resume):
        text, side = (_CONTROL_RE.sub("", t) for t in (block.text, block.side))
        if block.kind == "name":
            document.add_paragraph(text, "Title").alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif block.kind == "contact":
            document.add_paragraph(text).alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif block.kind == "heading":
            document.add_paragraph(text, "Heading 1")
        elif block.kind == "bullet":
            document.add_paragraph(text, "List Bullet")
        elif block.kind in ("entry", "role"):
            line = document.add_paragraph()
            line.paragraph_format.keep_with_next = True
            run = line.add_run(text)
            run.bold, run.italic = block.kind == "entry", block.kind == "role"
            if side:
                line.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
                line.add_run(f"\t{side}")
        elif block.kind == "skills":
            line = document.add_paragraph()
            if text:
                line.add_run(f"{text}: ").bold = True
            line.add_run(side)
        else:
            document.add_paragraph(text)
    document.core_properties.author = _CONTROL_RE.sub("", resume.name or "")[:255]
    document.core_properties.title = "Resume"
    document.core_properties.comments = ""

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
