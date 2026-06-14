"""実現プランのスケジュール → アプリ内タスク登録・管理

life_plan の schedule(フェーズ×マイルストーン)を取り込んで
``users/{uid}/plan_tasks`` にチェックリスト化し、進捗を管理する。
AIは使わない純粋なCRUD。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from middleware.auth import get_current_user
from middleware.path_validation import safe_path_id
from models.user import UserInfo
from services import firestore

router = APIRouter()

# 1プランから一度に取り込めるタスク数の上限(暴発防止)
MAX_IMPORT_TASKS = 60


class ImportFromPlanRequest(BaseModel):
    plan_id: str


class UpdateTaskRequest(BaseModel):
    done: bool


@router.get("")
async def list_tasks(user: UserInfo = Depends(get_current_user)):
    return await firestore.get_plan_tasks(user.uid)


@router.post("/import", status_code=201)
async def import_from_plan(
    body: ImportFromPlanRequest,
    user: UserInfo = Depends(get_current_user),
):
    """指定した実現プランの schedule をタスクとして取り込む。"""
    plan = await firestore.get_life_plan(user.uid, body.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    plan_summary = plan.get("plan_summary") or plan.get("plan_text") or ""
    new_tasks: list[dict] = []
    for phase in plan.get("schedule") or []:
        for milestone in phase.get("milestones") or []:
            if not str(milestone).strip():
                continue
            new_tasks.append(
                {
                    "text": str(milestone),
                    "phase": phase.get("phase"),
                    "period": phase.get("period"),
                    "plan_id": body.plan_id,
                    "plan_summary": plan_summary,
                }
            )
            if len(new_tasks) >= MAX_IMPORT_TASKS:
                break
        if len(new_tasks) >= MAX_IMPORT_TASKS:
            break

    if not new_tasks:
        raise HTTPException(
            status_code=400, detail="このプランには取り込めるスケジュールがありません"
        )

    created = await firestore.add_plan_tasks(user.uid, new_tasks)
    return {"created": created, "count": len(created)}


@router.patch("/{task_id}")
async def update_task(
    body: UpdateTaskRequest,
    task_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    updated = await firestore.set_plan_task_done(user.uid, task_id, body.done)
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: str = safe_path_id(),
    user: UserInfo = Depends(get_current_user),
):
    deleted = await firestore.delete_plan_task(user.uid, task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    return None
