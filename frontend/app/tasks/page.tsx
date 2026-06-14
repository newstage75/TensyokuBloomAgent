"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { HiOutlineCheckCircle, HiOutlineTrash, HiOutlineClipboardDocumentList } from "react-icons/hi2";
import { apiFetch } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePublicConfig } from "../lib/config";
import type { PlanTask } from "../types";

type Group = {
  planId: string;
  planSummary: string;
  tasks: PlanTask[];
};

function groupByPlan(tasks: PlanTask[]): Group[] {
  const map = new Map<string, Group>();
  for (const t of tasks) {
    const key = t.plan_id ?? "_";
    if (!map.has(key)) {
      map.set(key, {
        planId: key,
        planSummary: t.plan_summary || "やること",
        tasks: [],
      });
    }
    map.get(key)!.tasks.push(t);
  }
  return [...map.values()];
}

export default function TasksPage() {
  const { user, loading: authLoading } = useAuth();
  const { config } = usePublicConfig();
  const canUse = !!user || !!config?.guest_enabled;

  const [tasks, setTasks] = useState<PlanTask[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (authLoading) return;
    if (!canUse) {
      setLoading(false);
      return;
    }
    apiFetch<PlanTask[]>("/api/tasks")
      .then(setTasks)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [canUse, authLoading]);

  const toggle = async (task: PlanTask) => {
    const next = !task.done;
    setTasks((prev) =>
      prev.map((t) => (t.id === task.id ? { ...t, done: next } : t))
    );
    try {
      await apiFetch(`/api/tasks/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ done: next }),
      });
    } catch {
      // 失敗したら戻す
      setTasks((prev) =>
        prev.map((t) => (t.id === task.id ? { ...t, done: !next } : t))
      );
    }
  };

  const remove = async (task: PlanTask) => {
    if (!confirm("このタスクを削除しますか？")) return;
    const prev = tasks;
    setTasks((p) => p.filter((t) => t.id !== task.id));
    try {
      await apiFetch(`/api/tasks/${task.id}`, { method: "DELETE" });
    } catch {
      setTasks(prev);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-emerald-200 border-t-emerald-600" />
      </div>
    );
  }

  const groups = groupByPlan(tasks);
  const doneCount = tasks.filter((t) => t.done).length;

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-2">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">やることリスト</h1>
        <p className="mt-1 text-sm text-gray-500">
          実現プランのスケジュールから登録したタスクです。チェックして進捗を管理しましょう。
        </p>
      </div>

      {tasks.length === 0 ? (
        <div className="flex flex-col items-center gap-4 rounded-lg border border-dashed border-gray-300 p-10 text-center">
          <HiOutlineClipboardDocumentList className="h-10 w-10 text-gray-300" />
          <p className="text-sm text-gray-500">
            まだタスクがありません。実現プランナーでプランを作り、
            <br />
            「スケジュールを登録」するとここに表示されます。
          </p>
          <Link
            href="/planner"
            className="rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
          >
            実現プランナーへ
          </Link>
        </div>
      ) : (
        <>
          <div className="flex items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm">
            <HiOutlineCheckCircle className="h-5 w-5 text-emerald-600" />
            <span className="font-medium text-emerald-800">
              {doneCount} / {tasks.length} 完了
            </span>
            <div className="ml-auto h-1.5 w-32 overflow-hidden rounded-full bg-emerald-100">
              <div
                className="h-full rounded-full bg-emerald-500 transition-[width]"
                style={{ width: `${tasks.length ? (doneCount / tasks.length) * 100 : 0}%` }}
              />
            </div>
          </div>

          {groups.map((g) => (
            <div key={g.planId} className="rounded-lg border border-gray-200 bg-white">
              <div className="border-b border-gray-100 px-4 py-2.5">
                <p className="truncate text-sm font-semibold text-gray-700">
                  {g.planSummary}
                </p>
              </div>
              <ul>
                {g.tasks.map((t) => (
                  <li
                    key={t.id}
                    className="flex items-start gap-3 border-b border-gray-50 px-4 py-3 last:border-b-0"
                  >
                    <input
                      type="checkbox"
                      checked={t.done}
                      onChange={() => toggle(t)}
                      className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-emerald-600"
                    />
                    <div className="min-w-0 flex-1">
                      <p
                        className={`text-sm ${
                          t.done ? "text-gray-400 line-through" : "text-gray-800"
                        }`}
                      >
                        {t.text}
                      </p>
                      {(t.phase || t.period) && (
                        <p className="mt-0.5 text-[11px] text-gray-400">
                          {[t.phase, t.period].filter(Boolean).join(" ・ ")}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => remove(t)}
                      className="shrink-0 text-gray-300 hover:text-rose-500"
                      aria-label="削除"
                      title="削除"
                    >
                      <HiOutlineTrash className="h-4 w-4" />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
