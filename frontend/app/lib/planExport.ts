import type { LifePlan } from "../types";

/**
 * 実現プランを「1枚のドキュメント風HTML」として出力するユーティリティ。
 *
 * PDF化は追加ライブラリを使わずブラウザの印刷機能 (window.print) に任せる。
 * 日本語フォントの埋め込み崩れが起きず、ユーザーは印刷ダイアログから
 * 「PDFとして保存」を選べる。
 */

function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDate(dateStr?: string): string {
  if (!dateStr) return "";
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("ja-JP", {
    year: "numeric",
    month: "long",
    day: "numeric",
  });
}

function safeFileName(plan: LifePlan): string {
  const base = (plan.plan_summary || plan.plan_text || "life-plan")
    .replace(/[\\/:*?"<>|\n\r\t]/g, " ")
    .trim()
    .slice(0, 40);
  return base || "life-plan";
}

function renderScheduleHtml(plan: LifePlan): string {
  if (!plan.schedule || plan.schedule.length === 0) return "";
  const phases = plan.schedule
    .map(
      (p) => `
      <div class="phase">
        <div class="phase-head">
          <span class="phase-name">${esc(p.phase)}</span>
          <span class="phase-period">${esc(p.period)}</span>
        </div>
        <ul>${(p.milestones ?? []).map((m) => `<li>${esc(m)}</li>`).join("")}</ul>
      </div>`
    )
    .join("");
  return `<section><h2>実現スケジュール</h2><div class="schedule">${phases}</div></section>`;
}

function renderCostsHtml(plan: LifePlan): string {
  if (!plan.costs || plan.costs.length === 0) return "";
  const rows = plan.costs
    .map(
      (c) => `
      <tr>
        <td><strong>${esc(c.item)}</strong>${c.note ? `<div class="note">${esc(c.note)}</div>` : ""}</td>
        <td class="amount">${esc(c.amount)}</td>
        <td class="timing">${esc(c.timing ?? "—")}</td>
      </tr>`
    )
    .join("");
  const total = plan.total_cost
    ? `<tfoot><tr><td>概算合計</td><td class="amount" colspan="2">${esc(plan.total_cost)}</td></tr></tfoot>`
    : "";
  return `<section><h2>必要な費用</h2>
    <table class="costs">
      <thead><tr><th>項目</th><th class="amount">金額</th><th>時期</th></tr></thead>
      <tbody>${rows}</tbody>
      ${total}
    </table>
  </section>`;
}

function renderTipsHtml(plan: LifePlan): string {
  if (!plan.tips || plan.tips.length === 0) return "";
  const items = plan.tips
    .map(
      (t) => `<li><strong>${esc(t.title)}</strong><div class="note">${esc(t.detail)}</div></li>`
    )
    .join("");
  return `<section><h2>コツ・注意点</h2><ul class="tips">${items}</ul></section>`;
}

function renderSourcesHtml(plan: LifePlan): string {
  if (!plan.sources || plan.sources.length === 0) return "";
  const items = plan.sources
    .map(
      (s) => `<li><a href="${esc(s.url)}">${esc(s.title || s.url)}</a></li>`
    )
    .join("");
  return `<section><h2>調査の出典</h2><ul class="sources">${items}</ul></section>`;
}

export function buildPlanHtml(
  plan: LifePlan,
  opts: { autoPrint?: boolean } = {}
): string {
  const title = esc(plan.plan_summary || "実現プラン");
  const generated = formatDate(plan.generated_at);
  const autoPrintScript = opts.autoPrint
    ? `<script>window.onload=function(){window.print();};</script>`
    : "";

  return `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${title}｜実現プラン</title>
<style>
  :root { --accent: #059669; --accent-soft: #ecfdf5; --ink: #1f2937; --muted: #6b7280; --line: #e5e7eb; }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Noto Sans JP", Meiryo, sans-serif;
    color: var(--ink); line-height: 1.7; margin: 0; background: #f3f4f6;
  }
  .sheet {
    max-width: 760px; margin: 24px auto; background: #fff; padding: 48px 56px;
    box-shadow: 0 1px 4px rgba(0,0,0,.08); border-radius: 8px;
  }
  header { border-bottom: 3px solid var(--accent); padding-bottom: 16px; margin-bottom: 28px; }
  .eyebrow { color: var(--accent); font-size: 12px; font-weight: 700; letter-spacing: .08em; }
  h1 { font-size: 22px; margin: 6px 0 4px; }
  .memo { color: var(--muted); font-size: 13px; white-space: pre-line; margin-top: 8px; }
  .meta { color: var(--muted); font-size: 12px; margin-top: 10px; }
  section { margin: 26px 0; page-break-inside: avoid; }
  h2 {
    font-size: 15px; color: var(--ink); margin: 0 0 12px; padding-left: 10px;
    border-left: 4px solid var(--accent);
  }
  .schedule .phase { margin-bottom: 14px; padding-left: 16px; border-left: 2px solid var(--accent-soft); }
  .phase-head { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
  .phase-name { font-weight: 700; }
  .phase-period { color: var(--muted); font-size: 12px; }
  .schedule ul { margin: 4px 0 0; padding-left: 20px; }
  .schedule li { font-size: 14px; }
  table.costs { width: 100%; border-collapse: collapse; font-size: 14px; table-layout: fixed; }
  table.costs th, table.costs td { padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; word-break: break-word; }
  table.costs th:nth-child(1), table.costs td:nth-child(1) { width: 50%; }
  table.costs th:nth-child(2), table.costs td:nth-child(2) { width: 28%; }
  table.costs th:nth-child(3), table.costs td:nth-child(3) { width: 22%; }
  table.costs thead th { background: #f9fafb; color: var(--muted); font-size: 12px; }
  table.costs .amount { text-align: right; color: var(--accent); font-weight: 700; }
  table.costs .timing { color: var(--muted); font-size: 12px; }
  table.costs .note { color: var(--muted); font-size: 12px; font-weight: 400; margin-top: 2px; }
  table.costs tfoot td { background: var(--accent-soft); font-weight: 700; border-bottom: none; border-top: 2px solid var(--accent); }
  ul.tips { list-style: none; padding: 0; margin: 0; }
  ul.tips li { border: 1px solid var(--line); border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; font-size: 14px; }
  ul.tips .note { color: var(--muted); font-size: 13px; font-weight: 400; margin-top: 2px; }
  ul.sources { padding-left: 18px; font-size: 13px; }
  ul.sources a { color: var(--accent); word-break: break-all; }
  footer { margin-top: 32px; padding-top: 12px; border-top: 1px solid var(--line); color: var(--muted); font-size: 11px; text-align: center; }
  @media print {
    body { background: #fff; }
    .sheet { box-shadow: none; margin: 0; max-width: none; padding: 0; border-radius: 0; }
    a { color: var(--ink); text-decoration: none; }
    @page { margin: 16mm; }
  }
</style>
</head>
<body>
  <div class="sheet">
    <header>
      <div class="eyebrow">CareerBloom ｜ 実現プラン</div>
      <h1>${title}</h1>
      <div class="memo">${esc(plan.plan_text)}</div>
      ${generated ? `<div class="meta">作成日: ${generated}</div>` : ""}
    </header>
    ${renderScheduleHtml(plan)}
    ${renderCostsHtml(plan)}
    ${renderTipsHtml(plan)}
    ${renderSourcesHtml(plan)}
    <footer>このプランはAIが生成した概算です。金額・期間は実際と異なる場合があります。</footer>
  </div>
  ${autoPrintScript}
</body>
</html>`;
}

export function printPlanPdf(plan: LifePlan): void {
  const w = window.open("", "_blank");
  if (!w) {
    alert("ポップアップがブロックされました。許可してから再度お試しください。");
    return;
  }
  w.document.open();
  w.document.write(buildPlanHtml(plan, { autoPrint: true }));
  w.document.close();
}

export function downloadPlanHtml(plan: LifePlan): void {
  const blob = new Blob([buildPlanHtml(plan)], {
    type: "text/html;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${safeFileName(plan)}.html`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
