"""貯金プランナーβ (routers/savings.py) のテスト。エージェント/Firestoreはモック。"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_current_user
from routers import savings
from services.quota import consume_chat_quota, consume_deep_research_quota
from tests.conftest import make_user


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        event = "message"
        data = ""
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        if data:
            frames.append((event, json.loads(data)))
    return frames


VALID_SAVINGS_JSON = json.dumps(
    {
        "target_amount": "150万円",
        "summary": "2年6ヶ月で達成する貯金計画",
        "monthly_required": "月5万円",
        "duration": "2年6ヶ月",
        "milestones": [{"label": "6ヶ月後", "target": "30万円", "note": "20%"}],
        "saving_tips": [{"title": "格安SIM", "detail": "乗り換え", "estimated_effect": "月8千円"}],
        "sources": [{"title": "節約術", "url": "https://example.com"}],
    },
    ensure_ascii=False,
)


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(savings.router, prefix="/api/savings")
    app.dependency_overrides[get_current_user] = lambda: make_user()
    app.dependency_overrides[consume_chat_quota] = lambda: None
    app.dependency_overrides[consume_deep_research_quota] = lambda: None
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def _mock_stream(final_text: str | None):
    async def _gen(uid, savings_id, message):
        yield {"type": "tool_call", "name": "google_search"}
        if final_text is not None:
            yield {"type": "final", "text": final_text}

    return _gen


class TestGenerate:
    def test_happy_path(self, client, monkeypatch):
        saved = {}

        async def fake_save(uid, savings_id, plan):
            saved["plan"] = plan
            saved["savings_id"] = savings_id

        monkeypatch.setattr(savings.agent_service, "stream_savings_generation", _mock_stream(VALID_SAVINGS_JSON))
        monkeypatch.setattr(savings.firestore, "save_savings_plan", fake_save)

        res = client.post(
            "/api/savings/generate",
            json={"target_amount": "150万円", "monthly_saving": "5万円", "context": "世界一周"},
        )
        assert res.status_code == 200
        frames = _parse_sse(res.text)
        events = [e for e, _ in frames]
        assert "done" in events
        # 入力が保存に含まれる
        assert saved["plan"]["input"]["target_amount"] == "150万円"
        assert saved["plan"]["monthly_required"] == "月5万円"

    def test_requires_target_amount(self, client):
        res = client.post("/api/savings/generate", json={"target_amount": "  ", "monthly_saving": "5万円"})
        assert res.status_code == 400

    def test_requires_monthly_or_period(self, client):
        res = client.post("/api/savings/generate", json={"target_amount": "150万円"})
        assert res.status_code == 400

    def test_non_json_emits_error(self, client, monkeypatch):
        monkeypatch.setattr(savings.agent_service, "stream_savings_generation", _mock_stream("not json"))

        called = False

        async def fake_save(*a, **k):
            nonlocal called
            called = True

        monkeypatch.setattr(savings.firestore, "save_savings_plan", fake_save)
        res = client.post(
            "/api/savings/generate",
            json={"target_amount": "150万円", "target_period": "2年"},
        )
        frames = _parse_sse(res.text)
        events = [e for e, _ in frames]
        assert "error" in events and "done" not in events
        assert called is False


class TestCrud:
    def test_list(self, client, monkeypatch):
        async def fake_list(uid):
            return [{"id": "s1"}]

        monkeypatch.setattr(savings.firestore, "get_savings_plans", fake_list)
        assert client.get("/api/savings").json()[0]["id"] == "s1"

    def test_get_not_found(self, client, monkeypatch):
        async def fake_get(uid, sid):
            return None

        monkeypatch.setattr(savings.firestore, "get_savings_plan", fake_get)
        assert client.get("/api/savings/s1").status_code == 404

    def test_delete(self, client, monkeypatch):
        async def fake_del(uid, sid):
            return True

        monkeypatch.setattr(savings.firestore, "delete_savings_plan", fake_del)
        assert client.delete("/api/savings/s1").status_code == 204
