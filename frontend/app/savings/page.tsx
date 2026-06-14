"use client";

import { useEffect, useRef, useState } from "react";
import {
  HiOutlineSparkles,
  HiOutlineBanknotes,
  HiOutlineFlag,
  HiOutlineLightBulb,
  HiOutlineLink,
  HiOutlineClock,
  HiOutlineTrash,
  HiOutlineCpuChip,
} from "react-icons/hi2";
import { apiFetch, streamSSE } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePublicConfig } from "../lib/config";
import type { SavingsPlan } from "../types";

const PIPELINE_TOTAL_SEC = 180;

export default function SavingsPage() {
  const { user } = useAuth();
  const { config } = usePublicConfig();
  const canUse = !!user || !!config?.guest_enabled;

  const [targetAmount, setTargetAmount] = useState("");
  const [monthlySaving, setMonthlySaving] = useState("");
  const [targetPeriod, setTargetPeriod] = useState("");
  const [context, setContext] = useState("");

  const [history, setHistory] = useState<SavingsPlan[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [active, setActive] = useState<SavingsPlan | null>(null);

  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const tickRef = useRef<NodeJS.Timeout | null>(null);

  // 実現プランナーから ?target=... で遷移してきたら目標金額をプリフィル
  useEffect(() => {
    if (typeof window === "undefined") return;
    const t = new URLSearchParams(window.location.search).get("target");
    if (t) setTargetAmount(t);
  }, []);

  useEffect(() => {
    if (!canUse) return;
    apiFetch<SavingsPlan[]>("/api/savings")
      .then((data) => {
        setHistory(data);
        if (data.length > 0) setActive(data[0]);
      })
      .catch(() => {});
  }, [canUse, user]);

  useEffect(() => {
    return () => {
      if (tickRef.current) clearInterval(tickRef.current);
    };
  }, []);

  const handleGenerate = async () => {
    if (!targetAmount.trim() || generating) return;
    if (!monthlySaving.trim() && !targetPeriod.trim()) {
      setError("毎月の貯金額か、目標時期のどちらかを入力してください");
      return;
    }
    setGenerating(true);
    setError(null);
    setActive(null);
    setElapsedSec(0);

    const startedAt = Date.now();
    if (tickRef.current) clearInterval(tickRef.current);
    tickRef.current = setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startedAt) / 1000));
    }, 250);

    let createdId: string | null = null;

    await streamSSE(
      "/api/savings/generate",
      {
        target_amount: targetAmount.trim(),
        monthly_saving: monthlySaving.trim() || undefined,
        target_period: targetPeriod.trim() || undefined,
        context: context.trim() || undefined,
      },
      {
        onStatus: (data) => {
          if (typeof data.savings_id === "string") createdId = data.savings_id;
        },
        onDone: async (data) => {
          if (tickRef.current) {
            clearInterval(tickRef.current);
            tickRef.current = null;
          }
          if (typeof data.savings_id === "string") createdId = data.savings_id;
          try {
            const list = await apiFetch<SavingsPlan[]>("/api/savings");
            setHistory(list);
            const fresh = list.find((p) => p.id === createdId) ?? list[0];
            if (fresh) setActive(fresh);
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
      },
      { timeoutMessage: "貯金プランの作成がタイムアウトしました" }
    );
  };

  const handleDelete = async (id: string) => {
    if (!confirm("この貯金プランを削除しますか？")) return;
    try {
      await apiFetch(`/api/savings/${id}`, { method: "DELETE" });
      setHistory((prev) => prev.filter((p) => p.id !== id));
      if (active?.id === id) setActive(null);
    } catch {
      alert("削除に失敗しました");
    }
  };

  const formatDate = (s?: string) =>
    s ? new Date(s).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">貯金プランナーβ</h1>
        <p className="mt-1 text-sm text-gray-500">
          目標金額と「毎月いくら」or「いつまでに」を入れると、貯金スケジュールと節約のコツをAIが提案します
        </p>
      </div>

      {canUse && (
        <div className="space-y-4 rounded-lg border border-gray-200 bg-white p-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">目標金額</label>
            <input
              value={targetAmount}
              onChange={(e) => setTargetAmount(e.target.value)}
              placeholder="例: 150万円"
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-500">毎月貯金できる額</label>
              <input
                value={monthlySaving}
                onChange={(e) => setMonthlySaving(e.target.value)}
                placeholder="例: 5万円"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-500">または 目標時期</label>
              <input
                value={targetPeriod}
                onChange={(e) => setTargetPeriod(e.target.value)}
                placeholder="例: 2年後 / 2027年3月"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-500">何のための費用か（任意）</label>
            <input
              value={context}
              onChange={(e) => setContext(e.target.value)}
              placeholder="例: 世界一周旅行"
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={handleGenerate}
              disabled={generating || !targetAmount.trim()}
              className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              <HiOutlineSparkles className={`h-4 w-4 ${generating ? "animate-pulse" : ""}`} />
              {generating ? `作成中…（${elapsedSec}秒/${PIPELINE_TOTAL_SEC}秒）` : "貯金プランを作成"}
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
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700">
          <HiOutlineCpuChip className="h-5 w-5 animate-pulse" />
          AIが貯金計画を組み立てています…（{elapsedSec}秒 / {PIPELINE_TOTAL_SEC}秒）
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{error}</div>
      )}

      {showHistory && history.length > 0 && (
        <div className="rounded-lg border border-gray-200 bg-white">
          {history.map((p) => (
            <div
              key={p.id}
              className={`flex items-center border-b border-gray-100 last:border-b-0 ${p.id === active?.id ? "bg-emerald-50" : ""}`}
            >
              <button
                type="button"
                onClick={() => setActive(p)}
                className="flex flex-1 flex-col px-4 py-3 text-left text-sm hover:bg-gray-50"
              >
                <span className="truncate font-medium text-gray-800">
                  {p.target_amount}
                  {p.input?.context ? ` ・ ${p.input.context}` : ""}
                </span>
                <span className="mt-0.5 text-[11px] text-gray-400">{formatDate(p.generated_at)}</span>
              </button>
              <button
                type="button"
                onClick={() => handleDelete(p.id)}
                className="px-3 py-3 text-gray-400 hover:text-rose-600"
                aria-label="削除"
              >
                <HiOutlineTrash className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}

      {active && (
        <div className="space-y-5 rounded-lg border border-gray-200 bg-white p-5">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-emerald-600">目標金額</p>
            <h2 className="mt-1 text-xl font-bold text-gray-900">{active.target_amount}</h2>
            {active.summary && <p className="mt-1 text-sm text-gray-500">{active.summary}</p>}
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div className="rounded-lg border border-emerald-100 bg-emerald-50 p-4">
              <div className="flex items-center gap-2 text-emerald-700">
                <HiOutlineBanknotes className="h-5 w-5" />
                <span className="text-sm">毎月の目標</span>
              </div>
              <p className="mt-1 text-xl font-bold text-gray-900">{active.monthly_required ?? "—"}</p>
            </div>
            <div className="rounded-lg border border-sky-100 bg-sky-50 p-4">
              <div className="flex items-center gap-2 text-sky-700">
                <HiOutlineClock className="h-5 w-5" />
                <span className="text-sm">達成までの期間</span>
              </div>
              <p className="mt-1 text-xl font-bold text-gray-900">{active.duration ?? "—"}</p>
            </div>
          </div>

          {active.milestones && active.milestones.length > 0 && (
            <Section icon={<HiOutlineFlag className="h-5 w-5 text-indigo-600" />} title="貯金マイルストーン">
              <ul className="ml-4 space-y-2 border-l-2 border-emerald-100 pl-4">
                {active.milestones.map((m, i) => (
                  <li key={i} className="relative">
                    <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-emerald-500" />
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="text-sm font-medium text-gray-800">{m.label}</span>
                      <span className="text-sm font-semibold text-emerald-700">{m.target}</span>
                    </div>
                    {m.note && <p className="text-xs text-gray-500">{m.note}</p>}
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {active.saving_tips && active.saving_tips.length > 0 && (
            <Section icon={<HiOutlineLightBulb className="h-5 w-5 text-amber-600" />} title="節約・収入アップのコツ">
              <ul className="space-y-2">
                {active.saving_tips.map((t, i) => (
                  <li key={i} className="rounded-md border border-gray-200 p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-gray-800">{t.title}</span>
                      {t.estimated_effect && (
                        <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] text-emerald-700">
                          {t.estimated_effect}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-gray-600">{t.detail}</p>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {active.sources && active.sources.length > 0 && (
            <Section icon={<HiOutlineLink className="h-5 w-5 text-slate-500" />} title="出典">
              <ul className="space-y-1">
                {active.sources.map((s, i) => (
                  <li key={i} className="truncate text-sm">
                    <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-emerald-600 hover:underline">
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

function Section({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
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
