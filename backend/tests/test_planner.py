"""実現プランナーβ (routers/planner.py) のテスト。

ADKエージェントとFirestoreはすべてモック/フェイクに差し替え、実DB・実LLMには
一切接続しない。SSEレスポンスはTestClientが本文をまとめて返すのでフレームを
パースして検証する。
"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_current_user
from routers import planner
from services.quota import consume_chat_quota, consume_deep_research_quota
from tests.conftest import make_user


# --- 純粋関数 -------------------------------------------------------------


class TestSanitizePlanText:
    def test_strips_markdown_headings_and_fences(self):
        out = planner._sanitize_plan_text("# 見出し\n```\ncode\n```\nやりたいこと")
        assert "#" not in out
        assert "```" not in out
        assert "やりたいこと" in out

    def test_keeps_newlines_for_memo(self):
        out = planner._sanitize_plan_text("世界一周\nダイビング")
        assert "\n" in out

    def test_collapses_excessive_blank_lines(self):
        out = planner._sanitize_plan_text("A\n\n\n\nB")
        assert "\n\n\n" not in out

    def test_truncates_to_max_len(self):
        out = planner._sanitize_plan_text("あ" * 1000)
        assert len(out) <= planner._PLAN_MAX_LEN

    def test_empty(self):
        assert planner._sanitize_plan_text("   ") == ""


class TestExtractJson:
    def test_plain_json(self):
        assert planner._extract_json('{"a": 1}') == {"a": 1}

    def test_strips_code_fence(self):
        assert planner._extract_json('```json\n{"a": 1}\n```') == {"a": 1}

    def test_finds_embedded_object(self):
        assert planner._extract_json('前置き {"a": 1} 後置き') == {"a": 1}

    def test_returns_none_on_garbage(self):
        assert planner._extract_json("not json at all") is None

    def test_returns_none_on_empty(self):
        assert planner._extract_json("") is None


# --- ルーター -------------------------------------------------------------


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    """SSE本文を (event, data) のリストにパースする。"""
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


VALID_PLAN_JSON = json.dumps(
    {
        "plan_summary": "世界一周の実現計画",
        "schedule": [
            {"phase": "準備期", "period": "1-3ヶ月目", "milestones": ["貯金", "ビザ調査"]}
        ],
        "costs": [
            {"item": "航空券", "amount": "30〜50万円", "note": "周遊チケット", "timing": "出発2ヶ月前"}
        ],
        "total_cost": "約150万円",
        "tips": [{"title": "閑散期を狙う", "detail": "費用を抑えられる"}],
        "sources": [{"title": "旅行費用の相場", "url": "https://example.com/cost"}],
    },
    ensure_ascii=False,
)


@pytest.fixture
def app(monkeypatch) -> FastAPI:
    app = FastAPI()
    app.include_router(planner.router, prefix="/api/planner")
    # ログインユーザーを固定 & クォータ消費を no-op に
    app.dependency_overrides[get_current_user] = lambda: make_user()
    app.dependency_overrides[consume_chat_quota] = lambda: None
    app.dependency_overrides[consume_deep_research_quota] = lambda: None
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def _mock_stream(final_text: str | None):
    async def _gen(uid, plan_text, plan_id):
        yield {"type": "tool_call", "name": "google_search"}
        if final_text is not None:
            yield {"type": "final", "text": final_text}

    return _gen


class TestGenerate:
    def test_happy_path_saves_and_emits_done(self, client, monkeypatch):
        saved = {}

        async def fake_save(uid, plan_id, plan):
            saved["uid"] = uid
            saved["plan_id"] = plan_id
            saved["plan"] = plan

        monkeypatch.setattr(planner.agent_service, "stream_plan_generation", _mock_stream(VALID_PLAN_JSON))
        monkeypatch.setattr(planner.firestore, "save_life_plan", fake_save)

        res = client.post("/api/planner/generate", json={"plan_text": "世界一周したい"})
        assert res.status_code == 200
        frames = _parse_sse(res.text)
        events = [e for e, _ in frames]
        assert "status" in events
        assert "done" in events

        done = next(d for e, d in frames if e == "done")
        assert done["plan_id"] == saved["plan_id"]
        # 保存された内容に plan_text と plan_id が注入されている
        assert saved["plan"]["plan_text"] == "世界一周したい"
        assert saved["plan"]["total_cost"] == "約150万円"

    def test_empty_plan_text_returns_400(self, client):
        res = client.post("/api/planner/generate", json={"plan_text": "   "})
        assert res.status_code == 400

    def test_non_json_response_emits_error(self, client, monkeypatch):
        monkeypatch.setattr(planner.agent_service, "stream_plan_generation", _mock_stream("ごめんJSONじゃないよ"))
        called = False

        async def fake_save(*a, **k):
            nonlocal called
            called = True

        monkeypatch.setattr(planner.firestore, "save_life_plan", fake_save)

        res = client.post("/api/planner/generate", json={"plan_text": "世界一周したい"})
        frames = _parse_sse(res.text)
        events = [e for e, _ in frames]
        assert "error" in events
        assert "done" not in events
        assert called is False  # 保存は呼ばれない


class TestCrud:
    def test_list(self, client, monkeypatch):
        async def fake_list(uid):
            return [{"id": "p1", "plan_text": "x"}]

        monkeypatch.setattr(planner.firestore, "get_life_plans", fake_list)
        res = client.get("/api/planner")
        assert res.status_code == 200
        assert res.json()[0]["id"] == "p1"

    def test_get_found(self, client, monkeypatch):
        async def fake_get(uid, plan_id):
            return {"id": plan_id, "plan_text": "x"}

        monkeypatch.setattr(planner.firestore, "get_life_plan", fake_get)
        res = client.get("/api/planner/p1")
        assert res.status_code == 200
        assert res.json()["id"] == "p1"

    def test_get_not_found(self, client, monkeypatch):
        async def fake_get(uid, plan_id):
            return None

        monkeypatch.setattr(planner.firestore, "get_life_plan", fake_get)
        assert client.get("/api/planner/p1").status_code == 404

    def test_delete_found(self, client, monkeypatch):
        async def fake_del(uid, plan_id):
            return True

        monkeypatch.setattr(planner.firestore, "delete_life_plan", fake_del)
        assert client.delete("/api/planner/p1").status_code == 204

    def test_delete_not_found(self, client, monkeypatch):
        async def fake_del(uid, plan_id):
            return False

        monkeypatch.setattr(planner.firestore, "delete_life_plan", fake_del)
        assert client.delete("/api/planner/p1").status_code == 404

    def test_invalid_path_id_rejected(self, client):
        # safe_path_id のパターン外（先頭が記号）は 422
        res = client.get("/api/planner/__name__")
        assert res.status_code == 422
