import httpx2 as httpx
import openai

from app import schemas
from tests.conftest import FakeCompletions


def _openai_error(cls, status):
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    resp = httpx.Response(status, request=req, json={"error": {"message": "x"}})
    return cls("boom", response=resp, body=None)


# ---------------- Phase 1: status + configuration ----------------
def test_status_when_not_configured(client):
    r = client.get("/ai/status")
    assert r.status_code == 200
    assert r.json()["data"] == {"enabled": False, "model": None}


def test_status_when_configured(client, fake_ai):
    assert client.get("/ai/status").json()["data"]["enabled"] is True


def test_breakdown_not_configured_returns_503(client, auth_headers, make_task):
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 503
    body = r.json()
    assert body["error"]["code"] == "AI_NOT_CONFIGURED"
    assert "OPENAI_API_KEY" in body["message"]


def test_bad_api_key_is_reported_clearly(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(parse_exc=_openai_error(openai.AuthenticationError, 401))
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 502
    assert "API key" in r.json()["message"]
    assert "sk-test" not in r.text


def test_quota_error_returns_429(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(parse_exc=_openai_error(openai.RateLimitError, 429))
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "AI_RATE_LIMITED"


# ---------------- Phase 2: breakdown ----------------
def test_breakdown_success_and_cleanup(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(parsed=schemas.TaskBreakdownResponse(
        subtasks=["  Pick a template ", "- Write About section", "Pick a template", "", "Deploy to Vercel"]))
    task = make_task(description="personal site")
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["subtasks"] == ["Pick a template", "Write About section", "Deploy to Vercel"]
    kind, kwargs = fake_ai.completions.calls[0]
    assert kind == "parse"
    assert "personal site" in kwargs["messages"][1]["content"]


def test_breakdown_falls_back_to_json_mode(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(
        parse_exc=_openai_error(openai.BadRequestError, 400),
        content='```json\n{"subtasks": ["A", "B", "C"]}\n```',
    )
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["subtasks"] == ["A", "B", "C"]
    assert [c[0] for c in fake_ai.completions.calls] == ["parse", "create"]


def test_breakdown_garbage_json_is_502(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(
        parse_exc=_openai_error(openai.BadRequestError, 400), content="not json")
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 502


def test_breakdown_other_users_task_is_404(client, auth_headers, make_task, fake_ai):
    task = make_task()
    # second user
    client.post("/register", json={"email": "other@example.com", "password": "password123"})
    tok = client.post("/login", json={"email": "other@example.com", "password": "password123"}).json()["data"]["access_token"]
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 404
    assert fake_ai.completions.calls == []


def test_breakdown_requires_auth(client, make_task):
    task = make_task()
    assert client.post(f"/ai/tasks/{task['id']}/breakdown").status_code == 401
