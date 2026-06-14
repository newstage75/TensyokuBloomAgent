from __future__ import annotations

from datetime import datetime, timedelta, timezone

from google.cloud.firestore_v1 import AsyncClient
from google.cloud import firestore as firestore_module

from config import settings

_db: AsyncClient | None = None


def _get_db() -> AsyncClient:
    global _db
    if _db is None:
        _db = AsyncClient(
            project=settings.gcp_project_id,
            database=settings.firestore_database,
        )
    return _db

# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


async def get_or_create_user(
    uid: str,
    email: str | None,
    display_name: str | None,
    photo_url: str | None,
) -> dict:
    db = _get_db()
    doc_ref = db.collection("users").document(uid)
    doc = await doc_ref.get()
    now = datetime.now(timezone.utc)

    if doc.exists:
        await doc_ref.update(
            {
                "email": email,
                "display_name": display_name,
                "photo_url": photo_url,
                "updated_at": now,
            }
        )
        data = doc.to_dict()
        data["uid"] = uid
        return data

    user_data = {
        "email": email,
        "display_name": display_name,
        "photo_url": photo_url,
        "created_at": now,
        "updated_at": now,
    }
    await doc_ref.set(user_data)
    return {**user_data, "uid": uid}


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------


async def get_skills(uid: str) -> list[dict]:
    db = _get_db()
    ref = db.collection("users").document(uid).collection("skills")
    skills: list[dict] = []
    async for doc in ref.stream():
        skill = doc.to_dict()
        skill["id"] = doc.id
        skills.append(skill)
    return skills


async def add_skill(
    uid: str,
    name: str,
    level: str,
    embedding: list[float] | None = None,
) -> dict:
    now = datetime.now(timezone.utc)
    skill_data: dict = {
        "name": name,
        "level": level,
        "created_at": now,
    }
    if embedding is not None:
        skill_data["embedding"] = embedding

    db = _get_db()
    doc_ref = db.collection("users").document(uid).collection("skills").document()
    await doc_ref.set(skill_data)
    return {"id": doc_ref.id, **skill_data}


async def delete_skill(uid: str, skill_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection("skills").document(skill_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Chat sessions
# ---------------------------------------------------------------------------


async def get_chat_sessions(uid: str, mode: str | None = None) -> list[dict]:
    db = _get_db()
    ref = db.collection("users").document(uid).collection("chat_sessions")
    if mode:
        query = ref.where("mode", "==", mode).order_by(
            "updated_at", direction=firestore_module.Query.DESCENDING
        ).limit(20)
    else:
        query = ref.order_by(
            "updated_at", direction=firestore_module.Query.DESCENDING
        ).limit(20)
    sessions: list[dict] = []
    async for doc in query.stream():
        session = doc.to_dict()
        session["id"] = doc.id
        sessions.append(session)
    return sessions


async def get_or_create_chat_session(
    uid: str, session_id: str | None = None, mode: str | None = None
) -> tuple[str, list[dict]]:
    """Return ``(session_id, messages)``."""
    db = _get_db()
    if session_id:
        doc_ref = (
            db.collection("users")
            .document(uid)
            .collection("chat_sessions")
            .document(session_id)
        )
        doc = await doc_ref.get()
        if doc.exists:
            data = doc.to_dict()
            return session_id, data.get("messages", [])

    now = datetime.now(timezone.utc)
    doc_ref = (
        db.collection("users").document(uid).collection("chat_sessions").document()
    )
    session_data: dict = {"messages": [], "created_at": now, "updated_at": now}
    if mode:
        session_data["mode"] = mode
    await doc_ref.set(session_data)
    return doc_ref.id, []


async def append_chat_messages(
    uid: str, session_id: str, messages: list[dict]
) -> None:
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("chat_sessions")
        .document(session_id)
    )
    now = datetime.now(timezone.utc)
    await doc_ref.update(
        {
            "messages": firestore_module.ArrayUnion(messages),
            "updated_at": now,
        }
    )


async def set_message_liked(
    uid: str,
    session_id: str,
    message_idx: int,
    liked: bool,
    note_id: str | None = None,
) -> dict | None:
    """メッセージ配列の特定インデックスのメッセージに ``liked`` フラグを立てる。

    note_id を指定すると、メッセージに紐付け（liked=False かつ note_id=None
    でクリア）。Firestoreは配列要素のフィールド更新ができないので、
    ドキュメント全体を読み込み → 配列を書き換え → set で書き戻す。
    """
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("chat_sessions")
        .document(session_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return None
    data = doc.to_dict()
    messages = data.get("messages", [])
    if message_idx < 0 or message_idx >= len(messages):
        return None
    if messages[message_idx].get("role") != "assistant":
        # ユーザー発言にはいいねさせない
        return None
    messages[message_idx]["liked"] = liked
    if liked:
        if note_id:
            messages[message_idx]["note_id"] = note_id
    else:
        messages[message_idx].pop("note_id", None)
    await doc_ref.update(
        {"messages": messages, "updated_at": datetime.now(timezone.utc)}
    )
    return messages[message_idx]


async def get_message_with_question(
    uid: str, session_id: str, message_idx: int
) -> dict | None:
    """AI 応答メッセージと、その直前のユーザー質問を返す。"""
    db = _get_db()
    doc = await (
        db.collection("users")
        .document(uid)
        .collection("chat_sessions")
        .document(session_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict()
    messages = data.get("messages", [])
    if message_idx < 0 or message_idx >= len(messages):
        return None
    m = messages[message_idx]
    if m.get("role") != "assistant":
        return None
    question = ""
    if message_idx > 0 and messages[message_idx - 1].get("role") == "user":
        question = messages[message_idx - 1].get("content", "")
    return {
        "answer": m.get("content", ""),
        "question": question,
        "liked": bool(m.get("liked", False)),
        "note_id": m.get("note_id"),
    }


async def get_liked_qa_pairs(uid: str, mode: str | None = None) -> list[dict]:
    """ユーザーのいいね済み AI 応答 + その直前のユーザー質問をペアで返す。"""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("chat_sessions")
    if mode:
        ref_q = ref.where("mode", "==", mode)
    else:
        ref_q = ref
    pairs: list[dict] = []
    async for doc in ref_q.stream():
        data = doc.to_dict()
        messages = data.get("messages", [])
        for i, m in enumerate(messages):
            if m.get("role") == "assistant" and m.get("liked"):
                question = ""
                if i > 0 and messages[i - 1].get("role") == "user":
                    question = messages[i - 1].get("content", "")
                pairs.append(
                    {
                        "session_id": doc.id,
                        "message_idx": i,
                        "question": question,
                        "answer": m.get("content", ""),
                    }
                )
    return pairs


async def update_chat_session_title(
    uid: str, session_id: str, title: str
) -> bool:
    """Set/clear the user-defined title on a chat session."""
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("chat_sessions")
        .document(session_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.update(
        {"title": title, "updated_at": datetime.now(timezone.utc)}
    )
    return True


async def delete_chat_session(uid: str, session_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("chat_sessions")
        .document(session_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Roadmaps (深掘りエージェントβ)
# ---------------------------------------------------------------------------


async def find_sparring_note_by_source(
    uid: str, session_id: str, message_idx: int
) -> str | None:
    """source_session_id + source_message_idx から既存のノートIDを探す。

    旧データで message に note_id が紐付いていない場合のフォールバック検索。
    """
    db = _get_db()
    ref = db.collection("users").document(uid).collection("sparring_notes")
    q = ref.where("source_session_id", "==", session_id).where(
        "source_message_idx", "==", message_idx
    ).limit(1)
    async for doc in q.stream():
        return doc.id
    return None


async def get_sparring_notes(uid: str) -> list[dict]:
    db = _get_db()
    ref = db.collection("users").document(uid).collection("sparring_notes")
    query = ref.order_by(
        "generated_at", direction=firestore_module.Query.DESCENDING
    )
    items: list[dict] = []
    async for doc in query.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def get_sparring_note(uid: str, note_id: str) -> dict | None:
    db = _get_db()
    doc = (
        await db.collection("users")
        .document(uid)
        .collection("sparring_notes")
        .document(note_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict()
    data["id"] = doc.id
    return data


async def save_sparring_note(uid: str, note: dict) -> str:
    db = _get_db()
    payload = {**note}
    payload.setdefault("generated_at", datetime.now(timezone.utc))
    ref = db.collection("users").document(uid).collection("sparring_notes")
    doc_ref = ref.document()
    await doc_ref.set(payload)
    return doc_ref.id


async def delete_sparring_note(uid: str, note_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("sparring_notes")
        .document(note_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


async def get_roadmaps(uid: str) -> list[dict]:
    """List all saved roadmaps for a user (newest first)."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("roadmaps")
    query = ref.order_by("generated_at", direction=firestore_module.Query.DESCENDING)
    items: list[dict] = []
    async for doc in query.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def get_roadmap(uid: str, goal_id: str) -> dict | None:
    db = _get_db()
    doc = (
        await db.collection("users")
        .document(uid)
        .collection("roadmaps")
        .document(goal_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict()
    data["id"] = doc.id
    return data


async def save_roadmap(uid: str, goal_id: str, roadmap: dict) -> None:
    db = _get_db()
    payload = {**roadmap}
    payload.setdefault("generated_at", datetime.now(timezone.utc))
    await db.collection("users").document(uid).collection("roadmaps").document(
        goal_id
    ).set(payload)


async def delete_roadmap(uid: str, goal_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection("roadmaps").document(goal_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Life Plans (実現プランナーβ)
# ---------------------------------------------------------------------------


async def get_life_plans(uid: str) -> list[dict]:
    """List all saved life plans for a user (newest first)."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("life_plans")
    query = ref.order_by("generated_at", direction=firestore_module.Query.DESCENDING)
    items: list[dict] = []
    async for doc in query.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def get_life_plan(uid: str, plan_id: str) -> dict | None:
    db = _get_db()
    doc = (
        await db.collection("users")
        .document(uid)
        .collection("life_plans")
        .document(plan_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict()
    data["id"] = doc.id
    return data


async def save_life_plan(uid: str, plan_id: str, plan: dict) -> None:
    db = _get_db()
    payload = {**plan}
    payload.setdefault("generated_at", datetime.now(timezone.utc))
    await db.collection("users").document(uid).collection("life_plans").document(
        plan_id
    ).set(payload)


async def delete_life_plan(uid: str, plan_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection("life_plans").document(plan_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Savings Plans (貯金・費用プランナー)
# ---------------------------------------------------------------------------


async def get_savings_plans(uid: str) -> list[dict]:
    db = _get_db()
    ref = db.collection("users").document(uid).collection("savings_plans")
    query = ref.order_by("generated_at", direction=firestore_module.Query.DESCENDING)
    items: list[dict] = []
    async for doc in query.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def get_savings_plan(uid: str, savings_id: str) -> dict | None:
    db = _get_db()
    doc = (
        await db.collection("users")
        .document(uid)
        .collection("savings_plans")
        .document(savings_id)
        .get()
    )
    if not doc.exists:
        return None
    data = doc.to_dict()
    data["id"] = doc.id
    return data


async def save_savings_plan(uid: str, savings_id: str, plan: dict) -> None:
    db = _get_db()
    payload = {**plan}
    payload.setdefault("generated_at", datetime.now(timezone.utc))
    await db.collection("users").document(uid).collection("savings_plans").document(
        savings_id
    ).set(payload)


async def delete_savings_plan(uid: str, savings_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users")
        .document(uid)
        .collection("savings_plans")
        .document(savings_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Plan Tasks (実現プランのスケジュール → アプリ内タスク)
# ---------------------------------------------------------------------------


async def get_plan_tasks(uid: str) -> list[dict]:
    """List all plan tasks for a user (oldest-created first for stable ordering)."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("plan_tasks")
    query = ref.order_by("created_at", direction=firestore_module.Query.ASCENDING)
    items: list[dict] = []
    async for doc in query.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def add_plan_tasks(uid: str, tasks: list[dict]) -> list[dict]:
    """Bulk-create plan tasks. Returns the created docs with ids."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("plan_tasks")
    now = datetime.now(timezone.utc)
    created: list[dict] = []
    for i, task in enumerate(tasks):
        doc_ref = ref.document()
        data = {
            "text": task["text"],
            "phase": task.get("phase"),
            "period": task.get("period"),
            "plan_id": task.get("plan_id"),
            "plan_summary": task.get("plan_summary"),
            "done": False,
            # 同一バッチ内の作成順を保つため秒以下をずらす
            "created_at": now + timedelta(microseconds=i),
        }
        await doc_ref.set(data)
        created.append({"id": doc_ref.id, **data})
    return created


async def set_plan_task_done(uid: str, task_id: str, done: bool) -> dict | None:
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection("plan_tasks").document(task_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return None
    update = {"done": done, "done_at": datetime.now(timezone.utc) if done else None}
    await doc_ref.update(update)
    data = doc.to_dict()
    data.update(update)
    data["id"] = task_id
    return data


async def delete_plan_task(uid: str, task_id: str) -> bool:
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection("plan_tasks").document(task_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Insights
# ---------------------------------------------------------------------------


async def get_insights(uid: str) -> dict | None:
    db = _get_db()
    doc = await db.collection("users").document(uid).collection("insights").document("latest").get()
    return doc.to_dict() if doc.exists else None


async def get_insights_history(uid: str, limit: int = 20) -> list[dict]:
    """Get historical insight snapshots (newest first)."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("insights_history")
    query = ref.order_by("generated_at", direction=firestore_module.Query.DESCENDING).limit(limit)
    entries: list[dict] = []
    async for doc in query.stream():
        entry = doc.to_dict()
        entry["id"] = doc.id
        entries.append(entry)
    return entries


async def save_insights(uid: str, insights: dict) -> None:
    """Save insights to latest AND append to history."""
    db = _get_db()
    # Overwrite latest
    await db.collection("users").document(uid).collection("insights").document("latest").set(insights)
    # Append to history (accumulative)
    history_ref = db.collection("users").document(uid).collection("insights_history")
    await history_ref.document().set(insights)


# ---------------------------------------------------------------------------
# Bucket List / Never List
# ---------------------------------------------------------------------------


async def get_list_items(uid: str, list_name: str) -> list[dict]:
    """Get all items from bucket_list or never_list."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection(list_name)
    items: list[dict] = []
    async for doc in ref.stream():
        item = doc.to_dict()
        item["id"] = doc.id
        items.append(item)
    return items


async def set_list_items(uid: str, list_name: str, items: list[dict]) -> list[dict]:
    """Replace all items in bucket_list or never_list."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection(list_name)

    # Delete existing
    async for doc in ref.stream():
        await doc.reference.delete()

    # Write new
    result: list[dict] = []
    for item in items:
        doc_ref = ref.document(item["id"])
        data = {"text": item["text"], "created_at": datetime.now(timezone.utc)}
        await doc_ref.set(data)
        result.append({"id": item["id"], "text": item["text"]})
    return result


async def add_list_item(uid: str, list_name: str, text: str) -> dict:
    """Add one item to bucket_list or never_list."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection(list_name)
    doc_ref = ref.document()
    data = {"text": text, "created_at": datetime.now(timezone.utc)}
    await doc_ref.set(data)
    return {"id": doc_ref.id, "text": text}


async def delete_list_item(uid: str, list_name: str, item_id: str) -> bool:
    """Delete one item from bucket_list or never_list."""
    db = _get_db()
    doc_ref = (
        db.collection("users").document(uid).collection(list_name).document(item_id)
    )
    doc = await doc_ref.get()
    if not doc.exists:
        return False
    await doc_ref.delete()
    return True


# ---------------------------------------------------------------------------
# Value History
# ---------------------------------------------------------------------------


async def get_value_history(
    uid: str, limit: int = 20, offset: int = 0
) -> tuple[list[dict], int]:
    """Return (entries, total_count) for value_history."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("value_history")

    # Get total count
    total = 0
    async for _ in ref.stream():
        total += 1

    # Get paginated entries
    query = ref.order_by("date", direction=firestore_module.Query.DESCENDING)
    if offset > 0:
        query = query.offset(offset)
    query = query.limit(limit)

    entries: list[dict] = []
    async for doc in query.stream():
        entry = doc.to_dict()
        entry["id"] = doc.id
        entries.append(entry)
    return entries, total


async def add_value_history_entry(uid: str, entry: dict) -> str:
    """Add a value_history entry (called by insight_engine)."""
    db = _get_db()
    ref = db.collection("users").document(uid).collection("value_history")
    doc_ref = ref.document()
    entry["date"] = datetime.now(timezone.utc)
    await doc_ref.set(entry)
    return doc_ref.id


