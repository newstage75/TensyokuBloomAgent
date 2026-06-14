"""やることリスト (routers/tasks.py) のテスト。Firestoreはモックに差し替え。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_current_user
from routers import tasks
from tests.conftest import make_user


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(tasks.router, prefix="/api/tasks")
    app.dependency_overrides[get_current_user] = lambda: make_user()
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


SAMPLE_PLAN = {
    "id": "plan1",
    "plan_summary": "世界一周",
    "plan_text": "世界一周したい",
    "schedule": [
        {"phase": "準備期", "period": "1-3ヶ月", "milestones": ["貯金", "ビザ調査"]},
        {"phase": "実行期", "period": "4-12ヶ月", "milestones": ["出発", ""]},
    ],
}


class TestImport:
    def test_imports_milestones_as_tasks(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return SAMPLE_PLAN

        captured = {}

        async def fake_add(uid, new_tasks):
            captured["tasks"] = new_tasks
            return [{"id": f"t{i}", **t} for i, t in enumerate(new_tasks)]

        monkeypatch.setattr(tasks.firestore, "get_life_plan", fake_get_plan)
        monkeypatch.setattr(tasks.firestore, "add_plan_tasks", fake_add)

        res = client.post("/api/tasks/import", json={"plan_id": "plan1"})
        assert res.status_code == 201
        body = res.json()
        # 空文字のmilestoneは除外され、3件になる
        assert body["count"] == 3
        texts = [t["text"] for t in captured["tasks"]]
        assert texts == ["貯金", "ビザ調査", "出発"]
        # フェーズ情報が引き継がれる
        assert captured["tasks"][0]["phase"] == "準備期"
        assert captured["tasks"][0]["plan_id"] == "plan1"
        assert captured["tasks"][0]["plan_summary"] == "世界一周"

    def test_plan_not_found(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return None

        monkeypatch.setattr(tasks.firestore, "get_life_plan", fake_get_plan)
        res = client.post("/api/tasks/import", json={"plan_id": "nope"})
        assert res.status_code == 404

    def test_plan_with_no_schedule_returns_400(self, client, monkeypatch):
        async def fake_get_plan(uid, plan_id):
            return {"id": "p", "plan_summary": "x", "schedule": []}

        monkeypatch.setattr(tasks.firestore, "get_life_plan", fake_get_plan)
        res = client.post("/api/tasks/import", json={"plan_id": "p"})
        assert res.status_code == 400

    def test_respects_max_import_cap(self, client, monkeypatch):
        big_plan = {
            "id": "p",
            "plan_summary": "x",
            "schedule": [
                {"phase": "f", "period": "p", "milestones": [f"m{i}" for i in range(100)]}
            ],
        }

        async def fake_get_plan(uid, plan_id):
            return big_plan

        async def fake_add(uid, new_tasks):
            return [{"id": f"t{i}", **t} for i, t in enumerate(new_tasks)]

        monkeypatch.setattr(tasks.firestore, "get_life_plan", fake_get_plan)
        monkeypatch.setattr(tasks.firestore, "add_plan_tasks", fake_add)

        res = client.post("/api/tasks/import", json={"plan_id": "p"})
        assert res.json()["count"] == tasks.MAX_IMPORT_TASKS


class TestCrud:
    def test_list(self, client, monkeypatch):
        async def fake_list(uid):
            return [{"id": "t1", "text": "貯金", "done": False}]

        monkeypatch.setattr(tasks.firestore, "get_plan_tasks", fake_list)
        res = client.get("/api/tasks")
        assert res.status_code == 200
        assert res.json()[0]["id"] == "t1"

    def test_update_done(self, client, monkeypatch):
        async def fake_set(uid, task_id, done):
            return {"id": task_id, "done": done}

        monkeypatch.setattr(tasks.firestore, "set_plan_task_done", fake_set)
        res = client.patch("/api/tasks/t1", json={"done": True})
        assert res.status_code == 200
        assert res.json()["done"] is True

    def test_update_not_found(self, client, monkeypatch):
        async def fake_set(uid, task_id, done):
            return None

        monkeypatch.setattr(tasks.firestore, "set_plan_task_done", fake_set)
        assert client.patch("/api/tasks/t1", json={"done": True}).status_code == 404

    def test_delete(self, client, monkeypatch):
        async def fake_del(uid, task_id):
            return True

        monkeypatch.setattr(tasks.firestore, "delete_plan_task", fake_del)
        assert client.delete("/api/tasks/t1").status_code == 204

    def test_delete_not_found(self, client, monkeypatch):
        async def fake_del(uid, task_id):
            return False

        monkeypatch.setattr(tasks.firestore, "delete_plan_task", fake_del)
        assert client.delete("/api/tasks/t1").status_code == 404

    def test_invalid_path_id(self, client):
        assert client.delete("/api/tasks/__bad__").status_code == 422
