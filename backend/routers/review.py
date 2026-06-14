"""計画見直しβ: 実現プラン + やることリストの進捗 → 見直し提案

ADK plan_reviewer エージェントが、プランの内容とタスク完了状況をもとに
「順調か/見直しが必要か」を評価し、調整案と次の一手を提案する。
Web検索は使わない(ユーザー自身のデータへの推論)ため consume_chat_quota のみ。
結果は保存せず、``done`` イベントに含めて返す(その場限りの評価)。
"""

from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.responses import StreamingResponse

from middleware.auth import get_current_user
from models.user import UserInfo
from services import agent_service, firestore
from services.quota import consume_chat_quota

logger = logging.getLogger(__name__)

PIPELINE_TIMEOUT_SEC = 90

router = APIRouter()


class ReviewRequest(BaseModel):
    plan_id: str


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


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
        import re

        m = re.search(r"\{.*\}", stripped, re.DOTALL)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None


def _build_message(plan: dict, tasks: list[dict]) -> str:
    """プランとタスク進捗を、見直しエージェント向けの説明文に整形する。"""
    lines: list[str] = []
    lines.append(f"実現したいこと: {plan.get('plan_text', '')}")
    if plan.get("plan_summary"):
        lines.append(f"プラン要約: {plan['plan_summary']}")
    if plan.get("total_cost"):
        lines.append(f"必要費用の概算: {plan['total_cost']}")

    schedule = plan.get("schedule") or []
    if schedule:
        lines.append("\n# 実現スケジュール")
        for ph in schedule:
            lines.append(f"- {ph.get('phase', '')}({ph.get('period', '')})")

    if tasks:
        done = [t for t in tasks if t.get("done")]
        lines.append(f"\n# やることリストの進捗({len(done)}/{len(tasks)} 完了)")
        for t in tasks:
            mark = "[x]" if t.get("done") else "[ ]"
            phase = f" ({t.get('phase')})" if t.get("phase") else ""
            lines.append(f"{mark} {t.get('text', '')}{phase}")
    else:
        lines.append(
            "\n# やることリストの進捗\nまだタスクが登録されていません(スケジュール未着手)。"
        )

    lines.append(
        "\n以上の進捗を評価し、計画の見直し案と次にやることを提案してください。"
    )
    return "\n".join(lines)


@router.post("/generate", dependencies=[Depends(consume_chat_quota)])
async def generate_review(
    body: ReviewRequest,
    user: UserInfo = Depends(get_current_user),
):
    """SSE: plan_id を送ると、進捗をもとに見直しを生成して done で返す。"""
    uid = user.uid
    plan = await firestore.get_life_plan(uid, body.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    all_tasks = await firestore.get_plan_tasks(uid)
    tasks = [t for t in all_tasks if t.get("plan_id") == body.plan_id]
    message = _build_message(plan, tasks)

    async def event_generator():
        started_at = time.monotonic()

        def elapsed() -> float:
            return round(time.monotonic() - started_at, 1)

        yield _sse(
            "status",
            {
                "phase": "starting",
                "message": "進捗をもとに計画を見直しています",
                "elapsed": 0,
                "total": PIPELINE_TIMEOUT_SEC,
            },
        )

        final_text = ""
        try:
            async for evt in agent_service.stream_plan_review(uid, body.plan_id, message):
                if evt.get("type") == "final" and evt.get("text"):
                    final_text = evt["text"]
                yield _sse(
                    "agent",
                    {"agent": "plan_reviewer", **evt, "elapsed": elapsed()},
                )
        except Exception:
            logger.exception("Plan review failed for user %s", uid)
            yield _sse(
                "error",
                {"message": "計画見直しでエラーが発生しました", "elapsed": elapsed()},
            )
            return

        review = _extract_json(final_text)
        if not review:
            yield _sse(
                "error",
                {"message": "AIの応答がJSONとして解析できませんでした", "elapsed": elapsed()},
            )
            return

        yield _sse(
            "done",
            {
                "plan_id": body.plan_id,
                "review": review,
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
