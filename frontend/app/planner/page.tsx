"use client";

import { useEffect, useRef, useState } from "react";
import {
  HiOutlineSparkles,
  HiOutlineCalendarDays,
  HiOutlineBanknotes,
  HiOutlineLightBulb,
  HiOutlineLink,
  HiOutlineClock,
  HiOutlineTrash,
  HiOutlineCpuChip,
  HiOutlinePlus,
  HiOutlineArrowDownTray,
  HiOutlineDocumentArrowDown,
  HiOutlineClipboardDocumentCheck,
  HiOutlineArrowPath,
} from "react-icons/hi2";
import Link from "next/link";
import { apiFetch, streamPlanGenerate, streamSSE } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePublicConfig } from "../lib/config";
import { printPlanPdf, downloadPlanHtml } from "../lib/planExport";
import type { LifePlan, PlanReview } from "../types";

type SearchSource = { title: string; uri: string };

type ProgressEntry = {
  id: number;
  label: string;
  detail?: string;
  elapsed: number;
  kind: "status" | "tool_call" | "tool_response" | "error" | "sources";
  sources?: SearchSource[];
};

type ApiInsightsResponse =
  | { status: "empty"; message: string }
  | {
      bucket_list: { id: string; text: string }[];
    };

const PIPELINE_TOTAL_SEC = 180;

function extractBucketList(insights: ApiInsightsResponse | null): { id: string; text: string }[] {
  if (!insights || "status" in insights) return [];
  return insights.bucket_list ?? [];
}

export default function PlannerPage() {
  const { user } = useAuth();
  const { config } = usePublicConfig();
  const canUse = !!user || !!config?.guest_enabled;

  const [bucketList, setBucketList] = useState<{ id: string; text: string }[]>([]);
  const [planText, setPlanText] = useState("");

  const [history, setHistory] = useState<LifePlan[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [activePlan, setActivePlan] = useState<LifePlan | null>(null);

  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<ProgressEntry[]>([]);
  const [elapsedSec, setElapsedSec] = useState(0);
  const tickRef = useRef<NodeJS.Timeout | null>(null);
  const progressIdRef = useRef(0);

  useEffect(() => {
    if (!canUse) return;
    apiFetch<ApiInsightsResponse>("/api/insights")
      .then((data) => setBucketList(extractBucketList(data)))
      .catch(() => {});
    apiFetch<LifePlan[]>("/api/planner")
      .then((data) => {
        setHistory(data);
        if (data.length > 0) setActivePlan(data[0]);
      })
      .catch(() => {});
  }, [canUse, user]);

  useEffect(() => {
    return () => {
      if (tickRef.current) clearInterval(tickRef.current);
    };
  }, []);

  const pushProgress = (entry: Omit<ProgressEntry, "id">) => {
    progressIdRef.current += 1;
    setProgress((prev) => [...prev, { id: progressIdRef.current, ...entry }]);
  };

  const appendToMemo = (text: string) => {
    setPlanText((prev) => {
      if (prev.split("\n").some((line) => line.trim() === text.trim())) return prev;
      return prev.trim() ? `${prev.trim()}\n${text}` : text;
    });
  };

  const handleGenerate = async () => {
    const memo = planText.trim();
    if (!memo || generating) return;
    setGenerating(true);
    setError(null);
    setActivePlan(null);
    setProgress([]);
    setElapsedSec(0);
    progressIdRef.current = 0;

    const startedAt = Date.now();
    if (tickRef.current) clearInterval(tickRef.current);
    tickRef.current = setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startedAt) / 1000));
    }, 250);

    let createdPlanId: string | null = null;

    await streamPlanGenerate(
      { plan_text: memo },
      {
        onStatus: (data) => {
          if (data.plan_id) createdPlanId = data.plan_id;
          pushProgress({ label: data.message, elapsed: data.elapsed, kind: "status" });
        },
        onAgent: (data) => {
          if (data.type === "tool_call") {
            pushProgress({
              label: `🔧 ${data.name ?? "ツール"} 呼び出し`,
              elapsed: data.elapsed,
              kind: "tool_call",
            });
          } else if (data.type === "tool_response") {
            pushProgress({
              label: `↩ ${data.name ?? "ツール"} 応答`,
              detail: data.summary,
              elapsed: data.elapsed,
              kind: "tool_response",
            });
          } else if (data.type === "search_sources" && data.sources?.length) {
            pushProgress({
              label: `🔗 検索元 ${data.sources.length}件`,
              elapsed: data.elapsed,
              kind: "sources",
              sources: data.sources,
            });
          } else if (data.type === "error") {
            pushProgress({
              label: `⚠ ${data.agent} エラー`,
              detail: data.message,
              elapsed: data.elapsed,
              kind: "error",
            });
          }
        },
        onDone: async (data) => {
          if (tickRef.current) {
            clearInterval(tickRef.current);
            tickRef.current = null;
          }
          setElapsedSec(Math.floor(data.elapsed));
          createdPlanId = data.plan_id ?? createdPlanId;
          try {
            const list = await apiFetch<LifePlan[]>("/api/planner");
            setHistory(list);
            const fresh = list.find((p) => p.id === createdPlanId) ?? list[0];
            if (fresh) setActivePlan(fresh);
          } catch (err) {
            setError(err instanceof Error ? err.message : "結果取得に失敗しました");
          } finally {
            setGenerating(false);
          }
        },
        onError: (err) => {
          if (tickRef.current) {
            clearInterval(tickRef.current);
            tickRef.current = null;
          }
          setError(err.message);
          setGenerating(false);
        },
      }
    );
  };

  const [importState, setImportState] = useState<"idle" | "importing" | "done">("idle");

  const handleImportSchedule = async () => {
    if (!activePlan || importState === "importing") return;
    setImportState("importing");
    try {
      const res = await apiFetch<{ count: number }>("/api/tasks/import", {
        method: "POST",
        body: JSON.stringify({ plan_id: activePlan.id }),
      });
      setImportState("done");
      alert(`${res.count}件のタスクを「やることリスト」に登録しました`);
    } catch (err) {
      setImportState("idle");
      alert(err instanceof Error ? err.message : "登録に失敗しました");
    }
  };

  const [review, setReview] = useState<PlanReview | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);

  // プランを切り替えたら前の見直し結果はクリア
  useEffect(() => {
    setReview(null);
    setReviewError(null);
  }, [activePlan?.id]);

  const handleReview = async () => {
    if (!activePlan || reviewing) return;
    setReviewing(true);
    setReview(null);
    setReviewError(null);
    await streamSSE(
      "/api/review/generate",
      { plan_id: activePlan.id },
      {
        onDone: (data) => {
          setReview((data.review as PlanReview) ?? null);
          setReviewing(false);
        },
        onError: (err) => {
          setReviewError(err.message);
          setReviewing(false);
        },
      },
      { timeoutMs: 120_000, timeoutMessage: "計画見直しがタイムアウトしました" }
    );
  };

  const handleDeletePlan = async (id: string) => {
    if (!confirm("この実現プランを削除しますか？")) return;
    try {
      await apiFetch(`/api/planner/${id}`, { method: "DELETE" });
      setHistory((prev) => prev.filter((p) => p.id !== id));
      if (activePlan?.id === id) setActivePlan(null);
    } catch (err) {
      console.error(err);
      alert("削除に失敗しました");
    }
  };

  const formatDate = (dateStr?: string) => {
    if (!dateStr) return "";
    const d = new Date(dateStr);
    return d.toLocaleString("ja-JP", {
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">実現プランナーβ</h1>
        <p className="mt-1 text-sm text-gray-500">
          やりたいことをメモすると、AIが実現までのスケジュールと必要な費用（金額）を調べて提案します
        </p>
      </div>

      {canUse && (
        <div className="space-y-4 rounded-lg border border-gray-200 bg-white p-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">
              やりたいこと（メモ）
            </label>
            <textarea
              value={planText}
              onChange={(e) => setPlanText(e.target.value)}
              rows={4}
              placeholder={"例:\n世界一周旅行をしたい\nダイビングのライセンスを取りたい"}
              className="w-full resize-y rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>

          {bucketList.length > 0 && (
            <div>
              <p className="mb-2 text-xs font-medium text-gray-500">
                やりたいことリストから追加
              </p>
              <div className="flex flex-wrap gap-2">
                {bucketList.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => appendToMemo(item.text)}
                    className="flex max-w-full items-center gap-1 truncate rounded-full border border-gray-300 px-3 py-1.5 text-sm text-gray-600 transition-colors hover:border-emerald-400 hover:text-emerald-700"
                  >
                    <HiOutlinePlus className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{item.text}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="flex items-center gap-3">
            <button
              onClick={handleGenerate}
              disabled={generating || !planText.trim()}
              className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              <HiOutlineSparkles className={`h-4 w-4 ${generating ? "animate-pulse" : ""}`} />
              {generating
                ? `作成中…（${elapsedSec}秒/${PIPELINE_TOTAL_SEC}秒）`
                : "プランを作成"}
            </button>
            <button
              type="button"
              onClick={() => setShowHistory(!showHistory)}
              className="flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
            >
              <HiOutlineClock className="h-4 w-4" />
              過去のプラン ({history.length})
            </button>
          </div>
        </div>
      )}

      {generating && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <HiOutlineCpuChip className="h-5 w-5 animate-pulse text-emerald-600" />
              <p className="text-sm font-medium text-emerald-700">エージェントが調査中</p>
            </div>
            <p className="font-mono text-xs text-emerald-600">
              {elapsedSec}秒 / {PIPELINE_TOTAL_SEC}秒
            </p>
          </div>
          <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-emerald-100">
            <div
              className="h-full rounded-full bg-emerald-500 transition-[width] duration-300"
              style={{
                width: `${Math.min(100, (elapsedSec / PIPELINE_TOTAL_SEC) * 100)}%`,
              }}
            />
          </div>
          {progress.length > 0 && (
            <ul className="max-h-48 space-y-1.5 overflow-y-auto rounded-md bg-white/60 p-3 text-xs text-gray-700">
              {progress.slice(-30).map((p) => (
                <li key={p.id} className="flex items-start gap-2">
                  <span className="shrink-0 font-mono text-[10px] text-emerald-400">
                    {p.elapsed.toFixed(1)}s
                  </span>
                  <div className="min-w-0 flex-1">
                    <span
                      className={
                        p.kind === "error"
                          ? "text-red-600"
                          : p.kind === "tool_call"
                          ? "text-emerald-700"
                          : "text-gray-800"
                      }
                    >
                      {p.label}
                    </span>
                    {p.detail && (
                      <p className="truncate text-[11px] text-gray-500">{p.detail}</p>
                    )}
                    {p.sources && (
                      <ul className="mt-1 space-y-0.5">
                        {p.sources.slice(0, 5).map((s, i) => (
                          <li key={i} className="truncate text-[11px]">
                            <a
                              href={s.uri}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-emerald-600 hover:underline"
                            >
                              {s.title || s.uri}
                            </a>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {showHistory && history.length > 0 && (
        <div className="rounded-lg border border-gray-200 bg-white">
          {history.map((p) => (
            <div
              key={p.id}
              className={`flex items-center border-b border-gray-100 last:border-b-0 ${
                p.id === activePlan?.id ? "bg-emerald-50" : ""
              }`}
            >
              <button
                type="button"
                onClick={() => setActivePlan(p)}
                className="flex flex-1 flex-col px-4 py-3 text-left text-sm hover:bg-gray-50"
              >
                <span className="truncate font-medium text-gray-800">
                  {p.plan_summary || p.plan_text}
                </span>
                <span className="mt-0.5 text-[11px] text-gray-400">
                  {formatDate(p.generated_at)}
                </span>
              </button>
              <button
                type="button"
                onClick={() => handleDeletePlan(p.id)}
                className="px-3 py-3 text-gray-400 hover:text-rose-600"
                aria-label="削除"
                title="削除"
              >
                <HiOutlineTrash className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}

      {activePlan && (
        <div id="plan-report" className="space-y-5 rounded-lg border border-gray-200 bg-white p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs font-medium uppercase tracking-wider text-emerald-600">
                やりたいこと
              </p>
              <h2 className="mt-1 whitespace-pre-line text-lg font-bold text-gray-900">
                {activePlan.plan_text}
              </h2>
              {activePlan.plan_summary && (
                <p className="mt-1 text-sm text-gray-500">{activePlan.plan_summary}</p>
              )}
              <p className="mt-2 text-[11px] text-gray-400">
                実現プランナーβ ・ {formatDate(activePlan.generated_at)} 作成
              </p>
            </div>
            <div className="print-hidden flex shrink-0 flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={handleImportSchedule}
                disabled={importState === "importing"}
                className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                <HiOutlineClipboardDocumentCheck className="h-4 w-4" />
                {importState === "importing" ? "登録中…" : "スケジュールを登録"}
              </button>
              <button
                type="button"
                onClick={() => printPlanPdf(activePlan)}
                className="flex items-center gap-1.5 rounded-md border border-emerald-300 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50"
              >
                <HiOutlineArrowDownTray className="h-4 w-4" />
                PDF
              </button>
              <button
                type="button"
                onClick={() => downloadPlanHtml(activePlan)}
                className="flex items-center gap-1.5 rounded-md border border-emerald-300 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50"
              >
                <HiOutlineDocumentArrowDown className="h-4 w-4" />
                HTML
              </button>
              <button
                type="button"
                onClick={handleReview}
                disabled={reviewing}
                className="flex items-center gap-1.5 rounded-md border border-indigo-300 px-3 py-1.5 text-sm font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
              >
                <HiOutlineArrowPath className={`h-4 w-4 ${reviewing ? "animate-spin" : ""}`} />
                {reviewing ? "見直し中…" : "計画を見直す"}
              </button>
              {activePlan.total_cost && (
                <Link
                  href={`/savings?target=${encodeURIComponent(activePlan.total_cost)}`}
                  className="flex items-center gap-1.5 rounded-md border border-emerald-300 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50"
                >
                  <HiOutlineBanknotes className="h-4 w-4" />
                  貯金プラン
                </Link>
              )}
            </div>
          </div>

          {reviewError && (
            <div className="print-hidden rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              {reviewError}
            </div>
          )}

          {review && (
            <div className="print-hidden rounded-lg border border-indigo-200 bg-indigo-50/50 p-4">
              <div className="flex items-center gap-2">
                <HiOutlineArrowPath className="h-5 w-5 text-indigo-600" />
                <h3 className="text-sm font-semibold text-gray-800">計画見直しの結果</h3>
                <span className="rounded-full border border-indigo-300 bg-white px-2 py-0.5 text-xs font-medium text-indigo-700">
                  {review.status}
                </span>
              </div>
              {review.progress_summary && (
                <p className="mt-2 text-xs text-gray-500">{review.progress_summary}</p>
              )}
              <p className="mt-2 text-sm text-gray-700">{review.assessment}</p>

              {review.adjustments && review.adjustments.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs font-semibold text-gray-600">見直し案</p>
                  <ul className="mt-1 space-y-1.5">
                    {review.adjustments.map((a, i) => (
                      <li key={i} className="rounded-md border border-gray-200 bg-white p-2.5 text-sm">
                        <span className="mr-2 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                          {a.area}
                        </span>
                        <span className="text-gray-800">{a.suggestion}</span>
                        <p className="mt-0.5 text-xs text-gray-500">{a.reason}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {review.next_actions && review.next_actions.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs font-semibold text-gray-600">次にやること</p>
                  <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-gray-700">
                    {review.next_actions.map((n, i) => (
                      <li key={i}>
                        {n.action}
                        <span className="text-xs text-gray-400">（{n.why}）</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {review.encouragement && (
                <p className="mt-3 rounded-md bg-white p-2.5 text-sm text-indigo-700">
                  💪 {review.encouragement}
                </p>
              )}
            </div>
          )}

          {activePlan.schedule && activePlan.schedule.length > 0 && (
            <Section
              icon={<HiOutlineCalendarDays className="h-5 w-5 text-sky-600" />}
              title="実現スケジュール"
            >
              <ul className="ml-4 space-y-3 border-l-2 border-emerald-100 pl-4">
                {activePlan.schedule.map((phase, i) => (
                  <li key={i} className="relative">
                    <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full bg-emerald-500" />
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="font-medium text-gray-800">{phase.phase}</span>
                      <span className="text-xs text-gray-400">{phase.period}</span>
                    </div>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-gray-600">
                      {(phase.milestones ?? []).map((m, j) => (
                        <li key={j}>{m}</li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {activePlan.costs && activePlan.costs.length > 0 && (
            <Section
              icon={<HiOutlineBanknotes className="h-5 w-5 text-emerald-600" />}
              title="必要な費用"
            >
              <div className="overflow-hidden rounded-md border border-gray-200">
                <table className="w-full table-fixed text-sm">
                  <colgroup>
                    <col className="w-1/2" />
                    <col className="w-[28%]" />
                    <col className="w-[22%]" />
                  </colgroup>
                  <thead className="bg-gray-50 text-left text-xs text-gray-500">
                    <tr>
                      <th className="px-3 py-2 font-medium">項目</th>
                      <th className="px-3 py-2 text-right font-medium">金額</th>
                      <th className="px-3 py-2 font-medium">時期</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activePlan.costs.map((c, i) => (
                      <tr key={i} className="border-t border-gray-100 align-top">
                        <td className="px-3 py-2">
                          <p className="break-words font-medium text-gray-800">{c.item}</p>
                          {c.note && (
                            <p className="mt-0.5 break-words text-xs text-gray-500">{c.note}</p>
                          )}
                        </td>
                        <td className="break-words px-3 py-2 text-right font-medium text-emerald-700">
                          {c.amount}
                        </td>
                        <td className="break-words px-3 py-2 text-xs text-gray-500">
                          {c.timing ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  {activePlan.total_cost && (
                    <tfoot>
                      <tr className="border-t-2 border-emerald-200 bg-emerald-50">
                        <td className="px-3 py-2 font-semibold text-gray-800">概算合計</td>
                        <td
                          className="break-words px-3 py-2 text-right font-bold text-emerald-700"
                          colSpan={2}
                        >
                          {activePlan.total_cost}
                        </td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </Section>
          )}

          {activePlan.tips && activePlan.tips.length > 0 && (
            <Section
              icon={<HiOutlineLightBulb className="h-5 w-5 text-amber-600" />}
              title="コツ・注意点"
            >
              <ul className="space-y-2">
                {activePlan.tips.map((t, i) => (
                  <li key={i} className="rounded-md border border-gray-200 p-3">
                    <p className="font-medium text-gray-800">{t.title}</p>
                    <p className="mt-1 text-xs text-gray-600">{t.detail}</p>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {activePlan.sources && activePlan.sources.length > 0 && (
            <Section
              icon={<HiOutlineLink className="h-5 w-5 text-slate-500" />}
              title="調査の出典"
            >
              <ul className="space-y-1">
                {activePlan.sources.map((s, i) => (
                  <li key={i} className="truncate text-sm">
                    <a
                      href={s.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-emerald-600 hover:underline"
                    >
                      {s.title || s.url}
                    </a>
                  </li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      )}
    </div>
  );
}

function Section({
  icon,
  title,
  children,
}: {
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-700">
        {icon}
        {title}
      </h3>
      <div className="space-y-3">{children}</div>
    </section>
  );
}
