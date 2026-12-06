"""Aptree 관리비 애드온 Ingress 웹 UI (포트 8099).

기능:
- 고지서 조회 탭: 연도별 12개월 당월부과금 추이(전년 동월 대비), 월별 상세(4대 공과금 + 전체 항목 전월 대비 증감)
- 동기화 · 로그 탭: 최신 고지서 확인, 지정 연월 가져오기, 지정 연도 전체 순차 수집, 실시간 로그 뷰어
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from aiohttp import web

from .const import KST

if TYPE_CHECKING:
    from .main import AptreeAddonService

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Aptree 관리비</title>
<style>
  :root {
    --bg: #0f172a;
    --card: #1e293b;
    --card-2: #263348;
    --border: rgba(148, 163, 184, 0.16);
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --accent-2: #6366f1;
    --ok: #22c55e;
    --warn: #f59e0b;
    --err: #ef4444;
    --up: #fb7185;
    --down: #34d399;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans KR", sans-serif;
    line-height: 1.5;
  }
  .wrap { max-width: 1100px; margin: 0 auto; padding: 18px 16px 48px; }
  header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 18px;
  }
  .title-box h1 { margin: 0; font-size: 1.35rem; display: flex; align-items: center; gap: 8px; }
  .badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600;
    background: rgba(56, 189, 248, 0.14); color: var(--accent);
    border: 1px solid rgba(56, 189, 248, 0.25);
  }
  .badge.ok { background: rgba(34, 197, 94, 0.14); color: var(--ok); border-color: rgba(34, 197, 94, 0.28); }
  .badge.warn { background: rgba(245, 158, 11, 0.14); color: var(--warn); border-color: rgba(245, 158, 11, 0.28); }
  .badge.err { background: rgba(239, 68, 68, 0.14); color: var(--err); border-color: rgba(239, 68, 68, 0.28); }
  .tabs {
    display: flex; gap: 8px; border-bottom: 1px solid var(--border); margin-bottom: 18px;
  }
  .tab-btn {
    background: transparent; border: none; color: var(--muted);
    padding: 10px 16px; font-size: 0.95rem; font-weight: 600; cursor: pointer;
    border-bottom: 2px solid transparent; transition: all 0.15s;
  }
  .tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
  .tab-panel { display: none; }
  .tab-panel.active { display: block; }

  .grid-4 {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 12px; margin-bottom: 16px;
  }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 14px; padding: 16px; margin-bottom: 14px;
  }
  .card h2 { margin: 0 0 12px; font-size: 1.02rem; color: var(--text); }
  .kpi-label { font-size: 0.78rem; color: var(--muted); margin-bottom: 4px; }
  .kpi-val { font-size: 1.35rem; font-weight: 700; }
  .kpi-sub { font-size: 0.8rem; color: var(--muted); margin-top: 3px; }
  .diff-up { color: var(--up); font-weight: 600; }
  .diff-down { color: var(--down); font-weight: 600; }
  .diff-zero { color: var(--muted); }

  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
  .chip {
    background: var(--card-2); border: 1px solid var(--border); color: var(--text);
    padding: 6px 12px; border-radius: 999px; font-size: 0.85rem; cursor: pointer;
    transition: all 0.15s;
  }
  .chip:hover { border-color: var(--accent); }
  .chip.active { background: var(--accent); color: #0f172a; font-weight: 700; border-color: var(--accent); }
  .chip.empty { opacity: 0.42; }

  .chart-wrap {
    display: grid; grid-template-columns: repeat(12, 1fr); gap: 6px;
    align-items: end; height: 185px; padding: 12px 6px 4px;
    background: rgba(15, 23, 42, 0.45); border-radius: 10px;
  }
  .bar-col {
    display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
    height: 100%; cursor: pointer; padding: 2px; border-radius: 6px;
  }
  .bar-col:hover { background: rgba(148, 163, 184, 0.08); }
  .bar-col.selected { background: rgba(56, 189, 248, 0.14); }
  .bars-pair {
    display: flex; align-items: flex-end; gap: 3px; width: 100%; justify-content: center;
    height: 128px;
  }
  .bar {
    width: 11px; border-radius: 4px 4px 0 0; min-height: 2px; transition: height 0.25s;
  }
  .bar.prev { background: rgba(148, 163, 184, 0.45); }
  .bar.cur { background: linear-gradient(180deg, #38bdf8, #6366f1); }
  .bar-val { font-size: 0.67rem; color: var(--muted); margin-bottom: 3px; white-space: nowrap; }
  .bar-lbl { font-size: 0.74rem; color: var(--muted); margin-top: 4px; }
  .legend { display: flex; gap: 14px; font-size: 0.8rem; color: var(--muted); margin-top: 8px; }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; }

  .controls-row {
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px;
  }
  input[type="text"], input[type="month"], select {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 8px 10px; font-size: 0.9rem;
  }
  button.btn {
    background: var(--accent); color: #0f172a; border: none; border-radius: 8px;
    padding: 8px 14px; font-size: 0.88rem; font-weight: 700; cursor: pointer;
    transition: opacity 0.15s;
  }
  button.btn:hover { opacity: 0.9; }
  button.btn:disabled { opacity: 0.45; cursor: not-allowed; }
  button.btn.secondary {
    background: var(--card-2); color: var(--text); border: 1px solid var(--border); font-weight: 600;
  }
  button.btn.warn { background: var(--warn); color: #0f172a; }

  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
  th, td { padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; }
  th { color: var(--muted); font-weight: 600; font-size: 0.8rem; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  tr.highlight { background: rgba(56, 189, 248, 0.08); font-weight: 700; }

  .log-box {
    background: #090e1a; border: 1px solid var(--border); border-radius: 10px;
    padding: 12px; height: 340px; overflow-y: auto;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.8rem; line-height: 1.5;
  }
  .log-line { margin-bottom: 2px; word-break: break-all; }
  .log-time { color: #64748b; margin-right: 6px; }
  .log-INFO { color: #93c5fd; }
  .log-WARNING { color: #fbbf24; }
  .log-ERROR { color: #f87171; }
  .log-DEBUG { color: #94a3b8; }

  .toast {
    position: fixed; right: 18px; bottom: 18px; background: #1e293b; color: var(--text);
    border: 1px solid var(--accent); border-radius: 10px; padding: 10px 14px;
    box-shadow: 0 10px 30px rgba(0,0,0,0.45); display: none; z-index: 999; font-size: 0.88rem;
  }
  .empty-state { text-align: center; color: var(--muted); padding: 30px 10px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="title-box">
      <h1>🏢 Aptree 관리비 <span class="badge" id="verBadge">v1.0.0</span></h1>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      <span class="badge" id="mqttBadge">MQTT 확인 중...</span>
      <span class="badge" id="syncBadge">대기 중</span>
    </div>
  </header>

  <div class="tabs">
    <button class="tab-btn active" data-tab="bills">고지서 조회</button>
    <button class="tab-btn" data-tab="sync">동기화 · 로그</button>
  </div>

  <!-- 탭 1: 고지서 조회 -->
  <section class="tab-panel active" id="tab-bills">
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
        <h2 style="margin:0;">연도별 관리비 추이 (당월부과금)</h2>
        <div class="chips" id="yearChips" style="margin:0;"></div>
      </div>
      <div class="grid-4" id="yearKpis" style="margin-bottom:12px;"></div>
      <div class="chart-wrap" id="yearChart"></div>
      <div class="legend">
        <span><span class="dot" style="background:rgba(148,163,184,0.45)"></span><span id="legendPrev">전년</span></span>
        <span><span class="dot" style="background:#38bdf8"></span><span id="legendCur">선택 연도</span></span>
        <span style="margin-left:auto; font-size:0.78rem;">막대를 클릭하면 해당 월 상세 고지서를 봅니다</span>
      </div>
    </div>

    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
        <h2 style="margin:0;" id="detailTitle">월별 상세 고지서</h2>
        <div class="chips" id="monthChips" style="margin:0;"></div>
      </div>
      <div class="grid-4" id="utilityCards"></div>

      <div class="controls-row" style="margin-top:8px;">
        <input type="text" id="itemSearch" placeholder="항목명 검색 (예: 전기, 청소비)" style="flex:1; min-width:180px;" />
        <label style="font-size:0.85rem; color:var(--muted); display:flex; align-items:center; gap:6px; cursor:pointer;">
          <input type="checkbox" id="hideZero" checked /> 0원 항목 숨기기
        </label>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>항목</th>
              <th class="num">당월 금액</th>
              <th class="num">전월 금액</th>
              <th class="num">전월 대비</th>
            </tr>
          </thead>
          <tbody id="itemsBody">
            <tr><td colspan="4" class="empty-state">보관된 고지서가 없습니다. [동기화 · 로그] 탭에서 조회하세요.</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- 탭 2: 동기화 · 로그 -->
  <section class="tab-panel" id="tab-sync">
    <div class="grid-4" id="statusCards"></div>

    <div class="card">
      <h2>수동 고지서 수집</h2>
      <div class="controls-row">
        <button class="btn" id="btnCheckLatest">최신 고지서 확인</button>
        <button class="btn secondary" id="btnForceLatest">최신 고지서 강제 재조회</button>
      </div>
      <hr style="border:none; border-top:1px solid var(--border); margin:14px 0;" />

      <div class="controls-row">
        <label style="font-size:0.88rem; color:var(--muted); min-width:110px;">지정 연월 조회</label>
        <input type="month" id="inputMonth" />
        <button class="btn" id="btnFetchMonth">가져오기</button>
        <button class="btn secondary" id="btnFetchMonthForce">강제 재조회</button>
      </div>

      <div class="controls-row">
        <label style="font-size:0.88rem; color:var(--muted); min-width:110px;">지정 연도 전체</label>
        <select id="selectYear"></select>
        <button class="btn" id="btnFetchYear">미수집 월만 가져오기</button>
        <button class="btn warn" id="btnFetchYearForce">해당 연도 전체 재조회</button>
      </div>
      <p style="font-size:0.8rem; color:var(--muted); margin:6px 0 0;">
        * 사이트 부하 방지를 위해 각 월 조회 사이에 설정된 지연 시간(기본 5초 + 랜덤 지터)을 두고 순차 조회합니다.<br />
        * 이미 보관된 월은 [미수집 월만 가져오기] 시 자동으로 건너뜁니다.
      </p>
    </div>

    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
        <h2 style="margin:0;">실시간 로그</h2>
        <button class="btn secondary" id="btnRefreshLogs" style="padding:5px 10px; font-size:0.8rem;">새로고침</button>
      </div>
      <div class="log-box" id="logBox"></div>
    </div>
  </section>
</div>

<div class="toast" id="toast"></div>

<script>
const state = {
  status: null,
  selectedYear: null,
  selectedMonth: null,
  currentDetail: null,
  pollTimer: null,
};

function fmtWon(v) {
  if (v === null || v === undefined) return "-";
  return Number(v).toLocaleString("ko-KR") + "원";
}
function fmtShortWon(v) {
  if (v === null || v === undefined) return "";
  return Math.round(v / 10000) + "만";
}
function fmtDiff(v) {
  if (v === null || v === undefined) return '<span class="diff-zero">-</span>';
  if (v > 0) return `<span class="diff-up">+${v.toLocaleString("ko-KR")}원</span>`;
  if (v < 0) return `<span class="diff-down">${v.toLocaleString("ko-KR")}원</span>`;
  return '<span class="diff-zero">0원</span>';
}
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.style.display = "none"; }, 3500);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function initYearControls() {
  const now = new Date();
  const curY = now.getFullYear();
  const curM = String(now.getMonth() + 1).padStart(2, "0");
  const inputMonth = document.getElementById("inputMonth");
  if (!inputMonth.value) inputMonth.value = `${curY}-${curM}`;

  const sel = document.getElementById("selectYear");
  sel.innerHTML = "";
  for (let y = curY; y >= curY - 6; y--) {
    const opt = document.createElement("option");
    opt.value = y;
    opt.textContent = `${y}년`;
    sel.appendChild(opt);
  }
}

async function loadStatus(alsoLoadBills = false) {
  try {
    const s = await api("./api/status");
    state.status = s;
    document.getElementById("verBadge").textContent = "v" + s.version;

    const mqttEl = document.getElementById("mqttBadge");
    mqttEl.textContent = s.mqtt_connected ? "MQTT 연결됨" : "MQTT 미연결";
    mqttEl.className = "badge " + (s.mqtt_connected ? "ok" : "err");

    const syncEl = document.getElementById("syncBadge");
    syncEl.textContent = s.sync_in_progress ? s.sync_status_text : "대기 중";
    syncEl.className = "badge " + (s.sync_in_progress ? "warn" : "ok");

    renderStatusCards(s);
    toggleButtons(s.sync_in_progress);

    if (alsoLoadBills || (!state.selectedYear && s.available_years.length > 0)) {
      renderYearChips(s.available_years);
      if (s.available_years.length > 0) {
        if (!state.selectedYear || !s.available_years.includes(state.selectedYear)) {
          state.selectedYear = s.available_years[0];
        }
        await loadYear(state.selectedYear);
      }
      if (s.latest_month && !state.selectedMonth) {
        state.selectedMonth = s.latest_month;
      }
      if (state.selectedMonth) {
        await loadBillDetail(state.selectedMonth);
      }
    }

    schedulePoll(s.sync_in_progress ? 2500 : 30000);
  } catch (e) {
    console.error(e);
    schedulePoll(15000);
  }
}

function schedulePoll(ms) {
  clearTimeout(state.pollTimer);
  state.pollTimer = setTimeout(async () => {
    const wasSyncing = state.status && state.status.sync_in_progress;
    await loadStatus(false);
    await loadLogs();
    if (wasSyncing && state.status && !state.status.sync_in_progress) {
      await loadStatus(true);
    }
  }, ms);
}

function toggleButtons(disabled) {
  [
    "btnCheckLatest", "btnForceLatest",
    "btnFetchMonth", "btnFetchMonthForce",
    "btnFetchYear", "btnFetchYearForce",
  ].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = disabled;
  });
}

function renderStatusCards(s) {
  const el = document.getElementById("statusCards");
  const latestLbl = s.latest_month ? `${s.latest_month.slice(0,4)}-${s.latest_month.slice(4,6)}` : "없음";
  el.innerHTML = `
    <div class="card" style="margin:0;">
      <div class="kpi-label">최신 보관 고지서</div>
      <div class="kpi-val">${latestLbl}</div>
      <div class="kpi-sub">당월부과금: ${fmtWon(s.latest_total_fee)}</div>
    </div>
    <div class="card" style="margin:0;">
      <div class="kpi-label">영구 보관 현황</div>
      <div class="kpi-val">${s.archived_months_count}개월</div>
      <div class="kpi-sub">연도: ${s.available_years.join(", ") || "-"}</div>
    </div>
    <div class="card" style="margin:0;">
      <div class="kpi-label">마지막 확인</div>
      <div class="kpi-val" style="font-size:1rem;">${s.last_checked_kst || "-"}</div>
      <div class="kpi-sub">갱신: ${s.last_updated_kst || "-"}</div>
    </div>
    <div class="card" style="margin:0;">
      <div class="kpi-label">다음 자동 확인</div>
      <div class="kpi-val" style="font-size:1rem;">${s.next_sync_kst || "-"}</div>
      <div class="kpi-sub">주기: ${s.sync_interval_minutes}분 / 지연: ${s.request_delay_seconds}초</div>
    </div>
  `;
}

function renderYearChips(years) {
  const el = document.getElementById("yearChips");
  if (!years || years.length === 0) {
    el.innerHTML = '<span style="color:var(--muted); font-size:0.85rem;">보관된 연도 없음</span>';
    return;
  }
  el.innerHTML = years.map(y => `
    <button class="chip ${y === state.selectedYear ? "active" : ""}" data-year="${y}">${y}년</button>
  `).join("");
  el.querySelectorAll(".chip").forEach(btn => {
    btn.addEventListener("click", async () => {
      state.selectedYear = Number(btn.dataset.year);
      renderYearChips(years);
      await loadYear(state.selectedYear);
    });
  });
}

async function loadYear(year) {
  const data = await api(`./api/year/${year}`);
  document.getElementById("legendPrev").textContent = `${data.prev_year}년`;
  document.getElementById("legendCur").textContent = `${data.year}년`;

  document.getElementById("yearKpis").innerHTML = `
    <div class="card" style="margin:0; background:var(--card-2);">
      <div class="kpi-label">${data.year}년 누계 (${data.year_count}개월)</div>
      <div class="kpi-val">${fmtWon(data.year_total)}</div>
    </div>
    <div class="card" style="margin:0; background:var(--card-2);">
      <div class="kpi-label">${data.year}년 월 평균</div>
      <div class="kpi-val">${fmtWon(data.year_avg)}</div>
    </div>
    <div class="card" style="margin:0; background:var(--card-2);">
      <div class="kpi-label">${data.prev_year}년 누계 (${data.prev_year_count}개월)</div>
      <div class="kpi-val">${fmtWon(data.prev_year_total)}</div>
    </div>
    <div class="card" style="margin:0; background:var(--card-2);">
      <div class="kpi-label">${data.prev_year}년 월 평균</div>
      <div class="kpi-val">${fmtWon(data.prev_year_avg)}</div>
    </div>
  `;

  let maxFee = 1;
  data.months.forEach(m => {
    if (m.total_fee && m.total_fee > maxFee) maxFee = m.total_fee;
    if (m.prev_year_fee && m.prev_year_fee > maxFee) maxFee = m.prev_year_fee;
  });

  const chart = document.getElementById("yearChart");
  chart.innerHTML = data.months.map(m => {
    const hPrev = m.prev_year_fee ? Math.max(4, Math.round((m.prev_year_fee / maxFee) * 120)) : 0;
    const hCur = m.total_fee ? Math.max(4, Math.round((m.total_fee / maxFee) * 120)) : 0;
    const sel = state.selectedMonth === m.yyyymm ? "selected" : "";
    const title = `${m.yyyymm}: ${fmtWon(m.total_fee)} (전년: ${fmtWon(m.prev_year_fee)})`;
    return `
      <div class="bar-col ${sel}" data-yyyymm="${m.yyyymm}" data-has="${m.has_data}" title="${title}">
        <div class="bar-val">${fmtShortWon(m.total_fee)}</div>
        <div class="bars-pair">
          <div class="bar prev" style="height:${hPrev}px;"></div>
          <div class="bar cur" style="height:${hCur}px;"></div>
        </div>
        <div class="bar-lbl">${m.label}</div>
      </div>
    `;
  }).join("");

  chart.querySelectorAll(".bar-col").forEach(col => {
    col.addEventListener("click", async () => {
      if (col.dataset.has !== "true") {
        showToast(`${col.dataset.yyyymm} 고지서가 아직 보관되어 있지 않습니다.`);
        return;
      }
      state.selectedMonth = col.dataset.yyyymm;
      await loadYear(state.selectedYear);
      await loadBillDetail(state.selectedMonth);
    });
  });

  // 월 선택 칩
  const monthChips = document.getElementById("monthChips");
  monthChips.innerHTML = data.months.map(m => `
    <button class="chip ${m.yyyymm === state.selectedMonth ? "active" : ""} ${m.has_data ? "" : "empty"}"
            data-yyyymm="${m.yyyymm}" data-has="${m.has_data}">${m.label}</button>
  `).join("");
  monthChips.querySelectorAll(".chip").forEach(btn => {
    btn.addEventListener("click", async () => {
      if (btn.dataset.has !== "true") {
        showToast(`${btn.dataset.yyyymm} 고지서가 보관되어 있지 않습니다.`);
        return;
      }
      state.selectedMonth = btn.dataset.yyyymm;
      await loadYear(state.selectedYear);
      await loadBillDetail(state.selectedMonth);
    });
  });
}

async function loadBillDetail(yyyymm) {
  try {
    const d = await api(`./api/bill/${yyyymm}`);
    state.currentDetail = d;
    document.getElementById("detailTitle").innerHTML =
      `${d.month_label} 상세 고지서 &nbsp;<span style="color:var(--accent);">${fmtWon(d.total_fee)}</span> &nbsp;<span style="font-size:0.85rem;">${fmtDiff(d.total_diff)}</span>`;

    document.getElementById("utilityCards").innerHTML = d.utilities.map(u => `
      <div class="card" style="margin:0; background:var(--card-2);">
        <div class="kpi-label">${u.name}</div>
        <div class="kpi-val">${fmtWon(u.fee)}</div>
        <div class="kpi-sub">
          사용량: ${u.value !== null && u.value !== undefined ? u.value + " " + u.unit : "-"}
          · ${fmtDiff(u.diff)}
        </div>
      </div>
    `).join("");

    renderItemsTable();
  } catch (e) {
    console.error(e);
  }
}

function renderItemsTable() {
  const tbody = document.getElementById("itemsBody");
  const d = state.currentDetail;
  if (!d) return;
  const q = document.getElementById("itemSearch").value.trim().toLowerCase();
  const hideZero = document.getElementById("hideZero").checked;

  const rows = d.items.filter(it => {
    if (hideZero && it.fee === 0 && (it.prev_fee === 0 || it.prev_fee === null)) return false;
    if (q && !it.name.toLowerCase().includes(q)) return false;
    return true;
  });

  if (rows.length === 0) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty-state">조건에 맞는 항목이 없습니다.</td></tr>';
    return;
  }

  tbody.innerHTML = rows.map(it => {
    const hi = it.slug === "dangweolbugwageum" ? "highlight" : "";
    return `
      <tr class="${hi}">
        <td>${it.name}</td>
        <td class="num">${fmtWon(it.fee)}</td>
        <td class="num">${fmtWon(it.prev_fee)}</td>
        <td class="num">${fmtDiff(it.diff)}</td>
      </tr>
    `;
  }).join("");
}

async function loadLogs() {
  try {
    const data = await api("./api/logs");
    const box = document.getElementById("logBox");
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    box.innerHTML = data.logs.map(l => `
      <div class="log-line">
        <span class="log-time">${l.time}</span>
        <span class="log-${l.level}">[${l.level}]</span>
        <span>${l.message.replace(/</g, "&lt;")}</span>
      </div>
    `).join("");
    if (atBottom) box.scrollTop = box.scrollHeight;
  } catch (e) {
    console.error(e);
  }
}

async function triggerSync(body, label) {
  try {
    const res = await api("./api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    showToast(res.message || `${label} 요청됨`);
    await loadStatus(false);
    await loadLogs();
  } catch (e) {
    showToast("요청 실패: " + e.message);
  }
}

// 탭 전환
document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "sync") loadLogs();
  });
});

document.getElementById("itemSearch").addEventListener("input", renderItemsTable);
document.getElementById("hideZero").addEventListener("change", renderItemsTable);
document.getElementById("btnRefreshLogs").addEventListener("click", loadLogs);

document.getElementById("btnCheckLatest").addEventListener("click", () =>
  triggerSync({ mode: "latest", force: false }, "최신 고지서 확인")
);
document.getElementById("btnForceLatest").addEventListener("click", () =>
  triggerSync({ mode: "latest", force: true }, "최신 고지서 강제 재조회")
);
document.getElementById("btnFetchMonth").addEventListener("click", () => {
  const v = document.getElementById("inputMonth").value.replace("-", "");
  if (!v) return showToast("연월을 선택하세요.");
  triggerSync({ mode: "month", month: v, force: false }, `${v} 고지서 가져오기`);
});
document.getElementById("btnFetchMonthForce").addEventListener("click", () => {
  const v = document.getElementById("inputMonth").value.replace("-", "");
  if (!v) return showToast("연월을 선택하세요.");
  triggerSync({ mode: "month", month: v, force: true }, `${v} 강제 재조회`);
});
document.getElementById("btnFetchYear").addEventListener("click", () => {
  const y = Number(document.getElementById("selectYear").value);
  triggerSync({ mode: "year", year: y, force: false }, `${y}년 미수집 월 가져오기`);
});
document.getElementById("btnFetchYearForce").addEventListener("click", () => {
  const y = Number(document.getElementById("selectYear").value);
  if (!confirm(`${y}년 전체 월을 강제로 다시 조회하시겠습니까?`)) return;
  triggerSync({ mode: "year", year: y, force: true }, `${y}년 전체 강제 재조회`);
});

initYearControls();
loadStatus(true);
loadLogs();
</script>
</body>
</html>
"""


def create_web_app(service: AptreeAddonService) -> web.Application:
    app = web.Application()

    async def handle_index(request: web.Request) -> web.Response:
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def handle_status(request: web.Request) -> web.Response:
        return web.json_response(service.get_status_payload())

    async def handle_logs(request: web.Request) -> web.Response:
        return web.json_response({"logs": service.log_handler.get_logs()})

    async def handle_year(request: web.Request) -> web.Response:
        raw_year = request.match_info.get("year", "")
        if not raw_year.isdigit():
            return web.json_response({"error": "연도 형식이 올바르지 않습니다."}, status=400)
        year = int(raw_year)
        return web.json_response(service.storage.get_year_summary(year))

    async def handle_bill(request: web.Request) -> web.Response:
        raw_month = re.sub(r"[^\d]", "", request.match_info.get("month", ""))
        if len(raw_month) != 6:
            return web.json_response({"error": "연월 형식은 YYYYMM 이어야 합니다."}, status=400)
        detail = service.storage.get_bill_detail(raw_month)
        if not detail:
            return web.json_response({"error": f"{raw_month} 고지서가 보관되어 있지 않습니다."}, status=404)
        return web.json_response(detail)

    async def handle_sync(request: web.Request) -> web.Response:
        if service.sync_in_progress:
            return web.json_response({"error": "이미 동기화가 진행 중입니다."}, status=409)
        try:
            body: dict[str, Any] = await request.json()
        except Exception:
            body = {}

        mode = str(body.get("mode", "latest"))
        force = bool(body.get("force", False))

        if mode == "latest":
            asyncio.create_task(service.run_sync(mode="latest", force=force))
            return web.json_response({"ok": True, "message": "최신 고지서 확인을 시작했습니다."})

        if mode == "month":
            raw_month = re.sub(r"[^\d]", "", str(body.get("month", "")))
            if len(raw_month) != 6:
                return web.json_response({"error": "연월 형식이 올바르지 않습니다 (YYYY-MM)."}, status=400)
            asyncio.create_task(
                service.run_sync(mode="month", target_month=raw_month, force=force)
            )
            return web.json_response(
                {"ok": True, "message": f"{raw_month} 고지서 수집을 시작했습니다."}
            )

        if mode == "year":
            try:
                year = int(body.get("year", datetime.now(KST).year))
            except (TypeError, ValueError):
                return web.json_response({"error": "연도 값이 올바르지 않습니다."}, status=400)
            asyncio.create_task(
                service.run_sync(mode="year", target_year=year, force=force)
            )
            return web.json_response(
                {"ok": True, "message": f"{year}년 전체 고지서 순차 수집을 시작했습니다."}
            )

        return web.json_response({"error": f"지원하지 않는 모드: {mode}"}, status=400)

    app.router.add_get("/", handle_index)
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/api/logs", handle_logs)
    app.router.add_get("/api/year/{year}", handle_year)
    app.router.add_get("/api/bill/{month}", handle_bill)
    app.router.add_post("/api/sync", handle_sync)

    return app
