/**
 * TI Studio Pro — Executive Audit Analytics Dashboard
 * Interactive offline canvas chart engine, forensic distribution, and drilldown inspection.
 */

let cachedAnalyticsData = null;
let currentAnalyticsTab = "macro";
let activeDrilldownDimension = null;
let activeDrilldownValue = null;

// Hit-testing registries for clickable canvas charts
let _chartClickBounds = {
  monthly: [],
  majorHead: [],
  beneficiary: [],
  threshold: [],
  ddo: [],
  billType: []
};

function openAnalyticsModal() {
  var pStepper = document.getElementById('payroll-stepper');
  var topTitle = document.getElementById('topbar-title');
  var isPayroll = (pStepper && pStepper.style.display !== 'none') || (topTitle && topTitle.textContent === 'PayRoll Analyser');

  if (isPayroll) {
    if (typeof navigatePayroll === 'function') {
      navigatePayroll('analysis');
    }
    if (typeof renderPayrollDashboard === 'function') {
      renderPayrollDashboard();
    }
    return;
  }

  const modal = document.getElementById("analyticsModal");
  if (!modal) return;
  modal.style.display = "flex";

  const loader = document.getElementById("analyticsLoadingOverlay");

  if (cachedAnalyticsData) {
    if (loader) loader.style.display = "none";
    renderAnalytics(cachedAnalyticsData);
    return;
  }

  if (loader) {
    loader.style.display = "flex";
    const statusEl = document.getElementById("analyticsLoadingStatus");
    if (statusEl) statusEl.textContent = "Aggregating expenditure records across all heads...";
  }

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_analytics_summary === "function") {
    window.pywebview.api.get_analytics_summary()
      .then(res => {
        if (!res || res.error) {
          if (loader) loader.style.display = "none";
          showToast("Analytics Error: " + (res ? res.error : "No data returned"), "error");
          return;
        }
        cachedAnalyticsData = res;
        renderAnalytics(res);
      })
      .catch(err => {
        if (loader) loader.style.display = "none";
        showToast("API Communication Error: " + err, "error");
      });
  } else {
    if (loader) loader.style.display = "none";
    showToast("Backend bridge not active. Please restart application.", "error");
  }
}

function renderAnalytics(data) {
  const loader = document.getElementById("analyticsLoadingOverlay");
  if (loader) loader.style.display = "none";

  // Populate KPI Strip
  if (data.kpis) {
    const elDisbursed = document.getElementById("kpiTotalDisbursed");
    if (elDisbursed) elDisbursed.textContent = "₹" + (data.kpis.total_disbursed_formatted || "0.00");
    const elTxns = document.getElementById("kpiTransactions");
    if (elTxns) elTxns.textContent = (data.kpis.total_transactions || "0") + " total records";
    const elAccs = document.getElementById("kpiUniqueAccounts");
    if (elAccs) elAccs.textContent = data.kpis.unique_accounts || "0";
    const elVchs = document.getElementById("kpiUniqueVouchers");
    if (elVchs) elVchs.textContent = (data.kpis.unique_vouchers || "0") + " distinct vouchers";
  }

  if (data.benford_analysis) {
    const elScore = document.getElementById("kpiBenfordScore");
    if (elScore) elScore.textContent = "MAD " + (data.benford_analysis.mad_score || "0.00");
    const elRating = document.getElementById("kpiBenfordRating");
    if (elRating) elRating.textContent = "Status: " + (data.benford_analysis.compliance_rating || "Evaluating");
  }

  let maxMonth = "", maxMonthAmt = -1;
  if (data.monthly_trend) {
    data.monthly_trend.forEach(item => {
      if (item.amount > maxMonthAmt) {
        maxMonthAmt = item.amount;
        maxMonth = item.month_label;
      }
    });
    const elPeak = document.getElementById("kpiPeakMonth");
    if (elPeak) elPeak.textContent = maxMonth + " (₹" + (maxMonthAmt / 10000000).toFixed(1) + " Cr)";
  }

  setTimeout(() => renderActiveTabCharts(data), 40);
}

function closeAnalyticsModal() {
  const modal = document.getElementById("analyticsModal");
  if (modal) modal.style.display = "none";
}

function switchAnalyticsTab(tabId) {
  currentAnalyticsTab = tabId;
  const tabMacro = document.getElementById("tabContentMacro");
  const tabDDO = document.getElementById("tabContentDDO");
  const tabBillType = document.getElementById("tabContentBillType");
  const tabForensic = document.getElementById("tabContentForensic");

  const btnMacro = document.getElementById("tabBtnMacro");
  const btnDDO = document.getElementById("tabBtnDDO");
  const btnBillType = document.getElementById("tabBtnBillType");
  const btnForensic = document.getElementById("tabBtnForensic");

  const tabs = [
    { id: "macro", el: tabMacro, btn: btnMacro, display: "grid" },
    { id: "ddo", el: tabDDO, btn: btnDDO, display: "grid" },
    { id: "bill_type", el: tabBillType, btn: btnBillType, display: "grid" },
    { id: "forensic", el: tabForensic, btn: btnForensic, display: "grid" }
  ];

  tabs.forEach(t => {
    if (t.el) t.el.style.display = (t.id === tabId) ? t.display : "none";
    if (t.btn) {
      if (t.id === tabId) {
        t.btn.style.background = "var(--accent)";
        t.btn.style.color = "var(--on-accent, #ffffff)";
      } else {
        t.btn.style.background = "transparent";
        t.btn.style.color = "var(--text-secondary)";
      }
    }
  });

  if (cachedAnalyticsData) {
    setTimeout(() => renderActiveTabCharts(cachedAnalyticsData), 30);
  }
}

function renderActiveTabCharts(data) {
  if (currentAnalyticsTab === "macro") {
    renderMonthlyChart(data.monthly_trend || []);
    renderMajorHeadChart(data.major_heads || []);
    renderBeneficiaryChart(data.top_accounts || []);
    if (data.benford_analysis) renderBenfordChart(data.benford_analysis.distribution || []);
  } else if (currentAnalyticsTab === "ddo") {
    renderDdoTable(data.high_risk_ddos || data.top_ddos || []);
    renderDdoLeagueChart(data.top_ddos || data.high_risk_ddos || []);
  } else if (currentAnalyticsTab === "bill_type") {
    renderBillTypeTable(data.high_risk_bill_types || []);
    renderBillTypeChart(data.high_risk_bill_types || []);
  } else if (currentAnalyticsTab === "forensic") {
    renderThresholdClumpingChart(data.threshold_clumping || []);
    renderThresholdTable(data.threshold_clumping || []);
  }
}

// ── Setup Canvas: Measures parent container to prevent zoom loops ──────────
function setupCanvas(canvas) {
  const container = canvas.parentElement;
  if (!container) return { ctx: null, w: 0, h: 0 };

  const rect = container.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.floor(rect.width);
  const h = Math.floor(rect.height);
  if (w <= 0 || h <= 0) return { ctx: null, w: 0, h: 0 };

  canvas.width = Math.floor(w * dpr);
  canvas.height = Math.floor(h * dpr);

  const ctx = canvas.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  return { ctx, w, h };
}

// ── Theme-aware palette ───────────────────────────────────────────────────
// Canvas charts cannot use CSS variables directly, so resolve the active
// theme's computed values once per render.
function _adThemeVar(name, fallback) {
  try {
    var v = getComputedStyle(document.body).getPropertyValue(name);
    if (v && v.trim()) return v.trim();
  } catch (e) {}
  return fallback;
}

function _adPalette() {
  var accent = _adThemeVar("--accent", "#3b82f6");
  return {
    grid: _adThemeVar("--chart-grid", "rgba(148, 163, 184, 0.14)"),
    tick: _adThemeVar("--chart-tick", "#94a3b8"),
    primary: _adThemeVar("--text-primary", "#f8fafc"),
    secondary: _adThemeVar("--text-secondary", "#cbd5e1"),
    accent: accent,
    accentSoft: _adThemeVar("--accent-glow", "rgba(37, 99, 235, 0.15)"),
    series1: _adThemeVar("--chart-series-1", accent),
    series2: _adThemeVar("--chart-series-2", "#8b5cf6"),
    success: _adThemeVar("--success", "#10b981"),
    warning: _adThemeVar("--warning", "#f59e0b"),
    danger: _adThemeVar("--danger", "#ef4444")
  };
}

function _adRiskClass(level) {
  if (level === "CRITICAL") return "critical";
  if (level === "HIGH") return "high";
  return "normal";
}

// ── Chart 1: Monthly Timeline (Clickable) ─────────────────────────────────
function renderMonthlyChart(trend) {
  const canvas = document.getElementById("monthlyTrendChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.monthly = [];
  const pal = _adPalette();
  const padLeft = 65, padRight = 25, padTop = 25, padBottom = 30;
  const chartW = w - padLeft - padRight;
  const chartH = h - padTop - padBottom;
  const maxVal = Math.max(...trend.map(t => t.amount_cr), 1.0) * 1.15;
  const barWidth = Math.max(Math.floor(chartW / trend.length) - 8, 8);

  ctx.strokeStyle = pal.grid;
  ctx.lineWidth = 1;
  ctx.font = "11px sans-serif";
  ctx.fillStyle = pal.tick;
  ctx.textAlign = "right";

  for (let i = 0; i <= 4; i++) {
    const y = padTop + chartH - (chartH * (i / 4));
    ctx.beginPath();
    ctx.moveTo(padLeft, y);
    ctx.lineTo(w - padRight, y);
    ctx.stroke();
    ctx.fillText((maxVal * (i / 4)).toFixed(0) + " Cr", padLeft - 8, y + 4);
  }

  trend.forEach((item, idx) => {
    const x = padLeft + (idx * (chartW / trend.length)) + 4;
    const barH = (item.amount_cr / maxVal) * chartH;
    const y = padTop + chartH - barH;

    ctx.fillStyle = (item.month_code === "03") ? pal.danger : pal.series1;
    ctx.fillRect(x, y, barWidth, barH);

    ctx.fillStyle = pal.secondary;
    ctx.textAlign = "center";
    ctx.fillText(item.month_label, x + (barWidth / 2), h - 10);

    _chartClickBounds.monthly.push({
      x: x, y: y, w: barWidth, h: barH,
      data: item
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.monthly.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit) openAnalyticsDrilldown("month", hit.data.month_code, hit.data.month_label + " (" + hit.data.amount_inr + ")");
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Chart 2: Major Heads (Clickable) ──────────────────────────────────────
function renderMajorHeadChart(heads) {
  const canvas = document.getElementById("majorHeadChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.majorHead = [];
  const pal = _adPalette();
  const padLeft = 65, padRight = 120, padTop = 15, padBottom = 15;
  const chartW = w - padLeft - padRight;
  const rowCount = Math.max(heads.length, 1);
  const rowHeight = (h - padTop - padBottom) / rowCount;
  const maxVal = Math.max(...heads.map(m => m.amount_cr), 1.0);

  heads.forEach((item, idx) => {
    const y = padTop + (idx * rowHeight);
    const barW = (item.amount_cr / maxVal) * chartW;

    ctx.fillStyle = pal.tick;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(item.major_head, padLeft - 10, y + (rowHeight / 2) + 4);

    ctx.fillStyle = pal.series2;
    ctx.fillRect(padLeft, y + 4, barW, rowHeight - 8);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "left";
    ctx.fillText(item.amount_cr.toFixed(1) + " Cr", padLeft + barW + 8, y + (rowHeight / 2) + 4);

    _chartClickBounds.majorHead.push({
      x: padLeft, y: y + 4, w: barW, h: rowHeight - 8,
      data: item
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.majorHead.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit && hit.data.major_head !== "Other Heads") {
        openAnalyticsDrilldown("major_head", hit.data.major_head, `Major Head ${hit.data.major_head} (${hit.data.description})`);
      }
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Chart 3: Top Beneficiaries (Clickable) ────────────────────────────────
function renderBeneficiaryChart(accounts) {
  const canvas = document.getElementById("beneficiaryChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.beneficiary = [];
  const pal = _adPalette();
  const padLeft = 210, padRight = 110, padTop = 12, padBottom = 12;
  const chartW = w - padLeft - padRight;
  const rowCount = Math.max(accounts.length, 1);
  const rowHeight = (h - padTop - padBottom) / rowCount;
  const maxVal = Math.max(...accounts.map(a => a.total_disbursed_cr), 1.0);

  accounts.forEach((acc, idx) => {
    const y = padTop + (idx * rowHeight);
    const barW = (acc.total_disbursed_cr / maxVal) * chartW;

    ctx.fillStyle = pal.tick;
    ctx.font = "10px sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(acc.display_label, padLeft - 10, y + (rowHeight / 2) + 3);

    ctx.fillStyle = acc.distinct_beneficiaries > 2 ? pal.warning : pal.accent;
    ctx.fillRect(padLeft, y + 3, barW, rowHeight - 6);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "left";
    ctx.fillText("₹" + acc.total_disbursed_cr.toFixed(1) + " Cr", padLeft + barW + 8, y + (rowHeight / 2) + 3);

    _chartClickBounds.beneficiary.push({
      x: padLeft, y: y + 3, w: barW, h: rowHeight - 6,
      data: acc
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.beneficiary.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit) {
        if (typeof openOmniSearch === "function") {
          openOmniSearch(hit.data.account_number);
        } else {
          openAnalyticsDrilldown("account", hit.data.account_number, `Account: ${hit.data.account_number} (${hit.data.full_name})`);
        }
      }
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Chart 4: Benford's Law ────────────────────────────────────────────────
function renderBenfordChart(dist) {
  const canvas = document.getElementById("benfordChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  const pal = _adPalette();
  const padLeft = 45, padRight = 20, padTop = 20, padBottom = 30;
  const chartW = w - padLeft - padRight;
  const chartH = h - padTop - padBottom;
  const maxPct = 35.0;
  const colW = chartW / 9;

  ctx.strokeStyle = pal.grid;
  ctx.lineWidth = 1;
  ctx.font = "10px sans-serif";
  ctx.fillStyle = pal.tick;
  ctx.textAlign = "right";

  for (let p = 0; p <= 30; p += 10) {
    const y = padTop + chartH - (chartH * (p / maxPct));
    ctx.beginPath();
    ctx.moveTo(padLeft, y);
    ctx.lineTo(w - padRight, y);
    ctx.stroke();
    ctx.fillText(p + "%", padLeft - 6, y + 3);
  }

  dist.forEach((item, idx) => {
    const x = padLeft + (idx * colW) + 6;
    const barW = colW - 12;
    const barH = (item.observed_percent / maxPct) * chartH;
    const y = padTop + chartH - barH;

    ctx.fillStyle = Math.abs(item.deviation) > 3.0 ? pal.danger : pal.accent;
    ctx.fillRect(x, y, barW, barH);

    ctx.fillStyle = pal.secondary;
    ctx.textAlign = "center";
    ctx.fillText(item.digit, x + (barW / 2), h - 10);
  });

  ctx.strokeStyle = pal.warning;
  ctx.lineWidth = 2;
  ctx.beginPath();
  dist.forEach((item, idx) => {
    const x = padLeft + (idx * colW) + (colW / 2);
    const y = padTop + chartH - ((item.expected_percent / maxPct) * chartH);
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  ctx.font = "10px sans-serif";
  ctx.fillStyle = pal.accent;
  ctx.fillText("Observed", w - 120, padTop);
  ctx.fillStyle = pal.warning;
  ctx.fillText("Expected", w - 50, padTop);
}

// ── Chart 5: Threshold Clumping (Clickable) ───────────────────────────────
function renderThresholdClumpingChart(bands) {
  const canvas = document.getElementById("thresholdClumpingChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.threshold = [];
  const pal = _adPalette();
  const padLeft = 190, padRight = 130, padTop = 20, padBottom = 20;
  const chartW = w - padLeft - padRight;
  const rowCount = Math.max(bands.length, 1);
  const rowHeight = (h - padTop - padBottom) / rowCount;
  const maxVal = Math.max(...bands.map(b => b.total_cr), 1.0);

  bands.forEach((item, idx) => {
    const y = padTop + (idx * rowHeight);
    const barW = (item.total_cr / maxVal) * chartW;

    ctx.fillStyle = pal.tick;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(item.band, padLeft - 10, y + (rowHeight / 2) + 4);

    ctx.fillStyle = pal.warning;
    ctx.fillRect(padLeft, y + 4, barW, rowHeight - 8);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "left";
    ctx.fillText(`₹${item.total_cr.toFixed(1)} Cr (${item.count.toLocaleString()} bills)`, padLeft + barW + 8, y + (rowHeight / 2) + 4);

    _chartClickBounds.threshold.push({
      x: padLeft, y: y + 4, w: barW, h: rowHeight - 8,
      data: item
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.threshold.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit) openAnalyticsDrilldown("threshold", hit.data.band, hit.data.band);
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Chart 6: Top DDO League (Clickable) ───────────────────────────────────
function renderDdoLeagueChart(ddos) {
  const canvas = document.getElementById("ddoLeagueChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.ddo = [];
  const pal = _adPalette();
  const padLeft = 140, padRight = 110, padTop = 20, padBottom = 20;
  const chartW = w - padLeft - padRight;
  const rowCount = Math.max(ddos.length, 1);
  const rowHeight = (h - padTop - padBottom) / rowCount;
  const maxVal = Math.max(...ddos.map(d => d.total_cr), 1.0);

  ddos.forEach((d, idx) => {
    const y = padTop + (idx * rowHeight);
    const barW = (d.total_cr / maxVal) * chartW;

    ctx.fillStyle = pal.tick;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(d.ddo, padLeft - 10, y + (rowHeight / 2) + 4);

    ctx.fillStyle = (d.risk_level === "CRITICAL") ? pal.danger : pal.success;
    ctx.fillRect(padLeft, y + 4, barW, rowHeight - 8);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "left";
    ctx.fillText(`₹${d.total_cr.toFixed(1)} Cr`, padLeft + barW + 8, y + (rowHeight / 2) + 4);

    _chartClickBounds.ddo.push({
      x: padLeft, y: y + 4, w: barW, h: rowHeight - 8,
      data: d
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.ddo.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit) openAnalyticsDrilldown("ddo", hit.data.ddo_code || hit.data.ddo, `DDO: ${hit.data.ddo}`);
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Chart 7: Bill Types Distribution (Clickable) ──────────────────────────
function renderBillTypeChart(bts) {
  const canvas = document.getElementById("billTypeChart");
  if (!canvas) return;
  const { ctx, w, h } = setupCanvas(canvas);
  if (!ctx) return;

  _chartClickBounds.billType = [];
  const pal = _adPalette();
  const padLeft = 140, padRight = 110, padTop = 20, padBottom = 20;
  const chartW = w - padLeft - padRight;
  const rowCount = Math.max(bts.length, 1);
  const rowHeight = (h - padTop - padBottom) / rowCount;
  const maxVal = Math.max(...bts.map(b => b.total_cr), 1.0);

  bts.forEach((b, idx) => {
    const y = padTop + (idx * rowHeight);
    const barW = (b.total_cr / maxVal) * chartW;

    ctx.fillStyle = pal.tick;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(b.bill_type.slice(0, 16), padLeft - 10, y + (rowHeight / 2) + 4);

    ctx.fillStyle = (b.risk_level === "CRITICAL") ? pal.danger : (b.risk_level === "HIGH" ? pal.warning : pal.accent);
    ctx.fillRect(padLeft, y + 4, barW, rowHeight - 8);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "left";
    ctx.fillText(`₹${b.total_cr.toFixed(1)} Cr`, padLeft + barW + 8, y + (rowHeight / 2) + 4);

    _chartClickBounds.billType.push({
      x: padLeft, y: y + 4, w: barW, h: rowHeight - 8,
      data: b
    });
  });

  if (!canvas._clickAttached) {
    canvas.addEventListener("click", function(e) {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const hit = _chartClickBounds.billType.find(b => clickX >= b.x && clickX <= b.x + b.w && clickY >= b.y && clickY <= b.y + b.h);
      if (hit) openAnalyticsDrilldown("bill_type", hit.data.bill_type, `Bill Type: ${hit.data.bill_type}`);
    });
    canvas._clickAttached = true;
    canvas.style.cursor = "pointer";
  }
}

// ── Interactive Table: High-Risk DDO League ───────────────────────────────
function renderDdoTable(ddos) {
  const container = document.getElementById("ddoTableContainer");
  if (!container) return;

  let html = `
    <table class="data-table" style="width:100%; border-collapse:collapse; font-size:0.78rem;">
      <thead>
        <tr style="background:var(--bg-elevated); color:var(--text-secondary); text-align:left; border-bottom:1px solid var(--border-color);">
          <th style="padding:8px 10px;">DDO Code</th>
          <th style="padding:8px 10px;">Risk Level</th>
          <th style="padding:8px 10px; text-align:right;">Sub-Ceiling (45K-50K)</th>
          <th style="padding:8px 10px; text-align:right;">Transactions</th>
          <th style="padding:8px 10px; text-align:right;">Total Disbursed</th>
          <th style="padding:8px 10px; text-align:center;">Action</th>
        </tr>
      </thead>
      <tbody>
  `;

  ddos.forEach(d => {
    html += `
      <tr style="border-bottom:1px solid var(--border-color); cursor:pointer;" onclick="openAnalyticsDrilldown('ddo', '${d.ddo_code}', 'DDO ${d.ddo_code}')">
        <td style="padding:8px 10px; font-weight:600; color:var(--accent);">${d.ddo_code}</td>
        <td style="padding:8px 10px;"><span class="risk-badge risk-badge-${_adRiskClass(d.risk_level)}">${d.risk_level}</span></td>
        <td style="padding:8px 10px; text-align:right; font-weight:700; color:var(--warning);">${(d.sub_ceiling_count || 0).toLocaleString()}</td>
        <td style="padding:8px 10px; text-align:right; color:var(--text-secondary);">${d.txn_count.toLocaleString()}</td>
        <td style="padding:8px 10px; text-align:right; font-weight:600; color:var(--text-primary);">₹${d.total_formatted}</td>
        <td style="padding:8px 10px; text-align:center;">
          <button class="btn btn-secondary btn-sm" style="font-size:0.72rem; padding:3px 8px;" onclick="event.stopPropagation(); openAnalyticsDrilldown('ddo', '${d.ddo_code}', 'DDO ${d.ddo_code}')">🔍 Inspect</button>
        </td>
      </tr>
    `;
  });

  html += `</tbody></table>`;
  container.innerHTML = html;
}

// ── Interactive Table: High-Risk Bill Types ───────────────────────────────
function renderBillTypeTable(bts) {
  const container = document.getElementById("billTypeTableContainer");
  if (!container) return;

  let html = `
    <table class="data-table" style="width:100%; border-collapse:collapse; font-size:0.78rem;">
      <thead>
        <tr style="background:var(--bg-elevated); color:var(--text-secondary); text-align:left; border-bottom:1px solid var(--border-color);">
          <th style="padding:8px 10px;">Bill Type</th>
          <th style="padding:8px 10px;">Risk Rating</th>
          <th style="padding:8px 10px; text-align:right;">Sub-Ceiling (45K-50K)</th>
          <th style="padding:8px 10px; text-align:right;">Transactions</th>
          <th style="padding:8px 10px; text-align:right;">Total Disbursed</th>
          <th style="padding:8px 10px; text-align:center;">Action</th>
        </tr>
      </thead>
      <tbody>
  `;

  bts.forEach(b => {
    html += `
      <tr style="border-bottom:1px solid var(--border-color); cursor:pointer;" onclick="openAnalyticsDrilldown('bill_type', '${b.bill_type}', 'Bill Type: ${b.bill_type}')">
        <td style="padding:8px 10px; font-weight:600; color:var(--text-primary);">${b.bill_type}</td>
        <td style="padding:8px 10px;"><span class="risk-badge risk-badge-${_adRiskClass(b.risk_level)}">${b.risk_level}</span></td>
        <td style="padding:8px 10px; text-align:right; font-weight:700; color:var(--warning);">${(b.sub_ceiling_count || 0).toLocaleString()} <span style="font-size:0.68rem; color:var(--text-muted); font-weight:400;">(${b.sub_ceiling_pct}%)</span></td>
        <td style="padding:8px 10px; text-align:right; color:var(--text-secondary);">${b.txn_count.toLocaleString()}</td>
        <td style="padding:8px 10px; text-align:right; font-weight:600; color:var(--text-primary);">₹${b.total_formatted}</td>
        <td style="padding:8px 10px; text-align:center;">
          <button class="btn btn-secondary btn-sm" style="font-size:0.72rem; padding:3px 8px;" onclick="event.stopPropagation(); openAnalyticsDrilldown('bill_type', '${b.bill_type}', 'Bill Type: ${b.bill_type}')">🔍 Inspect</button>
        </td>
      </tr>
    `;
  });

  html += `</tbody></table>`;
  container.innerHTML = html;
}

// ── Interactive Table: Threshold Clumping ─────────────────────────────────
function renderThresholdTable(bands) {
  const container = document.getElementById("thresholdTableContainer");
  if (!container) return;

  let html = `
    <table class="data-table" style="width:100%; border-collapse:collapse; font-size:0.78rem;">
      <thead>
        <tr style="background:var(--bg-elevated); color:var(--text-secondary); text-align:left; border-bottom:1px solid var(--border-color);">
          <th style="padding:8px 10px;">Sub-Ceiling Band</th>
          <th style="padding:8px 10px; text-align:right;">Voucher Count</th>
          <th style="padding:8px 10px; text-align:right;">Total Disbursed</th>
          <th style="padding:8px 10px; text-align:center;">Action</th>
        </tr>
      </thead>
      <tbody>
  `;

  bands.forEach(b => {
    html += `
      <tr style="border-bottom:1px solid var(--border-color); cursor:pointer;" onclick="openAnalyticsDrilldown('threshold', '${b.band}', '${b.band}')">
        <td style="padding:8px 10px; font-weight:600; color:var(--warning);">${b.band}</td>
        <td style="padding:8px 10px; text-align:right; font-weight:700; color:var(--text-primary);">${b.count.toLocaleString()}</td>
        <td style="padding:8px 10px; text-align:right; font-weight:600; color:var(--text-primary);">₹${b.total_formatted}</td>
        <td style="padding:8px 10px; text-align:center;">
          <button class="btn btn-secondary btn-sm" style="font-size:0.72rem; padding:3px 8px;" onclick="event.stopPropagation(); openAnalyticsDrilldown('threshold', '${b.band}', '${b.band}')">🔍 Inspect Band</button>
        </td>
      </tr>
    `;
  });

  html += `</tbody></table>`;
  container.innerHTML = html;
}

// ── Drilldown Inspection Modal ────────────────────────────────────────────
function openAnalyticsDrilldown(dimType, dimVal, label) {
  activeDrilldownDimension = dimType;
  activeDrilldownValue = dimVal;

  const modal = document.getElementById("analytics-drilldown-modal");
  if (!modal) return;
  modal.style.display = "flex";

  const titleEl = document.getElementById("drilldown-title");
  const subEl = document.getElementById("drilldown-subtitle");
  const bodyEl = document.getElementById("drilldown-body");

  if (titleEl) titleEl.textContent = `🔍 Drilldown: ${label || dimVal}`;
  if (subEl) subEl.textContent = "Loading matching voucher records from database...";
  if (bodyEl) bodyEl.innerHTML = `<div style="padding:30px; text-align:center; color:var(--text-secondary);">Querying active treasury dataset...</div>`;

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_analytics_drilldown === "function") {
    window.pywebview.api.get_analytics_drilldown(dimType, dimVal)
      .then(res => {
        if (!res || res.error) {
          if (bodyEl) bodyEl.innerHTML = `<div style="padding:20px; color:var(--danger);">Error: ${res ? res.error : "Failed to load"}</div>`;
          return;
        }

        if (subEl) subEl.textContent = `Found ${res.total_count.toLocaleString()} matching records (Total: ₹${res.total_formatted})`;
        const footEl = document.getElementById("drilldown-footer-info");
        if (footEl) footEl.textContent = `Displaying top ${res.records.length} records. Click 'Export View' to save all to Excel.`;

        let html = `
          <table class="data-table" style="width:100%; border-collapse:collapse; font-size:0.78rem;">
            <thead>
              <tr style="background:var(--bg-elevated); color:var(--text-secondary); text-align:left; position:sticky; top:0; border-bottom:1px solid var(--border-color);">
                <th style="padding:8px 10px;">Voucher No</th>
                <th style="padding:8px 10px;">Payment Date</th>
                <th style="padding:8px 10px;">DDO Code</th>
                <th style="padding:8px 10px;">Bill Type</th>
                <th style="padding:8px 10px;">Account Number</th>
                <th style="padding:8px 10px;">Beneficiary / Party</th>
                <th style="padding:8px 10px; text-align:right;">Amount (₹)</th>
              </tr>
            </thead>
            <tbody>
        `;

        res.records.forEach(r => {
          html += `
            <tr style="border-bottom:1px solid var(--border-color);">
              <td style="padding:6px 10px; font-weight:600; color:var(--accent);">${r.Voucher_Number}</td>
              <td style="padding:6px 10px; color:var(--text-secondary);">${typeof formatDateDisplay === 'function' ? formatDateDisplay(r.Date_of_Payment) : r.Date_of_Payment}</td>
              <td style="padding:6px 10px; color:var(--text-secondary);">${r.DDO_Code}</td>
              <td style="padding:6px 10px; color:var(--chart-series-2, #a78bfa);">${r.Bill_Type}</td>
              <td style="padding:6px 10px; font-family:monospace; color:var(--accent);">${r.Account_Number}</td>
              <td style="padding:6px 10px; color:var(--text-primary); max-width:200px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${r.Party_Name}</td>
              <td style="padding:6px 10px; text-align:right; font-weight:700; color:var(--success);">₹${r.Amount_Formatted}</td>
            </tr>
          `;
        });

        html += `</tbody></table>`;
        if (bodyEl) bodyEl.innerHTML = html;
      })
      .catch(err => {
        if (bodyEl) bodyEl.innerHTML = `<div style="padding:20px; color:var(--danger);">API Error: ${err}</div>`;
      });
  }
}

function closeAnalyticsDrilldown() {
  const modal = document.getElementById("analytics-drilldown-modal");
  if (modal) modal.style.display = "none";
}

function exportActiveDrilldown() {
  if (!activeDrilldownDimension || !activeDrilldownValue) return;
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.export_analytics_drilldown === "function") {
    if (typeof showToast === "function") showToast("Exporting drilldown records to Excel...", "info");
    var maskFlag = typeof getExportMaskSensitive === "function" ? getExportMaskSensitive() : false;
    window.pywebview.api.export_analytics_drilldown(activeDrilldownDimension, activeDrilldownValue, null, maskFlag)
      .then(res => {
        if (res && res.cancelled) return;
        if (res && res.success) {
          if (typeof showToast === "function") showToast("✅ Excel exported: " + res.file_name, "success");
          if (typeof showExportDoneDialog === "function") {
            showExportDoneDialog(res.file_name || "Drilldown_Report.xlsx", res.file_path, "Drilldown Analysis Report");
          }
        } else {
          showToast("Export failed: " + (res ? res.error : "Unknown error"), "error");
        }
      })
      .catch(err => {
        showToast("Export Communication Error: " + err, "error");
      });
  }
}

function exportFullAnalyticsReport() {
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.export_analytics_report === "function") {
    if (typeof showToast === "function") showToast("Generating multi-sheet Treasury Analytics Report...", "info");
    var maskFlag = typeof getExportMaskSensitive === "function" ? getExportMaskSensitive() : false;
    window.pywebview.api.export_analytics_report(null, maskFlag)
      .then(res => {
        if (res && res.cancelled) return;
        if (res && res.success) {
          if (typeof showToast === "function") showToast("✅ Full Report Generated: " + res.file_name, "success");
          if (typeof showExportDoneDialog === "function") {
            showExportDoneDialog(res.file_name || "TI_Studio_Treasury_Analytics_Report.xlsx", res.file_path, "Treasury Analytics Comprehensive Dossier");
          }
        } else {
          showToast("Analytics Export failed: " + (res ? res.error : "Unknown error"), "error");
        }
      })
      .catch(err => {
        showToast("Export Communication Error: " + err, "error");
      });
  }
}