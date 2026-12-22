/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Payroll / Paybill Downloader UI (Developer Module)
   Department & Major Head Wise Salary Paybill Extraction Suite
   Supports:
   - Dual-Mode: By Parameters (Search Criteria) & By Voucher Excel Sheet
   - Multi-month batch processing (Start MM/YYYY -> End MM/YYYY)
   - Fast Direct HTTP Mode & Multi-worker parallel streaming
   - Persistent authenticated session & Heartbeat daemon
   - Safe IFMIS server logout
   ═══════════════════════════════════════════════════════════════ */

var pldIsRunning = false;
var pldDownloadMode = 'criteria'; // 'criteria' | 'excel'
var pldStats = { current: 0, total: 0, success: 0, skipped: 0, failed: 0, percent: 0 };
var pldVouchersList = [];
var pldLoadedFile = { filepath: '', filename: '', sheets: [], currentSheet: '' };

function initPayrollDownloader() {
    var panel = document.getElementById('panel-payroll-downloader');
    if (!panel) return;

    var curYear = new Date().getFullYear();
    var curMonth = String(new Date().getMonth() + 1).padStart(2, '0');

    panel.innerHTML =
        /* ── Header ── */
        '<div style="display:flex;align-items:center;justify-content:space-between;padding-bottom:14px;border-bottom:1px solid var(--border-color);margin-bottom:14px;flex-shrink:0;">' +
            '<div style="display:flex;align-items:center;gap:14px;">' +
                '<img src="assets/cag_logo.png" alt="CAG" style="width:40px;height:40px;border-radius:8px;" onerror="this.style.display=\'none\'" />' +
                '<div>' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '<span style="font-weight:700;color:#10b981;font-size:1.05rem;">Payroll Downloader (Paybill XLS)</span>' +
                        '<span class="badge" style="background:rgba(16,185,129,0.18);color:#34d399;font-size:0.68rem;padding:2px 8px;border-radius:10px;font-weight:700;border:1px solid rgba(16,185,129,0.4);">✨ DEVELOPER OPTION</span>' +
                    '</div>' +
                    '<div style="font-size:0.78rem;color:var(--text-secondary);">Automated Department &amp; Major Head Wise Salary Paybill Downloader</div>' +
                    '<div style="font-size:0.7rem;color:var(--text-muted);">Compatible with IFMIS 365 Suite • Version 3.4 (Dev)</div>' +
                '</div>' +
            '</div>' +
            '<div style="display:flex;align-items:center;gap:12px;">' +
                '<div id="pld-session-badge" style="display:inline-flex;align-items:center;gap:6px;padding:4px 12px;border-radius:14px;font-size:0.75rem;font-weight:600;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);color:#94a3b8;">' +
                    '<span id="pld-session-dot" style="width:8px;height:8px;border-radius:50%;background:#94a3b8;transition:all 0.3s ease;"></span>' +
                    '<span id="pld-session-text">Session: Checking...</span>' +
                '</div>' +
                '<button class="btn btn-sm" onclick="pldLogoutSession()" style="background:#334155;color:#e2e8f0;border:1px solid #475569;font-size:0.75rem;padding:5px 12px;border-radius:6px;cursor:pointer;" title="Safely release IFMIS user session to prevent 5-minute login lock">' +
                    '🚪 Logout Session' +
                '</button>' +
            '</div>' +
        '</div>' +

        /* ── 3-Column Body ── */
        '<div style="display:flex;gap:16px;flex:1;min-height:0;overflow:hidden;">' +

            /* ════ LEFT COLUMN: Credentials & Mode Controls ════ */
            '<div style="width:320px;min-width:320px;display:flex;flex-direction:column;gap:14px;overflow-y:auto;padding-right:4px;">' +

                /* Mode Switcher Card */
                '<div class="dl-card" style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:6px;display:flex;gap:6px;">' +
                    '<button id="pld-btn-mode-criteria" onclick="pldSetDownloadMode(\'criteria\')" style="flex:1;padding:8px 6px;border-radius:7px;border:none;font-size:0.78rem;font-weight:700;cursor:pointer;background:#10b981;color:#fff;transition:all 0.2s ease;">' +
                        '🎯 By Parameters' +
                    '</button>' +
                    '<button id="pld-btn-mode-excel" onclick="pldSetDownloadMode(\'excel\')" style="flex:1;padding:8px 6px;border-radius:7px;border:none;font-size:0.78rem;font-weight:700;cursor:pointer;background:transparent;color:#a1a1aa;transition:all 0.2s ease;">' +
                        '📁 By Voucher Excel' +
                    '</button>' +
                '</div>' +

                /* Login Credentials Card */
                '<div class="dl-card" style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:14px;">' +
                    '<div class="dl-card-title" style="font-weight:700;font-size:0.85rem;color:var(--text-primary);margin-bottom:10px;">Portal Credentials</div>' +
                    '<div class="dl-field" style="margin-bottom:8px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.75rem;color:var(--text-secondary);margin-bottom:3px;">IFMIS Username:</label>' +
                        '<input type="text" id="pld-username" placeholder="Operator / Auditor ID" class="dl-input" style="width:100%;padding:6px 10px;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                    '</div>' +
                    '<div class="dl-field" style="margin-bottom:8px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.75rem;color:var(--text-secondary);margin-bottom:3px;">IFMIS Password:</label>' +
                        '<input type="password" id="pld-password" placeholder="Password" class="dl-input" style="width:100%;padding:6px 10px;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label" style="display:block;font-size:0.75rem;color:var(--text-secondary);margin-bottom:3px;">Treasury Code:</label>' +
                        '<div style="display:flex;gap:6px;">' +
                            '<button class="dl-treasury-btn" id="pld-treasury-btn" onclick="pldOpenTreasuryPicker()" style="flex:1;padding:6px 10px;border-radius:6px;background:#27272a;border:1px solid var(--border-color);color:#e4e4e7;text-align:left;font-size:0.82rem;cursor:pointer;">Select Treasury</button>' +
                            '<input type="hidden" id="pld-treasury" value="" />' +
                        '</div>' +
                    '</div>' +
                '</div>' +

                /* SECTION A: Parameters Search Criteria (Visible when mode === 'criteria') */
                '<div id="pld-section-criteria" class="dl-card" style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:14px;">' +
                    '<div class="dl-card-title" style="font-weight:700;font-size:0.85rem;color:var(--text-primary);margin-bottom:10px;">Payroll Search Criteria</div>' +
                    '<div class="dl-field" style="margin-bottom:8px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.75rem;color:var(--text-secondary);margin-bottom:3px;">Department Code:</label>' +
                        '<input type="text" id="pld-dept" placeholder="e.g. 10 (Education, Health, Police)" value="10" class="dl-input" style="width:100%;padding:6px 10px;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                    '</div>' +
                    '<div class="dl-field" style="margin-bottom:10px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.75rem;color:var(--text-secondary);margin-bottom:3px;">Major Head (4 Digits):</label>' +
                        '<input type="text" id="pld-mh" placeholder="e.g. 2406, 2055, 2202" maxlength="4" value="2406" class="dl-input" style="width:100%;padding:6px 10px;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                    '</div>' +
                    '<div style="display:flex;gap:10px;margin-bottom:4px;">' +
                        '<div style="flex:1;">' +
                            '<label class="dl-label" style="display:block;font-size:0.72rem;color:var(--text-secondary);margin-bottom:3px;">Start (MM / YYYY):</label>' +
                            '<div style="display:flex;gap:4px;">' +
                                '<input type="number" id="pld-start-month" min="1" max="12" value="4" placeholder="MM" style="width:45px;padding:6px 4px;text-align:center;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                                '<input type="number" id="pld-start-year" min="2015" max="2035" value="' + (curYear - 1) + '" placeholder="YYYY" style="flex:1;padding:6px 6px;text-align:center;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                            '</div>' +
                        '</div>' +
                        '<div style="flex:1;">' +
                            '<label class="dl-label" style="display:block;font-size:0.72rem;color:var(--text-secondary);margin-bottom:3px;">End (MM / YYYY):</label>' +
                            '<div style="display:flex;gap:4px;">' +
                                '<input type="number" id="pld-end-month" min="1" max="12" value="3" placeholder="MM" style="width:45px;padding:6px 4px;text-align:center;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                                '<input type="number" id="pld-end-year" min="2015" max="2035" value="' + curYear + '" placeholder="YYYY" style="flex:1;padding:6px 6px;text-align:center;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.82rem;" />' +
                            '</div>' +
                        '</div>' +
                    '</div>' +
                '</div>' +

                /* SECTION B: Voucher Excel File Selection (Visible when mode === 'excel') */
                '<div id="pld-section-excel" class="dl-card" style="display:none;background:var(--card-bg, #18181b);border:1px solid rgba(16,185,129,0.3);border-radius:10px;padding:14px;">' +
                    '<div class="dl-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">' +
                        '<span style="font-weight:700;font-size:0.85rem;color:#34d399;">Voucher Excel / Sheet</span>' +
                        '<span id="pld-excel-count-badge" class="badge" style="background:#059669;color:#fff;font-size:0.65rem;padding:2px 8px;border-radius:8px;">0 Vouchers</span>' +
                    '</div>' +
                    '<div style="margin-bottom:10px;">' +
                        '<button class="btn btn-secondary" onclick="pldBrowseExcelFile()" style="width:100%;padding:10px;border-radius:8px;border:1px dashed #10b981;background:rgba(16,185,129,0.08);color:#34d399;font-weight:700;font-size:0.82rem;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:8px;">' +
                            '<span>📂</span> <span>Browse Voucher Excel / CSV</span>' +
                        '</button>' +
                        '<div id="pld-excel-filepath" style="margin-top:6px;font-size:0.72rem;color:var(--text-muted);word-break:break-all;">No file selected</div>' +
                    '</div>' +
                    '<div id="pld-sheet-container" style="margin-bottom:10px;display:none;">' +
                        '<label class="dl-label" style="display:block;font-size:0.72rem;color:var(--text-secondary);margin-bottom:3px;">Select Sheet:</label>' +
                        '<select id="pld-sheet-select" onchange="pldOnSheetSelected(this.value)" style="width:100%;padding:5px 8px;border-radius:6px;background:#27272a;border:1px solid var(--border-color);color:#fff;font-size:0.78rem;"></select>' +
                    '</div>' +
                    '<div style="margin-bottom:4px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.72rem;color:var(--text-secondary);margin-bottom:3px;">Filter Major Head (Optional):</label>' +
                        '<input type="text" id="pld-excel-filter-mh" placeholder="All Heads or 4-digit MH (e.g. 2406)" maxlength="4" oninput="pldFilterLoadedVouchers()" class="dl-input" style="width:100%;padding:5px 8px;border-radius:6px;background:rgba(0,0,0,0.25);border:1px solid var(--border-color);color:#fff;font-size:0.78rem;" />' +
                    '</div>' +
                '</div>' +

                /* Advanced Downloader Settings Card */
                '<div class="dl-card" style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:14px;">' +
                    '<div class="dl-card-title" style="font-weight:700;font-size:0.85rem;color:var(--text-primary);margin-bottom:10px;">Execution Mode</div>' +
                    '<div style="margin-bottom:8px;">' +
                        '<label style="display:flex;align-items:center;gap:8px;font-size:0.78rem;color:#e4e4e7;cursor:pointer;">' +
                            '<input type="checkbox" id="pld-fast-http" style="accent-color:#10b981;" />' +
                            '<span>⚡ Fast Direct HTTP Mode (Experimental)</span>' +
                        '</label>' +
                    '</div>' +
                    '<div style="margin-bottom:8px;display:flex;align-items:center;justify-content:space-between;">' +
                        '<span style="font-size:0.75rem;color:var(--text-secondary);">Worker Threads:</span>' +
                        '<select id="pld-workers" style="padding:4px 8px;border-radius:6px;background:#27272a;border:1px solid var(--border-color);color:#fff;font-size:0.78rem;">' +
                            '<option value="1">1 Worker (Sequential)</option>' +
                            '<option value="2">2 Workers</option>' +
                            '<option value="4" selected>4 Workers (Balanced)</option>' +
                            '<option value="6">6 Workers (High Speed)</option>' +
                            '<option value="8">8 Workers (Turbo)</option>' +
                        '</select>' +
                    '</div>' +
                    '<div style="margin-bottom:6px;">' +
                        '<label style="display:flex;align-items:center;gap:8px;font-size:0.78rem;color:#e4e4e7;cursor:pointer;">' +
                            '<input type="checkbox" id="pld-keep-alive" checked style="accent-color:#10b981;" />' +
                            '<span>Keep Session Alive / Heartbeat ON</span>' +
                        '</label>' +
                    '</div>' +
                    '<div style="margin-top:10px;">' +
                        '<label class="dl-label" style="display:block;font-size:0.72rem;color:var(--text-secondary);margin-bottom:3px;">Downloads Directory:</label>' +
                        '<div style="display:flex;gap:6px;">' +
                            '<input type="text" id="pld-output-dir" placeholder="Default: USER_DATA/Paybills" readonly style="flex:1;padding:5px 8px;border-radius:6px;background:rgba(0,0,0,0.3);border:1px solid var(--border-color);color:#a1a1aa;font-size:0.75rem;" />' +
                            '<button class="btn btn-sm" onclick="pldBrowseOutputDir()" style="padding:4px 8px;font-size:0.75rem;background:#3f3f46;color:#fff;">Browse</button>' +
                        '</div>' +
                    '</div>' +
                '</div>' +

            '</div>' +

            /* ════ CENTER COLUMN: Stats & Vouchers Queue Grid ════ */
            '<div style="flex:1;display:flex;flex-direction:column;min-width:0;gap:12px;">' +

                /* Top Stats Bar */
                '<div style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:14px;flex-shrink:0;">' +
                    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">' +
                        '<div style="display:flex;align-items:center;gap:18px;">' +
                            '<span style="font-size:0.82rem;">Progress: <b id="pld-stat-current" style="color:#60a5fa;">0</b> / <span id="pld-stat-total">0</span></span>' +
                            '<span style="font-size:0.82rem;">Downloaded: <b id="pld-stat-ok" style="color:#10b981;">0</b></span>' +
                            '<span style="font-size:0.82rem;">Skipped: <b id="pld-stat-skip" style="color:#fbbf24;">0</b></span>' +
                            '<span style="font-size:0.82rem;">Failed: <b id="pld-stat-fail" style="color:#f87171;">0</b></span>' +
                        '</div>' +
                        '<div id="pld-stat-pct" style="font-size:0.85rem;font-weight:700;color:#60a5fa;">0.0%</div>' +
                    '</div>' +
                    '<div style="width:100%;height:8px;background:rgba(255,255,255,0.08);border-radius:4px;overflow:hidden;">' +
                        '<div id="pld-progress-bar" style="width:0%;height:100%;background:linear-gradient(90deg, #10b981, #3b82f6);border-radius:4px;transition:width 0.3s ease;"></div>' +
                    '</div>' +
                '</div>' +

                /* Vouchers Overview & Preview Grid */
                '<div style="flex:1;background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:14px;display:flex;flex-direction:column;min-height:0;">' +
                    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;flex-shrink:0;">' +
                        '<span style="font-size:0.82rem;font-weight:700;color:var(--text-primary);">Paybill Extraction Queue</span>' +
                        '<span id="pld-queue-status" style="font-size:0.75rem;color:var(--text-muted);">Idle — Ready to start</span>' +
                    '</div>' +
                    '<div id="pld-queue-container" style="flex:1;overflow-y:auto;border:1px solid rgba(255,255,255,0.06);border-radius:6px;background:rgba(0,0,0,0.15);padding:6px;font-size:0.75rem;">' +
                        '<div style="color:var(--text-muted);text-align:center;padding:50px 0;">No active download in progress. Configure parameters or select an Excel sheet to begin.</div>' +
                    '</div>' +
                '</div>' +

            '</div>' +

            /* ════ RIGHT COLUMN: Console Logs & Action Controls ════ */
            '<div style="width:360px;min-width:360px;display:flex;flex-direction:column;gap:12px;">' +

                /* Action Buttons Bar */
                '<div style="background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px;flex-shrink:0;">' +
                    '<div style="display:flex;gap:8px;">' +
                        '<button class="btn btn-primary" id="pld-btn-start" onclick="pldStartDownload(false)" style="flex:1;background:#10b981;border-color:#059669;padding:9px;font-weight:700;font-size:0.85rem;border-radius:6px;cursor:pointer;">' +
                            '▶ Start Download' +
                        '</button>' +
                        '<button class="btn btn-danger" id="pld-btn-stop" onclick="pldStopDownload()" disabled style="flex:1;background:#ef4444;border-color:#dc2626;padding:9px;font-weight:700;font-size:0.85rem;border-radius:6px;cursor:pointer;">' +
                            '🛑 Stop Safely' +
                        '</button>' +
                    '</div>' +
                    '<div style="display:flex;gap:8px;">' +
                        '<button class="btn btn-secondary" id="pld-btn-retry" onclick="pldStartDownload(true)" style="flex:1;padding:7px;font-size:0.78rem;border-radius:6px;cursor:pointer;">' +
                            '🔄 Retry Failed Only' +
                        '</button>' +
                        '<button class="btn btn-secondary" onclick="pldOpenFolder()" style="flex:1;padding:7px;font-size:0.78rem;border-radius:6px;cursor:pointer;">' +
                            '📂 Open Downloads' +
                        '</button>' +
                    '</div>' +
                '</div>' +

                /* Live Console Log Window */
                '<div style="flex:1;background:var(--card-bg, #18181b);border:1px solid var(--border-color, #27272a);border-radius:10px;padding:12px;display:flex;flex-direction:column;min-height:0;">' +
                    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;flex-shrink:0;">' +
                        '<span style="font-size:0.78rem;font-weight:700;color:var(--text-secondary);">Real-Time Execution Logs</span>' +
                        '<div style="display:flex;align-items:center;gap:8px;">' +
                            '<button id="pld-copy-logs-btn" class="btn btn-sm" onclick="pldCopyLogs()" style="background:#27272a;border:1px solid #3f3f46;color:#e4e4e7;cursor:pointer;font-size:0.72rem;padding:2px 8px;border-radius:4px;display:flex;align-items:center;gap:4px;" title="Copy all logs to clipboard">' +
                                '📋 Copy Logs' +
                            '</button>' +
                            '<button class="btn-clear" onclick="pldClearLogs()" style="background:transparent;border:none;color:var(--text-muted);cursor:pointer;font-size:0.72rem;">Clear</button>' +
                        '</div>' +
                    '</div>' +
                    '<div id="pld-console-logs" style="flex:1;background:#09090b;border:1px solid rgba(255,255,255,0.06);border-radius:6px;padding:8px;overflow-y:auto;font-family:monospace;font-size:0.73rem;line-height:1.45;color:#cbd5e1;">' +
                        '<div style="color:#64748b;">[System] Payroll Downloader ready. Choose extraction mode to start.</div>' +
                    '</div>' +
                '</div>' +

            '</div>' +

        '</div>';

    pldLoadInitialSettings();
    pldUpdateSessionStatus();
}

function pldSetDownloadMode(mode) {
    pldDownloadMode = mode;
    var btnCrit = document.getElementById('pld-btn-mode-criteria');
    var btnXl = document.getElementById('pld-btn-mode-excel');
    var secCrit = document.getElementById('pld-section-criteria');
    var secXl = document.getElementById('pld-section-excel');

    if (mode === 'excel') {
        if (btnCrit) { btnCrit.style.background = 'transparent'; btnCrit.style.color = '#a1a1aa'; }
        if (btnXl) { btnXl.style.background = '#10b981'; btnXl.style.color = '#fff'; }
        if (secCrit) secCrit.style.display = 'none';
        if (secXl) secXl.style.display = 'block';
        if (pldVouchersList.length > 0) {
            pldRenderQueueTable();
        }
    } else {
        if (btnCrit) { btnCrit.style.background = '#10b981'; btnCrit.style.color = '#fff'; }
        if (btnXl) { btnXl.style.background = 'transparent'; btnXl.style.color = '#a1a1aa'; }
        if (secCrit) secCrit.style.display = 'block';
        if (secXl) secXl.style.display = 'none';
        if (!pldIsRunning && pldVouchersList.length === 0) {
            var qc = document.getElementById('pld-queue-container');
            if (qc) qc.innerHTML = '<div style="color:var(--text-muted);text-align:center;padding:50px 0;">No active download in progress. Configure parameters and click "Start Download".</div>';
        }
    }
}

function pldLoadInitialSettings() {
    if (window.pywebview && pywebview.api) {
        pywebview.api.load_saved_config().then(function(cfg) {
            if (cfg) {
                if (cfg.username) document.getElementById('pld-username').value = cfg.username;
                if (cfg.password) document.getElementById('pld-password').value = cfg.password;
                if (cfg.treasury) {
                    document.getElementById('pld-treasury').value = cfg.treasury;
                    var btn = document.getElementById('pld-treasury-btn');
                    if (btn) btn.textContent = cfg.treasury;
                }
            }
        }).catch(function() {});
    }
}

function pldOpenTreasuryPicker() {
    window._pldTreasuryPicking = true;
    if (typeof openTreasuryPicker === 'function') {
        openTreasuryPicker();
    }
}

function pldBrowseOutputDir() {
    if (window.pywebview && pywebview.api && typeof pywebview.api.select_download_dir === 'function') {
        pywebview.api.select_download_dir().then(function(path) {
            if (path) {
                document.getElementById('pld-output-dir').value = path;
                pldAppendLog('Selected download directory: ' + path, '#38bdf8');
            }
        });
    }
}

function pldBrowseExcelFile() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.select_payroll_excel_file) {
        showToast('Bridge API initializing. Please wait a moment.', 'warning');
        return;
    }

    pywebview.api.select_payroll_excel_file().then(function(res) {
        if (!res || res.cancelled) return;
        if (res.error) {
            showToast('Error selecting file: ' + res.error, 'error');
            return;
        }

        pldLoadedFile = {
            filepath: res.filepath,
            filename: res.filename,
            sheets: res.sheets || [],
            currentSheet: (res.sheets && res.sheets.length > 0) ? res.sheets[0] : ''
        };

        var pathEl = document.getElementById('pld-excel-filepath');
        if (pathEl) {
            pathEl.textContent = res.filename + ' (' + res.filepath + ')';
            pathEl.style.color = '#34d399';
        }

        var sheetCont = document.getElementById('pld-sheet-container');
        var sheetSel = document.getElementById('pld-sheet-select');
        if (sheetCont && sheetSel) {
            if (res.sheets && res.sheets.length > 1) {
                sheetSel.innerHTML = res.sheets.map(function(s) {
                    return '<option value="' + s + '">' + s + '</option>';
                }).join('');
                sheetCont.style.display = 'block';
            } else {
                sheetCont.style.display = 'none';
            }
        }

        pldAppendLog('Loading vouchers from: ' + res.filename + '...', '#38bdf8');
        pldLoadVouchersFromExcel();
    }).catch(function(err) {
        showToast('File selection error: ' + err, 'error');
    });
}

function pldOnSheetSelected(sheet) {
    pldLoadedFile.currentSheet = sheet;
    pldAppendLog('Switched to sheet: ' + sheet + '. Reloading vouchers...', '#38bdf8');
    pldLoadVouchersFromExcel();
}

function pldFilterLoadedVouchers() {
    pldLoadVouchersFromExcel();
}

function pldLoadVouchersFromExcel() {
    if (!pldLoadedFile.filepath) return;
    var filterMh = (document.getElementById('pld-excel-filter-mh').value || '').trim();

    pywebview.api.parse_payroll_voucher_excel(pldLoadedFile.filepath, pldLoadedFile.currentSheet, filterMh).then(function(res) {
        if (!res || res.error) {
            pldAppendLog('Failed to parse vouchers: ' + (res ? res.error : 'Unknown error'), '#f87171');
            return;
        }

        pldVouchersList = res.vouchers || [];
        var badge = document.getElementById('pld-excel-count-badge');
        if (badge) badge.textContent = pldVouchersList.length + ' Vouchers';

        // Auto-populate Treasury if single treasury detected
        if (res.treasuries && res.treasuries.length === 1 && res.treasuries[0]) {
            var tr = res.treasuries[0];
            var trInp = document.getElementById('pld-treasury');
            var trBtn = document.getElementById('pld-treasury-btn');
            if (trInp) trInp.value = tr;
            if (trBtn) trBtn.textContent = 'Treasury ' + tr;
        }

        pldStats.total = pldVouchersList.length;
        pldStats.current = 0;
        pldStats.success = 0;
        pldStats.skipped = 0;
        pldStats.failed = 0;
        pldStats.percent = 0;
        pldUpdateStatsUI(pldStats);

        pldAppendLog('Loaded ' + pldVouchersList.length + ' vouchers from sheet: ' + (pldLoadedFile.currentSheet || 'Default'), '#34d399');
        pldRenderQueueTable();
    }).catch(function(err) {
        pldAppendLog('Parse error: ' + err, '#f87171');
    });
}

function pldRenderQueueTable() {
    var c = document.getElementById('pld-queue-container');
    var statusEl = document.getElementById('pld-queue-status');
    if (!c) return;

    if (!pldVouchersList || pldVouchersList.length === 0) {
        c.innerHTML = '<div style="color:var(--text-muted);text-align:center;padding:50px 0;">No vouchers found in selected sheet.</div>';
        if (statusEl) statusEl.textContent = '0 vouchers';
        return;
    }

    if (statusEl) statusEl.textContent = pldVouchersList.length + ' vouchers queued';

    var html = '<table style="width:100%;border-collapse:collapse;text-align:left;font-size:0.75rem;">' +
        '<thead>' +
            '<tr style="border-bottom:1px solid rgba(255,255,255,0.12);color:var(--text-secondary);">' +
                '<th style="padding:6px 4px;width:35px;">#</th>' +
                '<th style="padding:6px 6px;">Voucher No</th>' +
                '<th style="padding:6px 6px;">Major Head</th>' +
                '<th style="padding:6px 6px;">Treasury</th>' +
                '<th style="padding:6px 6px;">Month/Yr</th>' +
                '<th style="padding:6px 6px;text-align:right;">Amount (₹)</th>' +
                '<th style="padding:6px 6px;text-align:center;width:90px;">Status</th>' +
            '</tr>' +
        '</thead>' +
        '<tbody>';

    pldVouchersList.forEach(function(v, i) {
        var statColor = '#94a3b8';
        var statBg = 'rgba(255,255,255,0.06)';
        if (v.status === 'Success') { statColor = '#34d399'; statBg = 'rgba(16,185,129,0.15)'; }
        else if (v.status === 'Skipped') { statColor = '#fbbf24'; statBg = 'rgba(245,158,11,0.15)'; }
        else if (v.status === 'Failed') { statColor = '#f87171'; statBg = 'rgba(239,68,68,0.15)'; }
        else if (v.status === 'Downloading') { statColor = '#60a5fa'; statBg = 'rgba(59,130,246,0.15)'; }

        var amtStr = v.amount ? parseFloat(v.amount).toLocaleString('en-IN') : '0.00';
        var moYr = String(v.month).padStart(2, '0') + '/' + v.year;

        html += '<tr id="pld-row-' + i + '" style="border-bottom:1px solid rgba(255,255,255,0.04);transition:background 0.2s;">' +
            '<td style="padding:5px 4px;color:var(--text-muted);">' + (i + 1) + '</td>' +
            '<td style="padding:5px 6px;font-weight:700;color:#fff;">' + v.voucher_no + '</td>' +
            '<td style="padding:5px 6px;color:#a78bfa;">' + (v.mh || '-') + '</td>' +
            '<td style="padding:5px 6px;color:var(--text-secondary);">' + (v.treasury || '-') + '</td>' +
            '<td style="padding:5px 6px;color:var(--text-secondary);">' + moYr + '</td>' +
            '<td style="padding:5px 6px;text-align:right;color:#e2e8f0;">' + amtStr + '</td>' +
            '<td style="padding:5px 6px;text-align:center;">' +
                '<span id="pld-status-' + i + '" class="badge" style="background:' + statBg + ';color:' + statColor + ';font-size:0.68rem;padding:2px 6px;border-radius:6px;font-weight:600;">' +
                    (v.status || 'Pending') +
                '</span>' +
            '</td>' +
        '</tr>';
    });

    html += '</tbody></table>';
    c.innerHTML = html;
}

function pldStartDownload(retryFailedOnly) {
    if (!window.pywebview || !pywebview.api) {
        showToast('Bridge API initializing. Please wait a moment.', 'warning');
        return;
    }

    var username = (document.getElementById('pld-username').value || '').trim();
    var password = (document.getElementById('pld-password').value || '').trim();
    var fastHttp = document.getElementById('pld-fast-http').checked;
    var workers = parseInt(document.getElementById('pld-workers').value || '4', 10);
    var keepAlive = document.getElementById('pld-keep-alive').checked;
    var outputDir = (document.getElementById('pld-output-dir').value || '').trim();
    var treasury = (document.getElementById('pld-treasury').value || '').trim();

    if (!username || !password) {
        showToast('Please enter both IFMIS Username and Password!', 'warning');
        return;
    }

    var config = {
        download_mode: pldDownloadMode,
        username: username,
        password: password,
        treasury: treasury,
        fast_http: fastHttp,
        workers: workers,
        keep_alive: keepAlive,
        output_dir: outputDir,
        retry_failed_only: retryFailedOnly
    };

    if (pldDownloadMode === 'excel') {
        if (!pldVouchersList || pldVouchersList.length === 0) {
            showToast('Please select a Voucher Excel file and load vouchers first!', 'warning');
            return;
        }
        config.excel_path = pldLoadedFile.filepath;
        config.sheet_name = pldLoadedFile.currentSheet;
        config.vouchers = pldVouchersList;
    } else {
        var dept = (document.getElementById('pld-dept').value || '').trim();
        var mh = (document.getElementById('pld-mh').value || '').trim();
        var startMonth = parseInt(document.getElementById('pld-start-month').value || '1', 10);
        var startYear = parseInt(document.getElementById('pld-start-year').value || '2025', 10);
        var endMonth = parseInt(document.getElementById('pld-end-month').value || '12', 10);
        var endYear = parseInt(document.getElementById('pld-end-year').value || '2026', 10);

        if (!treasury) {
            showToast('Please select a Treasury Code!', 'warning');
            return;
        }
        if (!dept) {
            showToast('Please enter a Department Code!', 'warning');
            return;
        }
        if (!mh || mh.length !== 4) {
            showToast('Major Head must be exactly 4 digits (e.g. 2406, 2055)!', 'warning');
            return;
        }

        config.dept = dept;
        config.mh = mh;
        config.start_month = startMonth;
        config.start_year = startYear;
        config.end_month = endMonth;
        config.end_year = endYear;
    }

    pldSetRunningState(true);
    pldAppendLog('Starting payroll download (' + (pldDownloadMode === 'excel' ? 'Excel Mode' : 'Parameters Mode') + ')...', '#38bdf8');

    pywebview.api.start_payroll_download(config).then(function(res) {
        if (res && res.error) {
            pldAppendLog('Error starting download: ' + res.error, '#f87171');
            pldSetRunningState(false);
        }
    }).catch(function(err) {
        pldAppendLog('IPC Error: ' + err, '#f87171');
        pldSetRunningState(false);
    });
}

function pldStopDownload() {
    if (window.pywebview && pywebview.api) {
        pldAppendLog('Sending stop signal to payroll downloader...', '#fbbf24');
        pywebview.api.stop_payroll_download().then(function(res) {
            pldAppendLog('Stop signal received by worker.', '#fbbf24');
        });
    }
}

function pldOpenFolder() {
    if (window.pywebview && pywebview.api && typeof pywebview.api.open_payroll_download_folder === 'function') {
        var custom = (document.getElementById('pld-output-dir').value || '').trim();
        pywebview.api.open_payroll_download_folder(custom);
    }
}

async function pldLogoutSession() {
    if (!window.pywebview || !pywebview.api) return;
    var ok = await showConfirmDialog("Logout IFMIS Session", "Safely logout from IFMIS portal and release user session? This frees your user lock immediately on the server.", "Logout", "#dc2626");
    if (ok) {
        pldAppendLog('Sending portal logout request...', '#fbbf24');
        pldSetSessionUI('reauthenticating', 'Logging out...');
        pywebview.api.logout_voucher_session().then(function(res) {
            pldAppendLog('Session logged out successfully from IFMIS portal.', '#34d399');
            pldSetSessionUI('idle', 'Session: Logged Out');
        }).catch(function(err) {
            pldAppendLog('Logout error: ' + err, '#f87171');
            pldSetSessionUI('idle', 'Session: Idle');
        });
    }
}

function pldUpdateSessionStatus() {
    if (window.pywebview && pywebview.api && typeof pywebview.api.get_voucher_session_status === 'function') {
        pywebview.api.get_voucher_session_status().then(function(st) {
            if (st && st.status) {
                var label = st.status === 'active' ? 'Session: Active (Heartbeat ON)' :
                            st.status === 'reauthenticating' ? 'Session: Re-authenticating...' :
                            st.status === 'expired' ? 'Session: Expired' : 'Session: Idle';
                pldSetSessionUI(st.status, label);
            }
        }).catch(function() {});
    }
}

function pldSetSessionUI(status, text) {
    var dot = document.getElementById('pld-session-dot');
    var txt = document.getElementById('pld-session-text');
    var badge = document.getElementById('pld-session-badge');
    if (!dot || !txt) return;
    txt.textContent = text;
    if (status === 'active') {
        dot.style.background = '#10b981';
        dot.style.boxShadow = '0 0 6px #10b981';
        if (badge) { badge.style.borderColor = 'rgba(16,185,129,0.4)'; badge.style.color = '#34d399'; }
    } else if (status === 'reauthenticating') {
        dot.style.background = '#f59e0b';
        dot.style.boxShadow = '0 0 6px #f59e0b';
        if (badge) { badge.style.borderColor = 'rgba(245,158,11,0.4)'; badge.style.color = '#fbbf24'; }
    } else if (status === 'expired') {
        dot.style.background = '#ef4444';
        dot.style.boxShadow = '0 0 6px #ef4444';
        if (badge) { badge.style.borderColor = 'rgba(239,68,68,0.4)'; badge.style.color = '#f87171'; }
    } else {
        dot.style.background = '#94a3b8';
        dot.style.boxShadow = 'none';
        if (badge) { badge.style.borderColor = 'rgba(255,255,255,0.12)'; badge.style.color = '#94a3b8'; }
    }
}

function pldSetRunningState(isRunning) {
    pldIsRunning = isRunning;
    var btnStart = document.getElementById('pld-btn-start');
    var btnStop = document.getElementById('pld-btn-stop');
    var btnRetry = document.getElementById('pld-btn-retry');
    if (btnStart) btnStart.disabled = isRunning;
    if (btnStop) btnStop.disabled = !isRunning;
    if (btnRetry) btnRetry.disabled = isRunning;

    var statusEl = document.getElementById('pld-queue-status');
    if (statusEl) {
        statusEl.textContent = isRunning ? '⚡ Downloading in progress...' : 'Idle — Ready';
        statusEl.style.color = isRunning ? '#10b981' : 'var(--text-muted)';
    }
}

function pldUpdateStatsUI(stats) {
    var elCur = document.getElementById('pld-stat-current');
    var elTot = document.getElementById('pld-stat-total');
    var elOk = document.getElementById('pld-stat-ok');
    var elSkip = document.getElementById('pld-stat-skip');
    var elFail = document.getElementById('pld-stat-fail');
    var elPct = document.getElementById('pld-stat-pct');
    var bar = document.getElementById('pld-progress-bar');

    if (elCur) elCur.textContent = stats.current;
    if (elTot) elTot.textContent = stats.total;
    if (elOk) elOk.textContent = stats.success;
    if (elSkip) elSkip.textContent = stats.skipped;
    if (elFail) elFail.textContent = stats.failed;
    if (elPct) elPct.textContent = stats.percent + '%';
    if (bar) bar.style.width = stats.percent + '%';
}

function pldAppendLog(msg, color) {
    var c = document.getElementById('pld-console-logs');
    if (!c) return;
    var d = document.createElement('div');
    var timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    d.textContent = '[' + timeStr + '] ' + msg;
    if (color) d.style.color = color;
    c.appendChild(d);
    c.scrollTop = c.scrollHeight;
}

function pldClearLogs() {
    var c = document.getElementById('pld-console-logs');
    if (c) c.innerHTML = '';
}

function pldCopyLogs() {
    var c = document.getElementById('pld-console-logs');
    if (!c) return;
    var text = c.innerText || c.textContent || '';
    if (!text.trim()) {
        if (typeof showToast === 'function') showToast('Logs are empty!', 'info');
        return;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function() {
            var btn = document.getElementById('pld-copy-logs-btn');
            if (btn) {
                var orig = btn.innerHTML;
                btn.innerHTML = '✅ Copied!';
                setTimeout(function() { btn.innerHTML = orig; }, 2000);
            }
            if (typeof showToast === 'function') showToast('Logs copied to clipboard', 'success');
        }).catch(function() {
            pldFallbackCopyText(text);
        });
    } else {
        pldFallbackCopyText(text);
    }
}

function pldFallbackCopyText(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    try {
        document.execCommand('copy');
        var btn = document.getElementById('pld-copy-logs-btn');
        if (btn) {
            var orig = btn.innerHTML;
            btn.innerHTML = '✅ Copied!';
            setTimeout(function() { btn.innerHTML = orig; }, 2000);
        }
        if (typeof showToast === 'function') showToast('Logs copied to clipboard', 'success');
    } catch (e) {
        if (typeof showToast === 'function') showToast('Failed to copy logs', 'error');
    }
    document.body.removeChild(ta);
}

// ── Bridge Callbacks Dispatched from Python ──────────────────────────────
window.onPayrollDownloaderLog = function(data) {
    if (data && data.text) {
        pldAppendLog(data.text, data.color || '#cbd5e1');
    }
};

window.onPayrollDownloaderProgress = function(stats) {
    if (!stats) return;
    pldStats = stats;
    pldUpdateStatsUI(stats);

    if (stats.current_voucher) {
        var qStatus = document.getElementById('pld-queue-status');
        if (qStatus) qStatus.textContent = 'Processing: ' + stats.current_voucher;
    }
};

window.onPayrollDownloaderItemUpdated = function(item) {
    if (!item) return;
    var badge = document.getElementById('pld-status-' + item.index);
    var row = document.getElementById('pld-row-' + item.index);
    if (!badge) return;

    badge.textContent = item.status;
    if (item.status === 'Success') {
        badge.style.background = 'rgba(16,185,129,0.18)';
        badge.style.color = '#34d399';
    } else if (item.status === 'Skipped') {
        badge.style.background = 'rgba(245,158,11,0.18)';
        badge.style.color = '#fbbf24';
    } else if (item.status === 'Failed') {
        badge.style.background = 'rgba(239,68,68,0.18)';
        badge.style.color = '#f87171';
    } else if (item.status === 'Downloading') {
        badge.style.background = 'rgba(59,130,246,0.18)';
        badge.style.color = '#60a5fa';
    }
    if (row && item.status === 'Downloading') {
        row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
};

window.onPayrollDownloaderState = function(state) {
    if (state && typeof state.isRunning === 'boolean') {
        pldSetRunningState(state.isRunning);
    }
};

window.onPayrollDownloaderFinished = function(data) {
    pldSetRunningState(false);
    if (data) {
        pldAppendLog('🏁 ' + (data.title || 'Completed') + ': ' + (data.message || ''), '#34d399');
        if (typeof showToast === 'function') {
            showToast('✅ ' + data.title + ': ' + data.message, 'success', 3500);
        }
    }
};

setInterval(pldUpdateSessionStatus, 15000);
