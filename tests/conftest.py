import os
import sys
import tempfile
import uuid
from types import SimpleNamespace

# Isolated SQLite DB + dummy secrets BEFORE the app is imported.
_db_path = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"
os.environ.setdefault("SECRET_KEY", "test-secret-key-that-is-at-least-32-bytes-long")
os.environ["OPENAI_API_KEY"] = ""

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.services import ai_service


class FakeCompletions:
    """Mimics client.chat.completions for both .parse() and .create()."""

    def __init__(self, parsed=None, content=None, parse_exc=None, create_exc=None):
        self.parsed, self.content = parsed, content
        self.parse_exc, self.create_exc = parse_exc, create_exc
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(("parse", kwargs))
        if self.parse_exc:
            raise self.parse_exc
        msg = SimpleNamespace(parsed=self.parsed, refusal=None, content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    def create(self, **kwargs):
        self.calls.append(("create", kwargs))
        if self.create_exc:
            raise self.create_exc
        msg = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth_headers(client):
    email = f"u{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/register", json={"email": email, "password": "password123", "name": "T"})
    assert r.status_code == 201, r.text
    r = client.post("/login", json={"email": email, "password": "password123"})
    token = r.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def fake_ai(monkeypatch):
    """Turn AI 'on' and route all calls to a FakeCompletions object."""
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    holder = SimpleNamespace(completions=FakeCompletions())
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=None))

    def _get_client():
        fake_client.chat.completions = holder.completions
        return fake_client

    monkeypatch.setattr(ai_service, "_get_client", _get_client)
    return holder


@pytest.fixture
def make_task(client, auth_headers):
    def _make(title="Launch portfolio website", description=None, priority="high"):
        r = client.post("/tasks", json={"title": title, "description": description, "priority": priority},
                        headers=auth_headers)
        assert r.status_code == 201, r.text
        return r.json()["data"]
    return _make
