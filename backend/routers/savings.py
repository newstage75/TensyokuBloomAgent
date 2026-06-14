"""貯金・費用プランナーβ: 目標金額→貯金計画(月額・期間・マイルストーン・節約術)

ADK savings_planner エージェントが、目標金額と月々の貯金額/目標時期から
貯金スケジュールを設計し、節約・収入アップ策を Web 検索で調べて返す。
結果は ``users/{uid}/savings_plans/{savings_id}`` に保存する。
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

_FIELD_MAX_LEN = 120
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class GenerateSavingsRequest(BaseModel):
    target_amount: str
    monthly_saving: str | None = None
    target_period: str | None = None
    context: str | None = None
    savings_id: str | None = None


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _clean(raw: str | None) -> str:
    """1行・記号制御を落として短く整える(プロンプトインジェクション対策)。"""
    s = (raw or "").strip()
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"`{3,}", "", s)
    s = re.sub(r"^\s*#+\s*", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s[:_FIELD_MAX_LEN].strip()


def _extract_json(text: str) -> dict | None:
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


def _build_message(
    target_amount: str,
    monthly_saving: str,
    target_period: str,
    context: str,
) -> str:
    lines = [
        "以下の目標金額に対する貯金計画を、節約・収入アップ策の調査を交えて立ててください。",
        "",
        f"目標金額: {target_amount}",
    ]
    if monthly_saving:
        lines.append(f"毎月貯金できる額: {monthly_saving}")
    if target_period:
        lines.append(f"目標時期: {target_period}")
    if context:
        lines.append(f"何のための費用か: {context}")
    return "\n".join(lines)


@router.get("")
async def list_savings(user: UserInfo = Depends(get_current_user)):
    return await firestore.get_savings_plans(user.uid)


@router.get("/{savings_id}")
async def get_savings_detail(
    savings_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    plan = await firestore.get_savings_plan(user.uid, savings_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Savings plan not found")
    return plan


@router.delete("/{savings_id}", status_code=204)
async def delete_savings(
    savings_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    deleted = await firestore.delete_savings_plan(user.uid, savings_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Savings plan not found")
    return None


@router.post(
    "/generate",
    dependencies=[Depends(consume_chat_quota), Depends(consume_deep_research_quota)],
)
async def generate_savings(
    body: GenerateSavingsRequest,
    user: UserInfo = Depends(get_current_user),
):
    """SSE: 目標金額と条件を送信 → 貯金計画の生成を順次配信し保存する。"""
    uid = user.uid
    target_amount = _clean(body.target_amount)
    if not target_amount:
        raise HTTPException(status_code=400, detail="target_amount is required")
    monthly_saving = _clean(body.monthly_saving)
    target_period = _clean(body.target_period)
    context = _clean(body.context)
    if not monthly_saving and not target_period:
        raise HTTPException(
            status_code=400,
            detail="monthly_saving または target_period のいずれかが必要です",
        )

    candidate = body.savings_id or uuid.uuid4().hex
    savings_id = re.sub(r"[^A-Za-z0-9_-]", "", candidate)[:60] or uuid.uuid4().hex

    message = _build_message(target_amount, monthly_saving, target_period, context)

    async def event_generator():
        started_at = time.monotonic()

        def elapsed() -> float:
            return round(time.monotonic() - started_at, 1)

        yield _sse(
            "status",
            {
                "phase": "starting",
                "message": "貯金計画の作成を開始します",
                "elapsed": 0,
                "total": PIPELINE_TIMEOUT_SEC,
                "savings_id": savings_id,
            },
        )

        final_text = ""
        try:
            async for evt in agent_service.stream_savings_generation(
                uid, savings_id, message
            ):
                if evt.get("type") == "final" and evt.get("text"):
                    final_text = evt["text"]
                yield _sse(
                    "agent",
                    {"agent": "savings_planner", **evt, "elapsed": elapsed()},
                )
        except Exception:
            logger.exception("Savings generation failed for user %s", uid)
            yield _sse(
                "error",
                {"message": "貯金プランナーでエラーが発生しました", "elapsed": elapsed()},
            )
            return

        plan = _extract_json(final_text)
        if not plan:
            yield _sse(
                "error",
                {"message": "AIの応答がJSONとして解析できませんでした", "elapsed": elapsed()},
            )
            return

        plan["savings_id"] = savings_id
        plan["input"] = {
            "target_amount": target_amount,
            "monthly_saving": monthly_saving,
            "target_period": target_period,
            "context": context,
        }

        try:
            await firestore.save_savings_plan(uid, savings_id, plan)
        except Exception:
            logger.exception("Failed to save savings plan")
            yield _sse(
                "error",
                {"message": "貯金プランの保存に失敗しました", "elapsed": elapsed()},
            )
            return

        yield _sse(
            "done",
            {"savings_id": savings_id, "elapsed": elapsed(), "total": PIPELINE_TIMEOUT_SEC},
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
