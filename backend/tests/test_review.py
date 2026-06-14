"""計画見直しβ (routers/review.py) のテスト。エージェント/Firestoreはモック。"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_current_user
from routers import review
from services.quota import consume_chat_quota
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


VALID_REVIEW_JSON = json.dumps(
    {
        "status": "やや遅れ",
        "progress_summary": "8件中3件完了",
        "assessment": "準備期はおおむね順調だが実行期が遅れ気味",
        "adjustments": [{"area": "スケジュール", "suggestion": "1ヶ月後ろ倒し", "reason": "現実的にする"}],
        "next_actions": [{"action": "航空券を調べる", "why": "費用確定のため"}],
        "encouragement": "良いペースです",
    },
    ensure_ascii=False,
)

SAMPLE_PLAN = {
    "id": "plan1",
    "plan_text": "世界一周したい",
    "plan_summary": "世界一周",
    "total_cost": "150万円",
    "schedule": [{"phase": "準備期", "period": "1-3ヶ月", "milestones": ["貯金"]}],
}


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(review.router, prefix="/api/review")
    app.dependency_overrides[get_current_user] = lambda: make_user()
    app.dependency_overrides[consume_chat_quota] = lambda: None
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def _mock_stream(final_text: str | None):
    async def _gen(uid, plan_id, message):
        if final_text is not None:
            yield {"type": "final", "text": final_text}

    return _gen


class TestGenerate:
    def test_happy_path_returns_review_in_done(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return SAMPLE_PLAN

        async def fake_tasks(uid):
            return [
                {"text": "貯金", "plan_id": "plan1", "done": True},
                {"text": "ビザ", "plan_id": "plan1", "done": False},
                {"text": "別プラン", "plan_id": "other", "done": False},
            ]

        monkeypatch.setattr(review.firestore, "get_life_plan", fake_get_plan)
        monkeypatch.setattr(review.firestore, "get_plan_tasks", fake_tasks)
        monkeypatch.setattr(review.agent_service, "stream_plan_review", _mock_stream(VALID_REVIEW_JSON))

        res = client.post("/api/review/generate", json={"plan_id": "plan1"})
        assert res.status_code == 200
        frames = _parse_sse(res.text)
        done = next(d for e, d in frames if e == "done")
        assert done["review"]["status"] == "やや遅れ"
        assert done["plan_id"] == "plan1"

    def test_plan_not_found(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return None

        monkeypatch.setattr(review.firestore, "get_life_plan", fake_get_plan)
        res = client.post("/api/review/generate", json={"plan_id": "nope"})
        assert res.status_code == 404

    def test_non_json_emits_error(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return SAMPLE_PLAN

        async def fake_tasks(uid):
            return []

        monkeypatch.setattr(review.firestore, "get_life_plan", fake_get_plan)
        monkeypatch.setattr(review.firestore, "get_plan_tasks", fake_tasks)
        monkeypatch.setattr(review.agent_service, "stream_plan_review", _mock_stream("oops"))

        res = client.post("/api/review/generate", json={"plan_id": "plan1"})
        frames = _parse_sse(res.text)
        events = [e for e, _ in frames]
        assert "error" in events and "done" not in events


class TestBuildMessage:
    def test_includes_progress_and_filters_tasks(self):
        msg = review._build_message(
            SAMPLE_PLAN,
            [
                {"text": "貯金", "phase": "準備期", "done": True},
                {"text": "ビザ", "phase": "準備期", "done": False},
            ],
        )
        assert "1/2 完了" in msg
        assert "[x] 貯金" in msg
        assert "[ ] ビザ" in msg

    def test_handles_no_tasks(self):
        msg = review._build_message(SAMPLE_PLAN, [])
        assert "まだタスクが登録されていません" in msg
