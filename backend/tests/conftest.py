"""共通フィクスチャ — 実Firestore/Firebaseには一切接続しない。

テスト対象アプリは main.py を import しない(chat router が google-adk に
依存しており、ローカル venv に無いため)。代わりに必要なルーターだけを
組み込んだ FastAPI アプリを作る。
"""

from __future__ import annotations

import sys
import types as _types


def _install_adk_stubs() -> None:
    """google-adk / google-genai はローカルvenvに無い。

    agent_service / planner router の import を通すための最小スタブを
    sys.modules に注入する(テストでは実際のエージェントは呼ばずモックする)。
    """
    if "google.adk.runners" not in sys.modules:
        runners = _types.ModuleType("google.adk.runners")
        runners.Runner = type("Runner", (), {})
        sys.modules["google.adk"] = _types.ModuleType("google.adk")
        sys.modules["google.adk.runners"] = runners

        sessions = _types.ModuleType("google.adk.sessions")
        sessions.InMemorySessionService = type("InMemorySessionService", (), {})
        sys.modules["google.adk.sessions"] = sessions

    if "google.genai" not in sys.modules:
        genai = _types.ModuleType("google.genai")
        genai.types = _types.ModuleType("google.genai.types")
        sys.modules["google.genai"] = genai
        sys.modules["google.genai.types"] = genai.types


_install_adk_stubs()

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import settings
from middleware.auth import get_current_user
from models.user import UserInfo
from routers import admin

ADMIN_UID = "admin-uid-001"
ADMIN_EMAIL = "admin@example.com"


@pytest.fixture(autouse=True)
def clean_admin_settings(monkeypatch):
    """backend/.env の値に依存しないよう、許可リストを毎テスト空にリセット。"""
    monkeypatch.setattr(settings, "admin_emails", "")
    monkeypatch.setattr(settings, "admin_uids", "")


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router, prefix="/api/admin")
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def login_as(app: FastAPI, user: UserInfo) -> None:
    """get_current_user を差し替えて任意のユーザーとしてアクセスさせる。"""
    app.dependency_overrides[get_current_user] = lambda: user


def make_user(
    uid: str = "user-001",
    email: str | None = "user@example.com",
    is_guest: bool = False,
) -> UserInfo:
    return UserInfo(uid=uid, email=email, display_name="テスト", is_guest=is_guest)
