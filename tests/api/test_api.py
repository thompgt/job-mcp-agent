"""The HTTP API."""

from __future__ import annotations

import pytest

RESUME_FIELDS = {"id", "name", "skills", "experience", "education", "projects"}


# ------------------------------------------------------------------ meta


async def test_health_reports_more_than_ok(client):
    response = await client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]
    assert body["llm_available"] is False


async def test_health_says_nothing_about_the_user(client, resume_text):
    """It is the only route without AuthDep, so it answers strangers.

    It used to include the store's row counts, which told anyone who could
    reach the port how many resumes and letters the operator had stored.
    """
    await client.post("/api/resumes/parse", json={"text": resume_text})

    body = (await client.get("/api/health")).json()
    assert "stats" not in body
    assert set(body) == {"status", "version", "llm_available"}


async def test_capabilities_names_the_fix_for_anything_missing(client):
    body = (await client.get("/api/capabilities")).json()
    assert body["transport"] == "http"
    for cap in body["capabilities"]:
        if not cap["available"]:
            assert cap["enable_with"]


async def test_the_openapi_schema_is_generated(client):
    schema = (await client.get("/openapi.json")).json()
    assert schema["info"]["title"] == "CareerCraft"
    assert "/api/match" in schema["paths"]
    # The frontend generates its client from this; unnamed shapes make that
    # client unusable.
    assert "ParsedResume" in schema["components"]["schemas"]
    assert "MatchResult" in schema["components"]["schemas"]


# --------------------------------------------------------------- resumes


async def test_parse_text(client, resume_text):
    response = await client.post("/api/resumes/parse", json={"text": resume_text})
    assert response.status_code == 200
    body = response.json()
    assert set(body) >= RESUME_FIELDS
    assert body["name"] == "Jane Doe"
    assert "Python" in body["skills"]


async def test_parse_rejects_an_empty_body(client):
    assert (await client.post("/api/resumes/parse", json={"text": ""})).status_code == 422


async def test_parse_rejects_unknown_fields(client, resume_text):
    response = await client.post(
        "/api/resumes/parse", json={"text": resume_text, "path": "/etc/passwd"}
    )
    assert response.status_code == 422, "extra='forbid' must reject a smuggled path"


async def test_upload_and_parse(client, resume_text):
    response = await client.post(
        "/api/resumes/upload",
        files={"file": ("cv.txt", resume_text.encode(), "text/plain")},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Jane Doe"


async def test_upload_rejects_an_unsupported_type(client):
    response = await client.post(
        "/api/resumes/upload",
        files={"file": ("payload.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "validation_failed"


async def test_upload_enforces_the_size_cap(client, settings):
    settings.max_upload_bytes = 512
    response = await client.post(
        "/api/resumes/upload",
        files={"file": ("cv.txt", b"x" * 4096, "text/plain")},
    )
    assert response.status_code == 400


async def test_the_upload_temp_file_does_not_survive(client, settings, resume_text):
    await client.post(
        "/api/resumes/upload",
        files={"file": ("cv.txt", resume_text.encode(), "text/plain")},
    )
    assert list(settings.upload_dir.iterdir()) == []


async def test_list_and_get_and_delete_a_resume(client, resume_text):
    parsed = (await client.post("/api/resumes/parse", json={"text": resume_text})).json()
    listed = (await client.get("/api/resumes")).json()
    assert [r["id"] for r in listed] == [parsed["id"]]

    fetched = (await client.get(f"/api/resumes/{parsed['id']}")).json()
    assert fetched["name"] == "Jane Doe"

    assert (await client.delete(f"/api/resumes/{parsed['id']}")).status_code == 204
    assert (await client.get("/api/resumes")).json() == []


async def test_an_unknown_resume_is_a_404_with_a_remedy(client):
    response = await client.get("/api/resumes/nope")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "not_found"
    assert body["remedy"]


# ------------------------------------------------------------------ jobs


async def test_search_then_fetch_a_job(client):
    search = (await client.post("/api/jobs/search", json={"query": "data", "limit": 5})).json()
    assert search["jobs"]
    job_id = search["jobs"][0]["id"]

    fetched = (await client.get(f"/api/jobs/{job_id}")).json()
    assert fetched["id"] == job_id


async def test_search_validates_its_limit(client):
    assert (await client.post("/api/jobs/search", json={"limit": 0})).status_code == 422
    assert (await client.post("/api/jobs/search", json={"limit": 999})).status_code == 422


async def test_recent_jobs(client):
    await client.post("/api/jobs/search", json={"query": "data", "limit": 5})
    assert (await client.get("/api/jobs/recent")).json()


async def test_save_list_and_unsave(client):
    search = (await client.post("/api/jobs/search", json={"query": "data", "limit": 5})).json()
    job_id = search["jobs"][0]["id"]

    assert (await client.post(f"/api/jobs/{job_id}/save", json={"note": "yes"})).status_code == 200
    saved = (await client.get("/api/jobs/saved")).json()
    assert saved[0]["note"] == "yes"
    assert saved[0]["job"]["id"] == job_id

    assert (await client.delete(f"/api/jobs/{job_id}/save")).status_code == 204
    assert (await client.get("/api/jobs/saved")).json() == []


async def test_an_unknown_job_is_a_404(client):
    assert (await client.get("/api/jobs/nope")).status_code == 404


# -------------------------------------------------------- match & letters


async def test_match_returns_ranked_results(client, resume_text):
    parsed = (await client.post("/api/resumes/parse", json={"text": resume_text})).json()
    response = await client.post(
        "/api/match", json={"resume_id": parsed["id"], "query": "data", "min_score": 0.0}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["matches"]
    assert body["strategy_used"] == "keyword"
    assert all(m["rationale"] for m in body["matches"])


async def test_match_validates_min_score(client):
    assert (await client.post("/api/match", json={"min_score": 5})).status_code == 422


async def test_the_web_ui_gets_prose_not_a_brief(client, resume_text):
    """allow_brief defaults to false here: a browser has no model to write from."""
    parsed = (await client.post("/api/resumes/parse", json={"text": resume_text})).json()
    search = (await client.post("/api/jobs/search", json={"query": "data", "limit": 5})).json()

    response = await client.post(
        "/api/letters",
        json={"job_id": search["jobs"][0]["id"], "resume_id": parsed["id"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["letter"]["generated_by"] == "template"
    assert body["letter"]["text"]

    fetched = (await client.get(f"/api/letters/{body['id']}")).json()
    assert fetched["text"] == body["letter"]["text"]


async def test_a_letter_for_an_unknown_job_is_a_404(client):
    assert (await client.post("/api/letters", json={"job_id": "nope"})).status_code == 404


# ------------------------------------------------------------------ auth


@pytest.fixture
def token_client(settings, service):
    import httpx

    from careercraft.api.app import create_app

    settings.auth_token = "s3cret"
    app = create_app(settings)
    app.state.service = service
    app.state.settings = settings
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_a_configured_token_is_required(token_client):
    async with token_client as c:
        assert (await c.get("/api/resumes")).status_code == 401
        assert (
            await c.get("/api/resumes", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        ok = await c.get("/api/resumes", headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200


async def test_a_malformed_token_header_is_rejected_not_crashed(token_client):
    """Near-misses and wrong schemes 401 rather than raising out of the check.

    compare_digest is fussy — it raises TypeError on a str with non-ASCII and
    is not length-agnostic in the obvious way — so the prefix, empty and
    wrong-scheme cases are worth pinning.
    """
    async with token_client as c:
        for value in ("", "s3cret", "Basic s3cret", "Bearer s3cre", "Bearer s3cretX"):
            response = await c.get("/api/resumes", headers={"Authorization": value})
            assert response.status_code == 401, value


async def test_health_stays_open_so_probes_work(token_client):
    async with token_client as c:
        assert (await c.get("/api/health")).status_code == 200


# ------------------------------------------------------------- tailoring


async def _tailor(client, resume_text):
    await client.post("/api/resumes/parse", json={"text": resume_text})
    body = {"job_description": "Requirements\n- Postgres\n- Python", "title": "Dev"}
    response = await client.post("/api/tailor", json=body)
    assert response.status_code == 200, response.text
    return response.json()


async def test_paste_review_accept_and_download(client, resume_text):
    tailored = await _tailor(client, resume_text)
    url = f"/api/tailor/{tailored['id']}"
    assert (await client.get(url)).json() == tailored

    ids = [d["id"] for d in tailored["decisions"]]
    update = (await client.patch(url, json={"reject": ids})).json()
    assert not any(d["accepted"] for d in update["tailored"]["decisions"])

    download = await client.get(f"{url}/export", params={"format": "html"})
    assert "Jane Doe" in download.text
    assert download.headers["content-disposition"].startswith("attachment;")
    assert (await client.get(f"{url}/export", params={"format": "exe"})).status_code == 422

    letter = await client.post(
        "/api/letters", json={"job_id": tailored["job_id"], "tailored_id": tailored["id"]}
    )
    assert letter.status_code == 200

    assert (await client.delete(url)).status_code == 204
    assert (await client.get(url)).status_code == 404


async def test_tailoring_needs_exactly_one_job(client, resume_text):
    await client.post("/api/resumes/parse", json={"text": resume_text})
    assert (await client.post("/api/tailor", json={})).status_code == 400
    both = {"job_id": "x", "job_description": "y"}
    assert (await client.post("/api/tailor", json=both)).status_code == 400


async def test_suggesting_rewrites_without_a_model_is_a_clear_error(client, resume_text):
    tailored = await _tailor(client, resume_text)
    response = await client.post(f"/api/tailor/{tailored['id']}/rewrites")
    assert response.status_code == 502
    assert response.json()["remedy"]


async def test_the_browser_may_review_and_name_downloads(client):
    headers = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "PATCH"}
    assert (await client.options("/api/tailor/x", headers=headers)).status_code == 200
