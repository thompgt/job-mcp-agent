"""Reading a portfolio's JSON resume."""

from __future__ import annotations

import json

from careercraft.core.resume.profile import parse_profile

PROFILE = {
    "education": {
        "school": "State University",
        "degree": "B.S. in Data Science",
        "minor": "Mathematics",
        "graduation": "Expected May 2026",
    },
    "experience": [
        {
            "company": "Acme",
            "title": "Dev",
            "dates": "2026 – Present",
            "summary": "On AI.",
            "points": [],
        },
        {"company": "Old Co", "title": "Intern", "points": ["Cut **SQL** time by **20%**."]},
    ],
    "resumeProjects": [{"company": "Ratings", "title": "Analysis", "points": ["Ran tests."]}],
    "skills": [{"category": "Languages", "items": ["Python", "SQL"]}],
    "coursework": ["Machine Learning"],
    "interests": [{"emoji": "🏀", "label": "Basketball"}],
}


def test_the_profile_becomes_a_resume():
    resume = parse_profile(json.dumps(PROFILE))
    assert [e.organization for e in resume.experience] == ["Acme", "Old Co"]
    assert resume.experience[0].highlights == ["On AI."], "a new role keeps its summary"
    assert resume.experience[1].highlights == ["Cut SQL time by 20%."]
    assert resume.projects[0].name == "Ratings"
    assert resume.education[0].years == ["2026"]
    assert "Relevant coursework: Machine Learning" in resume.education[0].details
    assert resume.skill_groups[0].items == ["Python", "SQL"]
    assert {"Python", "SQL"} <= set(resume.skills)
    assert resume.other_sections[0].lines == ["Basketball"]
    assert resume.name is None and resume.contacts.email is None


async def test_contacts_come_from_the_latest_resume(service, resume_text):
    await service.parse_resume(text=resume_text)
    resume, source = await service.import_profile(json.dumps(PROFILE))
    assert source is not None and resume.name == "Jane Doe"
    assert (await service.get_resume(None)).id == resume.id

    plain, source = await service.import_profile(json.dumps(PROFILE), copy_contacts=False)
    assert source is None and plain.name is None
