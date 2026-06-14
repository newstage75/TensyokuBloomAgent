"""実現プランナーβ: やりたいこと→スケジュール・必要費用(金額)の生成

ユーザーがメモした「やりたいこと」を入力に、ADK life_planner エージェントが
Web 検索で費用相場を調べ、実現スケジュールと費用内訳を構造化して返す。
結果は ``users/{uid}/life_plans/{plan_id}`` に保存する。
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.responses import StreamingResponse

from middleware.auth import get_current_user
from middleware.path_validation import safe_path_id
from models.user import UserInfo
from services import agent_service, firestore
from services.quota import consume_chat_quota, consume_deep_research_quota

logger = logging.getLogger(__name__)

PIPELINE_TIMEOUT_SEC = 180

router = APIRouter()


class GeneratePlanRequest(BaseModel):
    plan_text: str
    plan_id: str | None = None  # 既存IDで上書き、未指定なら新規発行


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

# プロンプトインジェクションの足場を潰す。やりたいことは複数行メモを許すため
# 改行は残すが、マークダウン見出し・コードフェンスは除去し、500字に切り詰める。
_PLAN_MAX_LEN = 500
_PLAN_HEADING_RE = re.compile(r"^\s*#+\s*", re.MULTILINE)
_PLAN_FENCE_RE = re.compile(r"`{3,}")


def _sanitize_plan_text(raw: str) -> str:
    """ユーザーの plan_text からプロンプトインジェクションの足場を除去する。"""
    s = (raw or "").strip()
    # 制御文字（改行・タブ以外）を除去
    s = re.sub(r"[^\S\r\n\t]", " ", s)  # 通常スペース類を半角スペースに正規化
    s = _PLAN_HEADING_RE.sub("", s)
    s = _PLAN_FENCE_RE.sub("", s)
    # 3つ以上の連続改行を2つに圧縮
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s[:_PLAN_MAX_LEN].strip()


def _extract_json(text: str) -> dict | None:
    """Pull the first {...} JSON object out of a text blob (model output)."""
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.startswith("json"):
            stripped = stripped[4:]
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        m = _JSON_BLOCK_RE.search(stripped)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None


@router.get("")
async def list_plans(user: UserInfo = Depends(get_current_user)):
    return await firestore.get_life_plans(user.uid)


@router.get("/{plan_id}")
async def get_plan_detail(
    plan_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    plan = await firestore.get_life_plan(user.uid, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


@router.delete("/{plan_id}", status_code=204)
async def delete_plan(
    plan_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    deleted = await firestore.delete_life_plan(user.uid, plan_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Plan not found")
    return None


@router.post(
    "/generate",
    dependencies=[Depends(consume_chat_quota), Depends(consume_deep_research_quota)],
)
async def generate_plan(
    body: GeneratePlanRequest,
    user: UserInfo = Depends(get_current_user),
):
    """SSE: やりたいことを送信 → スケジュール・費用の生成ステップを順次配信。

    最終的に Firestore (`users/{uid}/life_plans/{plan_id}`) に保存し、
    ``done`` イベントで plan_id を返す。
    """
    uid = user.uid
    plan_text = _sanitize_plan_text(body.plan_text or "")
    if not plan_text:
        raise HTTPException(status_code=400, detail="plan_text is required")
    candidate = body.plan_id or uuid.uuid4().hex
    plan_id = re.sub(r"[^A-Za-z0-9_-]", "", candidate)[:60]
    if not plan_id:
        plan_id = uuid.uuid4().hex

    async def event_generator():
        started_at = time.monotonic()

        def elapsed() -> float:
            return round(time.monotonic() - started_at, 1)

        yield _sse(
            "status",
            {
                "phase": "starting",
                "message": "実現プランの作成を開始します",
                "elapsed": 0,
                "total": PIPELINE_TIMEOUT_SEC,
                "plan_id": plan_id,
            },
        )

        final_text = ""
        try:
            async for evt in agent_service.stream_plan_generation(
                uid, plan_text, plan_id
            ):
                if evt.get("type") == "final" and evt.get("text"):
                    final_text = evt["text"]
                yield _sse(
                    "agent",
                    {"agent": "life_planner", **evt, "elapsed": elapsed()},
                )
        except Exception:
            logger.exception("Plan generation failed for user %s", uid)
            yield _sse(
                "error",
                {
                    "message": "実現プランナーでエラーが発生しました",
                    "elapsed": elapsed(),
                },
            )
            return

        plan = _extract_json(final_text)
        if not plan:
            yield _sse(
                "error",
                {
                    "message": "AIの応答がJSONとして解析できませんでした",
                    "elapsed": elapsed(),
                },
            )
            return

        plan["plan_id"] = plan_id
        plan["plan_text"] = plan_text

        try:
            await firestore.save_life_plan(uid, plan_id, plan)
        except Exception:
            logger.exception("Failed to save life plan")
            yield _sse(
                "error",
                {
                    "message": "実現プランの保存に失敗しました",
                    "elapsed": elapsed(),
                },
            )
            return

        yield _sse(
            "done",
            {
                "plan_id": plan_id,
                "elapsed": elapsed(),
                "total": PIPELINE_TIMEOUT_SEC,
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
