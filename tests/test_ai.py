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


# ---------------- Phase 3: plan my day ----------------
def test_plan_with_no_tasks_skips_ai(client, auth_headers, fake_ai):
    r = client.post("/ai/plan", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["data"]["focus"] == []
    assert fake_ai.completions.calls == []


def test_plan_filters_hallucinated_ids(client, auth_headers, make_task, fake_ai):
    a = make_task("Write report", priority="high")
    b = make_task("Buy groceries", priority="low")
    fake_ai.completions = FakeCompletions(parsed=schemas.DailyPlanResponse(
        summary="Busy day.",
        focus=[
            schemas.PlanItem(task_id=b["id"], title="wrong title", reason="quick win"),
            schemas.PlanItem(task_id=99999, title="Invented", reason="nope"),
            schemas.PlanItem(task_id=a["id"], title="Write report", reason="deadline"),
            schemas.PlanItem(task_id=a["id"], title="dup", reason="dup"),
        ],
        tips=["Batch email", "Batch email", "Take breaks"],
    ))
    r = client.post("/ai/plan", headers=auth_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert [i["task_id"] for i in data["focus"]] == [b["id"], a["id"]]
    assert data["focus"][0]["title"] == "Buy groceries"  # real title, not the AI's
    assert data["tips"] == ["Batch email", "Take breaks"]


def test_plan_excludes_completed_tasks(client, auth_headers, make_task, fake_ai):
    done = make_task("Done already")
    client.patch(f"/tasks/{done['id']}/complete", headers=auth_headers)
    open_t = make_task("Still open")
    fake_ai.completions = FakeCompletions(parsed=schemas.DailyPlanResponse(
        summary="s", focus=[schemas.PlanItem(task_id=open_t["id"], title="x", reason="r")], tips=[]))
    client.post("/ai/plan", headers=auth_headers)
    sent = fake_ai.completions.calls[0][1]["messages"][1]["content"]
    assert "Still open" in sent and "Done already" not in sent


# ---------------- Phase 4: quick add ----------------
def test_parse_task(client, auth_headers, fake_ai):
    fake_ai.completions = FakeCompletions(parsed=schemas.AITaskSuggestion(
        title="  Send internship report  ", description="  To Prof. Sharma by Friday ", priority="high"))
    r = client.post("/ai/tasks/parse", json={"text": "urgent send report to prof sharma by friday"},
                    headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "title": "Send internship report", "description": "To Prof. Sharma by Friday", "priority": "high"}
    # parse does NOT create a task
    assert client.get("/tasks", headers=auth_headers).json()["data"] == []


def test_parse_task_blank_text_is_422(client, auth_headers, fake_ai):
    r = client.post("/ai/tasks/parse", json={"text": "   "}, headers=auth_headers)
    assert r.status_code == 422
    assert fake_ai.completions.calls == []


def test_parse_requires_auth(client):
    assert client.post("/ai/tasks/parse", json={"text": "x"}).status_code == 401


def test_blank_task_title_is_422_not_500(client, auth_headers):
    # Regression: custom validator errors used to crash the 422 handler.
    r = client.post("/tasks", json={"title": "   "}, headers=auth_headers)
    assert r.status_code == 422


# ---------------- Fix: slow thinking models ----------------
def test_reasoning_effort_is_sent_when_configured(client, auth_headers, make_task, fake_ai, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_REASONING_EFFORT", "Low")
    fake_ai.completions = FakeCompletions(parsed=schemas.TaskBreakdownResponse(subtasks=["A", "B"]))
    task = make_task()
    client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert fake_ai.completions.calls[0][1]["reasoning_effort"] == "low"


def test_reasoning_effort_not_sent_by_default(client, auth_headers, make_task, fake_ai):
    fake_ai.completions = FakeCompletions(parsed=schemas.TaskBreakdownResponse(subtasks=["A", "B"]))
    task = make_task()
    client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert "reasoning_effort" not in fake_ai.completions.calls[0][1]


def test_timeout_message_mentions_fix(client, auth_headers, make_task, fake_ai):
    req = httpx.Request("POST", "https://x/v1/chat/completions")
    fake_ai.completions = FakeCompletions(parse_exc=openai.APITimeoutError(request=req))
    task = make_task()
    r = client.post(f"/ai/tasks/{task['id']}/breakdown", headers=auth_headers)
    assert r.status_code == 502
    assert "AI_REASONING_EFFORT" in r.json()["message"]
