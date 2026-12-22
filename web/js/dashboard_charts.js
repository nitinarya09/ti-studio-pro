/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Executive Analytics & Charts (Chart.js)
   KPI cards, Top DDOs bar chart, Bill Type doughnut, Daily trend
   ═══════════════════════════════════════════════════════════════ */

var barChart = null, pieChart = null, lineChart = null;

function formatAxisCurrency(val) {
    if (val === null || val === undefined || isNaN(val)) return '₹0';
    var abs = Math.abs(val);
    if (abs >= 10000000) {
        var cr = val / 10000000;
        return '₹' + (cr % 1 === 0 ? cr.toFixed(0) : cr.toFixed(1)) + ' Cr';
    }
    if (abs >= 100000) {
        var l = val / 100000;
        return '₹' + (l % 1 === 0 ? l.toFixed(0) : l.toFixed(1)) + ' L';
    }
    if (abs >= 1000) {
        return '₹' + (val / 1000).toFixed(0) + ' K';
    }
    return '₹' + val;
}

async function renderDashboard() {
    var content = document.getElementById('flag-content');
    if (!content) return;

    // Outer scrollable flex container matching renderPolDashboard
    content.innerHTML =
        '<div style="padding:20px 24px; overflow-y:auto; flex:1; display:flex; flex-direction:column; gap:20px;">' +
            '<!-- Header -->' +
            '<div class="page-header" style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px; margin-bottom:0;">' +
                '<div>' +
                    '<h1 class="page-title" style="margin:0; font-size:1.4rem; font-weight:800; letter-spacing:-0.5px;">📈 Executive Analytics &amp; Charts</h1>' +
                    '<p class="page-subtitle" style="margin:4px 0 0 0; color:var(--text-secondary); font-size:0.85rem;">Payment disbursement distribution, bill trends, and DDO summaries</p>' +
                '</div>' +
                '<div style="display:flex; gap:10px; align-items:center;">' +
                    '<button class="btn btn-secondary btn-sm" onclick="renderPolDashboard()">📊 Back to Red Flag Dashboard</button>' +
                    '<button class="btn btn-secondary btn-sm" onclick="renderDashboard()">⟳ Refresh Charts</button>' +
                '</div>' +
            '</div>' +

            '<!-- Executive KPI Cards -->' +
            '<div id="dashboard-kpis" class="kpi-grid" style="margin-top:0;">' +
                createKPICard('Total Disbursed', 'Loading...', '💰') +
                createKPICard('Transactions', 'Loading...', '📊') +
                createKPICard('Unique Accounts', 'Loading...', '🔢') +
                createKPICard('DDO Sources', 'Loading...', '🏛️') +
            '</div>' +

            '<!-- Charts Grid -->' +
            '<div class="charts-grid" style="margin-top:0;">' +
                '<!-- Bar Chart Card -->' +
                '<div class="chart-card" id="card-bar">' +
                    '<div class="chart-card-title">Top 5 DDO Sources by Amount</div>' +
                    '<div style="position:relative; height:280px; width:100%;" id="wrap-bar">' +
                        '<canvas id="chart-bar"></canvas>' +
                    '</div>' +
                '</div>' +

                '<!-- Doughnut Chart Card -->' +
                '<div class="chart-card" id="card-pie">' +
                    '<div class="chart-card-title">Bill Type Distribution</div>' +
                    '<div style="position:relative; height:280px; width:100%;" id="wrap-pie">' +
                        '<canvas id="chart-pie"></canvas>' +
                    '</div>' +
                '</div>' +

                '<!-- Daily Trend Line Chart Card -->' +
                '<div class="chart-card chart-card-full" id="card-line">' +
                    '<div class="chart-card-title">Daily Payment Trend (Recent Timeline)</div>' +
                    '<div style="position:relative; height:240px; width:100%;" id="wrap-line">' +
                        '<canvas id="chart-line"></canvas>' +
                    '</div>' +
                '</div>' +
            '</div>' +
        '</div>';

    try {
        var data = null;
        if (window.pywebview && pywebview.api && pywebview.api.get_dashboard_data) {
            data = await pywebview.api.get_dashboard_data();
        }

        if (!data || data.error) {
            var errWrap = document.getElementById('card-bar');
            if (errWrap && errWrap.parentElement) {
                errWrap.parentElement.innerHTML = '<div class="status-bar text-warning" style="margin:20px 0; padding:12px 16px;">⚠ ' + (data ? data.error : 'No payment data available to generate charts.') + '</div>';
            }
            return;
        }

        // Update KPI values
        var kpis = data.kpis || {};
        var kpiCards = document.querySelectorAll('#dashboard-kpis .kpi-card');
        var totalAmtFmt = kpis.total_amount_formatted || (typeof formatIndianCurrency === 'function' ? formatIndianCurrency(kpis.total_amount) : ('₹' + (kpis.total_amount || 0).toLocaleString('en-IN')));
        
        function _dashKpiFontSize(str) {
            if (!str) return '1.55rem';
            var len = String(str).length;
            if (len >= 22) return '1.02rem';
            if (len >= 18) return '1.14rem';
            if (len >= 15) return '1.24rem';
            if (len >= 12) return '1.38rem';
            return '1.55rem';
        }

        if (kpiCards[0]) {
            var vEl = kpiCards[0].querySelector('.kpi-value');
            if (vEl) {
                vEl.textContent = totalAmtFmt;
                vEl.style.fontSize = _dashKpiFontSize(totalAmtFmt);
                vEl.style.whiteSpace = 'nowrap';
                vEl.style.overflow = 'hidden';
                vEl.style.textOverflow = 'ellipsis';
            }
            kpiCards[0].setAttribute('title', 'Total Disbursed: ' + totalAmtFmt);
        }
        if (kpiCards[1]) {
            var transStr = typeof formatIndianNumber === 'function' ? formatIndianNumber(kpis.total_transactions) : (kpis.total_transactions || 0).toLocaleString('en-IN');
            var vEl = kpiCards[1].querySelector('.kpi-value');
            if (vEl) {
                vEl.textContent = transStr;
                vEl.style.fontSize = _dashKpiFontSize(transStr);
            }
            kpiCards[1].setAttribute('title', 'Total Transactions: ' + transStr);
        }
        if (kpiCards[2]) {
            var accStr = typeof formatIndianNumber === 'function' ? formatIndianNumber(kpis.unique_accounts) : (kpis.unique_accounts || 0).toLocaleString('en-IN');
            var vEl = kpiCards[2].querySelector('.kpi-value');
            if (vEl) {
                vEl.textContent = accStr;
                vEl.style.fontSize = _dashKpiFontSize(accStr);
            }
            kpiCards[2].setAttribute('title', 'Unique Beneficiary Accounts: ' + accStr);
        }
        if (kpiCards[3]) {
            var ddoStr = typeof formatIndianNumber === 'function' ? formatIndianNumber(kpis.unique_ddos) : (kpis.unique_ddos || 0).toLocaleString('en-IN');
            var vEl = kpiCards[3].querySelector('.kpi-value');
            if (vEl) {
                vEl.textContent = ddoStr;
                vEl.style.fontSize = _dashKpiFontSize(ddoStr);
            }
            kpiCards[3].setAttribute('title', 'DDO Sources: ' + ddoStr);
        }

        function _cssVar(name, fallback) {
            var value = getComputedStyle(document.body).getPropertyValue(name);
            return (value && value.trim()) ? value.trim() : fallback;
        }

        var colors = [];
        for (var ci = 1; ci <= 8; ci++) {
            colors.push(_cssVar('--chart-series-' + ci, ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b', '#10b981', '#06b6d4', '#6366f1', '#ef4444'][ci - 1]));
        }
        var isLight = document.body.classList.contains('theme-light') || document.body.classList.contains('theme-paper');
        var gridColor = _cssVar('--chart-grid', isLight ? 'rgba(0,0,0,0.08)' : 'rgba(255,255,255,0.07)');
        var tickColor = _cssVar('--chart-tick', isLight ? '#475569' : '#a1a1aa');
        var segmentBorder = _cssVar('--chart-segment-border', isLight ? '#ffffff' : '#1e2127');
        var lineColor = _cssVar('--chart-series-1', '#3b82f6');
        var lineFill = _cssVar('--chart-line-fill', 'rgba(59, 130, 246, 0.10)');

        // Destroy previous chart instances cleanly
        if (barChart) { barChart.destroy(); barChart = null; }
        if (pieChart) { pieChart.destroy(); pieChart = null; }
        if (lineChart) { lineChart.destroy(); lineChart = null; }

        // 1. Top 5 DDOs Bar Chart
        var barCtx = document.getElementById('chart-bar');
        if (barCtx && data.bar && data.bar.labels && data.bar.labels.length > 0) {
            barChart = new Chart(barCtx, {
                type: 'bar',
                data: {
                    labels: data.bar.labels.map(function(l) {
                        return l.length > 22 ? l.substring(0, 20) + '…' : l;
                    }),
                    datasets: [{
                        label: 'Disbursed Amount (₹)',
                        data: data.bar.values,
                        backgroundColor: colors.slice(0, data.bar.labels.length),
                        borderRadius: 6,
                        borderSkipped: false,
                        maxBarThickness: 50
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    layout: {
                        padding: { top: 10, bottom: 5, left: 5, right: 10 }
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                title: function(items) {
                                    if (!items || !items.length) return '';
                                    var idx = items[0].dataIndex;
                                    return data.bar.labels[idx] || items[0].label;
                                },
                                label: function(ctx) {
                                    var val = ctx.parsed.y || 0;
                                    var cr = (val / 10000000).toFixed(2);
                                    return ' Total: ₹' + Number(val).toLocaleString('en-IN') + ' (' + cr + ' Cr)';
                                }
                            }
                        }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            ticks: {
                                color: tickColor,
                                font: { size: 11 },
                                callback: function(v) { return formatAxisCurrency(v); }
                            },
                            grid: { color: gridColor }
                        },
                        x: {
                            ticks: {
                                color: tickColor,
                                font: { size: 11, weight: '600' },
                                maxRotation: 25,
                                minRotation: 0,
                                autoSkip: false
                            },
                            grid: { display: false }
                        }
                    }
                }
            });
        } else {
            var wrapBar = document.getElementById('wrap-bar');
            if (wrapBar) {
                wrapBar.innerHTML = '<div style="height:100%; display:flex; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.88rem;">No DDO disbursement data available</div>';
            }
        }

        // 2. Bill Type Distribution Doughnut Chart
        var pieCtx = document.getElementById('chart-pie');
        if (pieCtx && data.pie && data.pie.labels && data.pie.labels.length > 0) {
            pieChart = new Chart(pieCtx, {
                type: 'doughnut',
                data: {
                    labels: data.pie.labels,
                    datasets: [{
                        data: data.pie.values,
                        backgroundColor: colors.slice(0, data.pie.labels.length),
                        borderWidth: 2,
                        borderColor: segmentBorder,
                        hoverOffset: 6
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    layout: {
                        padding: 10
                    },
                    plugins: {
                        legend: {
                            position: 'right',
                            labels: {
                                color: tickColor,
                                padding: 12,
                                font: { size: 11, weight: '500' },
                                usePointStyle: true,
                                pointStyle: 'circle'
                            }
                        },
                        tooltip: {
                            callbacks: {
                                label: function(ctx) {
                                    var val = ctx.parsed || 0;
                                    var total = (ctx.dataset.data || []).reduce(function(a, b) { return a + b; }, 0);
                                    var pct = total > 0 ? ((val / total) * 100).toFixed(1) : 0;
                                    var cr = (val / 10000000).toFixed(2);
                                    return ' ' + ctx.label + ': ₹' + Number(val).toLocaleString('en-IN') + ' (' + cr + ' Cr, ' + pct + '%)';
                                }
                            }
                        }
                    },
                    cutout: '58%'
                }
            });
        } else {
            var wrapPie = document.getElementById('wrap-pie');
            if (wrapPie) {
                wrapPie.innerHTML = '<div style="height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.88rem; gap:6px;"><span>📋 No Bill Type classification available</span><span style="font-size:0.75rem; color:var(--text-secondary);">POL dataset does not contain Bill_Type category breakdown</span></div>';
            }
        }

        // 3. Daily Payment Trend Line Chart
        var lineCtx = document.getElementById('chart-line');
        if (lineCtx && data.line && data.line.labels && data.line.labels.length > 0) {
            lineChart = new Chart(lineCtx, {
                type: 'line',
                data: {
                    labels: data.line.labels,
                    datasets: [{
                        label: 'Daily Amount (₹)',
                        data: data.line.values,
                        borderColor: lineColor,
                        backgroundColor: lineFill,
                        fill: true,
                        tension: 0.35,
                        pointRadius: 2.5,
                        pointHoverRadius: 6,
                        pointBackgroundColor: lineColor,
                        borderWidth: 2
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    layout: {
                        padding: { top: 10, bottom: 5, left: 5, right: 10 }
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: function(ctx) {
                                    var val = ctx.parsed.y || 0;
                                    var cr = (val / 10000000).toFixed(2);
                                    return ' Payment: ₹' + Number(val).toLocaleString('en-IN') + ' (' + cr + ' Cr)';
                                }
                            }
                        }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            ticks: {
                                color: tickColor,
                                font: { size: 11 },
                                callback: function(v) { return formatAxisCurrency(v); }
                            },
                            grid: { color: gridColor }
                        },
                        x: {
                            ticks: {
                                color: tickColor,
                                maxTicksLimit: 12,
                                maxRotation: 20,
                                minRotation: 0,
                                font: { size: 10.5 }
                            },
                            grid: { display: false }
                        }
                    }
                }
            });
        } else {
            var wrapLine = document.getElementById('wrap-line');
            if (wrapLine) {
                wrapLine.innerHTML = '<div style="height:100%; display:flex; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.88rem;">No payment date timeline data available</div>';
            }
        }
    } catch(e) {
        console.error('Dashboard error:', e);
        var errTarget = document.getElementById('card-bar');
        if (errTarget && errTarget.parentElement) {
            errTarget.parentElement.innerHTML = '<div class="status-bar text-danger" style="margin:20px 0; padding:12px 16px;">Error loading dashboard charts: ' + (e ? e.message : e) + '</div>';
        }
    }
}
