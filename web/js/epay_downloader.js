/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — E-Payment Status Downloader UI
   Handles E-Payment automation preloading, logs, and progress bars
   ═══════════════════════════════════════════════════════════════ */

var epayCheckedRows = [];
var epayIsRunning = false;
var epayIsPaused = false;

function initEpayDownloader() {
    var panel = document.getElementById('panel-epay-downloader');
    if (!panel) return;
    
    panel.innerHTML =
        /* ── Header ── */
        '<div style="display:flex;align-items:center;gap:14px;padding-bottom:14px;border-bottom:1px solid var(--border-color);margin-bottom:14px;flex-shrink:0;">' +
            '<img src="assets/Icon.png" alt="TI Studio Pro" style="width:40px;height:40px;border-radius:8px;" onerror="this.style.display=\'none\'" />' +
            '<div>' +
                '<div style="font-weight:700;color:var(--accent);font-size:1rem;">E-Payment Status Downloader</div>' +
                '<div style="font-size:0.78rem;color:var(--text-secondary);">Direct IFMIS E-Payment Transaction Verification</div>' +
                '<div style="font-size:0.7rem;color:var(--text-muted);"><span class="text-accent">Version 3.5.2</span></div>' +
            '</div>' +
        '</div>' +
 
        /* ── 3-Column Body ── */
        '<div style="display:flex;gap:16px;flex:1;min-height:0;">' +
 
            /* ════ LEFT COLUMN: Download Controls ════ */
            '<div style="width:280px;min-width:280px;display:flex;flex-direction:column;gap:14px;overflow-y:auto;">' +
 
                /* Download Parameters Card */
                '<div class="dl-card">' +
                    '<div class="dl-card-title">Download Parameters</div>' +
                    '<div class="dl-field" style="font-size:0.8rem;color:var(--text-secondary);margin-bottom:10px;">Direct HTTP Multi-Download engine using parallel worker threads.</div>' +
                    '<div style="display:flex;flex-direction:column;gap:6px;margin-top:6px;">' +
                        '<label for="epay-workers-select" style="font-size:0.8rem;color:var(--text-primary);font-weight:600;">Parallel Worker Threads:</label>' +
                        '<select id="epay-workers-select" style="padding:7px 10px;font-size:0.84rem;width:100%;cursor:pointer;">' +
                            '<option value="1">1 Worker (Sequential)</option>' +
                            '<option value="2">2 Workers</option>' +
                            '<option value="5" selected>5 Workers (Balanced - Recommended)</option>' +
                            '<option value="10">10 Workers</option>' +
                            '<option value="15">15 Workers (Fast)</option>' +
                            '<option value="20">20 Workers (High Speed)</option>' +
                            '<option value="25">25 Workers (Turbo)</option>' +
                            '<option value="30">30 Workers (Max Speed)</option>' +
                        '</select>' +
                    '</div>' +
                '</div>' +
 
                /* Action buttons */
                '<button class="btn btn-primary" id="epay-btn-start" style="width:100%;padding:12px;margin-bottom:6px;justify-content:center;" onclick="handleEpayStartClick()">▶ Start Download</button>' +
                '<button class="btn btn-secondary" id="epay-btn-stop" style="width:100%;padding:12px;margin-bottom:6px;display:none;justify-content:center;" onclick="stopEpayDownloadAutomation()">🛑 Stop Download</button>' +
                '<button class="btn btn-primary" id="epay-btn-analyze" style="width:100%;padding:12px;margin-bottom:6px;justify-content:center;background:linear-gradient(135deg, #dc2626 0%, #b91c1c 100%);border-color:#b91c1c;color:#fff;font-weight:600;display:flex;align-items:center;gap:6px;" onclick="startEpayAnalysis()">🚨 E-Payment Analysis</button>' +
                '<button class="btn btn-secondary" style="width:100%;padding:12px;justify-content:center;" onclick="navigate(\'analyser\')">← Back to Analyser</button>' +
 
            '</div>' +
 
            /* ════ CENTER COLUMN: Stats + Records List ════ */
            '<div style="flex:1;display:flex;flex-direction:column;min-width:0;">' +
 
                /* Stats Bar */
                '<div style="flex-shrink:0;margin-bottom:10px;">' +
                    '<div style="display:flex;align-items:center;gap:20px;margin-bottom:6px;">' +
                        '<span style="font-size:0.84rem;color:var(--text-primary);font-weight:500;">Downloaded: <b id="epay-stat-ok" style="color:var(--success);font-weight:700;">0</b></span>' +
                        '<span style="font-size:0.84rem;color:var(--text-primary);font-weight:500;">Skipped: <b id="epay-stat-skip" style="color:var(--warning);font-weight:700;">0</b></span>' +
                        '<span style="font-size:0.84rem;color:var(--text-primary);font-weight:500;">Failed: <b id="epay-stat-fail" style="color:var(--danger);font-weight:700;">0</b></span>' +
                        '<div style="flex:1;"></div>' +
                        '<span id="epay-progress-pct" style="font-size:0.84rem;color:var(--text-primary);font-weight:700;">0%</span>' +
                    '</div>' +
                    '<div class="progress-bar-container" style="width:100%;margin:0;">' +
                        '<div id="epay-progress-bar" class="progress-bar-fill" style="width:0%"></div>' +
                    '</div>' +
                '</div>' +
 
                /* Records List Card */
                '<div class="dl-card" style="flex:1;display:flex;flex-direction:column;min-height:0;">' +
                    '<div class="dl-card-title">Data to Download</div>' +
                    '<div id="epay-list-container" class="dl-ddo-list" style="flex:1;overflow-y:auto;text-align:left;padding:12px;">' +
                        '<!-- Dynamically populated -->' +
                    '</div>' +
                '</div>' +
 
            '</div>' +
 
            /* ════ RIGHT COLUMN: Execution Logs ════ */
            '<div style="width:360px;min-width:360px;display:flex;flex-direction:column;min-height:0;">' +
                '<div class="dl-card" style="flex:1;display:flex;flex-direction:column;min-height:0;padding-bottom:12px;">' +
                    '<div class="dl-card-title">Execution Log</div>' +
                    '<div id="epay-logs" style="flex:1;background:#0d1117;border:1px solid #30363d;border-radius:8px;padding:14px;font-family:\'Consolas\',monospace;font-size:0.75rem;line-height:1.6;overflow-y:auto;white-space:pre-wrap;text-align:left;color:#cbd5e1;user-select:text;">' +
                        'System ready.\n' +
                    '</div>' +
                '</div>' +
            '</div>' +
 
        '</div>';
}

var epayDownloadConfig = null;

function loadEpayVouchersForDownload(configOrRows) {
    if (configOrRows && typeof configOrRows === 'object' && !Array.isArray(configOrRows)) {
        epayDownloadConfig = configOrRows;
        epayCheckedRows = configOrRows.checkedRows || configOrRows.sampleRows || [];
    } else {
        epayDownloadConfig = { all_flagged: false, checkedRows: configOrRows || [] };
        epayCheckedRows = configOrRows || [];
    }
    
    // Reset stats
    document.getElementById('epay-stat-ok').textContent = '0';
    document.getElementById('epay-stat-skip').textContent = '0';
    document.getElementById('epay-stat-fail').textContent = '0';
    document.getElementById('epay-progress-pct').textContent = '0%';
    document.getElementById('epay-progress-bar').style.width = '0%';
    
    var logsEl = document.getElementById('epay-logs');
    if (logsEl) {
        if (epayDownloadConfig.all_flagged) {
            var totalAcc = epayDownloadConfig.totalAccounts || epayCheckedRows.length;
            var totalVch = epayDownloadConfig.totalVouchers || 0;
            var label = 'All ' + totalAcc.toLocaleString() + ' Flagged Accounts';
            if (totalVch > 0) label += ' (' + totalVch.toLocaleString() + ' Detail Vouchers)';
            logsEl.innerHTML = '<span style="color:#34d399;font-weight:bold;">Dataset loaded: ' + label + '</span>\n';
        } else {
            logsEl.innerHTML = '<span style="color:#34d399;font-weight:bold;">Records loaded: ' + epayCheckedRows.length + ' selected items</span>\n';
        }
    }
    
    // Build records list UI (virtual preview up to 100 items to keep DOM instant)
    var container = document.getElementById('epay-list-container');
    if (container) {
        var html = '';
        if (epayDownloadConfig.all_flagged) {
            var totalAcc = epayDownloadConfig.totalAccounts || epayCheckedRows.length;
            var totalVch = epayDownloadConfig.totalVouchers || 0;
            html += '<div style="padding:10px 12px;margin-bottom:8px;border-radius:6px;background:rgba(59,130,246,0.12);border:1px solid rgba(59,130,246,0.3);color:var(--accent);font-size:0.85rem;font-weight:600;">' +
                        '📦 Queued for Download: All ' + totalAcc.toLocaleString() + ' flagged accounts' + (totalVch > 0 ? (' with ' + totalVch.toLocaleString() + ' detail vouchers') : '') + ' will be processed.' +
                    '</div>';
        } else {
            html += '<div style="padding:10px 12px;margin-bottom:8px;border-radius:6px;background:rgba(16,185,129,0.12);border:1px solid rgba(16,185,129,0.3);color:var(--success);font-size:0.85rem;font-weight:600;">' +
                        '🎯 Queued for Download: ' + epayCheckedRows.length.toLocaleString() + ' selected records will be processed.' +
                    '</div>';
        }

        var previewItems = epayCheckedRows.slice(0, 100);
        previewItems.forEach(function(row, idx) {
            var account = "";
            var beneficiary = "";
            var amount = "";
            
            Object.keys(row).forEach(function(key) {
                var kLow = key.toLowerCase().replace(/[^a-z0-9]/g, "");
                if (kLow.indexOf("account") !== -1 || kLow === "accno" || kLow === "bankaccount" || kLow === "ac") {
                    account = row[key];
                }
                if (kLow.indexOf("beneficiary") !== -1 || kLow === "name" || kLow.indexOf("party") !== -1) {
                    beneficiary = row[key];
                }
                if (kLow.indexOf("amount") !== -1 || kLow === "amt" || kLow === "gross" || kLow === "net") {
                    amount = row[key];
                }
            });
            
            if (!account) {
                Object.keys(row).forEach(function(key) {
                    var valStr = String(row[key]).trim();
                    if (/^\d{9,18}$/.test(valStr)) {
                        account = valStr;
                    }
                });
            }
            
            var key = account || "Row " + (idx + 1);
            if (beneficiary) key = beneficiary + " (" + (account || "N/A") + ")";
            if (amount) key += " - ₹" + Number(amount).toLocaleString('en-IN');
            
            html += '<div style="padding:7px 0;border-bottom:1px solid var(--border-color);font-size:0.82rem;color:var(--text-primary);font-weight:500;">' +
                        '<span style="color:var(--success);margin-right:6px;font-weight:bold;">✔</span> ' + _escHtml(key) +
                    '</div>';
        });

        if (epayCheckedRows.length > 100 || epayDownloadConfig.all_flagged) {
            html += '<div style="padding:8px 0;color:var(--text-muted);font-size:0.8rem;text-align:center;">' +
                        '... preview showing first ' + previewItems.length + ' vouchers ...' +
                    '</div>';
        }

        container.innerHTML = html || '<div class="text-muted">No records preloaded.</div>';
    }
    
    // Open inside a browser-style tab
    switchTab('epay_downloader');
}

async function handleEpayStartClick() {
    if (!epayIsRunning) {
        await startEpayDownloadAutomation();
    } else {
        if (!epayIsPaused) {
            await pauseEpayDownloadAutomation();
        } else {
            await resumeEpayDownloadAutomation();
        }
    }
}

async function startEpayDownloadAutomation() {
    if (epayIsRunning) return;
    
    var isAll = epayDownloadConfig && epayDownloadConfig.all_flagged;
    if (!isAll && epayCheckedRows.length === 0) {
        showToast('No records selected to verify', 'error');
        return;
    }
    
    var minAmt = 0;
    var amtPromptText = isAll ? 
        "Enter minimum amount threshold (₹) to download reports for all flagged records (Enter 0 for ALL):" :
        "Downloading " + epayCheckedRows.length + " selected records.\n\nEnter minimum amount threshold (₹) if you wish to filter (Enter 0 to process all selected):";
    var amtStr = await showPromptDialog('E-Payment Amount Filter', amtPromptText, '0');
    if (amtStr === null) return; // User cancelled
    minAmt = parseFloat(amtStr.replace(/,/g, '')) || 0;
    
    var workersSelect = document.getElementById('epay-workers-select');
    var maxWorkers = workersSelect ? (parseInt(workersSelect.value, 10) || 5) : 5;

    // Set UI to running
    epayIsRunning = true;
    epayIsPaused = false;
    
    var startBtn = document.getElementById('epay-btn-start');
    if (startBtn) {
        startBtn.textContent = '⏸ Pause Download';
    }
    
    var stopBtn = document.getElementById('epay-btn-stop');
    if (stopBtn) stopBtn.style.display = 'block';
    
    var downloadPayload = isAll ? { all_flagged: true } : epayCheckedRows;

    try {
        var result = await pywebview.api.start_epay_download(currentFlag, downloadPayload, minAmt, maxWorkers);
        if (result && result.error) {
            showToast('Failed to start: ' + result.error, 'error');
            resetEpayUI();
        }
    } catch(e) {
        showToast('Error: ' + e, 'error');
        resetEpayUI();
    }
}

async function pauseEpayDownloadAutomation() {
    if (!epayIsRunning || epayIsPaused) return;
    
    showToast('Pausing downloads...', 'info');
    try {
        var res = await pywebview.api.pause_epay_download();
        if (res && res.error) {
            showToast('Pause failed: ' + res.error, 'error');
            return;
        }
        epayIsPaused = true;
        var btn = document.getElementById('epay-btn-start');
        if (btn) {
            btn.textContent = '▶ Resume Download';
        }
    } catch(e) {
        showToast('Error pausing: ' + e, 'error');
    }
}

async function resumeEpayDownloadAutomation() {
    if (!epayIsRunning || !epayIsPaused) return;
    
    showToast('Resuming downloads...', 'info');
    try {
        var res = await pywebview.api.resume_epay_download();
        if (res && res.error) {
            showToast('Resume failed: ' + res.error, 'error');
            return;
        }
        epayIsPaused = false;
        var btn = document.getElementById('epay-btn-start');
        if (btn) {
            btn.textContent = '⏸ Pause Download';
        }
    } catch(e) {
        showToast('Error resuming: ' + e, 'error');
    }
}

async function stopEpayDownloadAutomation() {
    showToast('Stopping E-Payment downloader...', 'info');
    try {
        await pywebview.api.stop_epay_download();
    } catch(e) {}
    resetEpayUI();
}

function resetEpayUI() {
    epayIsRunning = false;
    epayIsPaused = false;
    var startBtn = document.getElementById('epay-btn-start');
    if (startBtn) {
        startBtn.textContent = '▶ Start Download';
        startBtn.style.display = 'block';
    }
    var stopBtn = document.getElementById('epay-btn-stop');
    if (stopBtn) stopBtn.style.display = 'none';
}

/* ── Python Listeners ── */
function onEpayLog(data) {
    var logs = document.getElementById('epay-logs');
    if (logs && data && data.text) {
        var span = document.createElement('span');
        span.textContent = data.text + '\n';
        var col = data.color;
        if (!col || col === 'var(--text-primary)' || col === 'var(--text-secondary)' || col === '#0f172a' || col === '#1e293b' || col === '#111827' || col === 'black') {
            col = '#cbd5e1';
        }
        span.style.color = col;
        logs.appendChild(span);
        logs.scrollTop = logs.scrollHeight;
    }
}

function onEpayStats(data) {
    if (!data) return;
    var elOk = document.getElementById('epay-stat-ok');
    if (elOk && data.success !== undefined) elOk.textContent = data.success;
    var elSkip = document.getElementById('epay-stat-skip');
    if (elSkip && data.skipped !== undefined) elSkip.textContent = data.skipped;
    var elFail = document.getElementById('epay-stat-fail');
    if (elFail && data.failed !== undefined) elFail.textContent = data.failed;
    if (data.progress !== undefined) {
        var pct = Math.round(data.progress);
        var elPct = document.getElementById('epay-progress-pct');
        if (elPct) elPct.textContent = pct + '%';
        var elBar = document.getElementById('epay-progress-bar');
        if (elBar) elBar.style.width = pct + '%';
    }
    if (data.current !== undefined && data.processed !== undefined && data.total !== undefined) {
        if (data.processed >= data.total && data.total > 0 && epayIsRunning) {
            showToast('E-Payment status download completed! You can now click E-Payment Analysis.', 'success');
            resetEpayUI();
            var anzBtn = document.getElementById('epay-btn-analyze');
            if (anzBtn) {
                anzBtn.style.boxShadow = '0 0 15px rgba(220, 38, 38, 0.8)';
            }
        }
    }
}

function onEpayFinishedMsg(data) {
    if (!data) return;
    showToast(data.message || 'Completed!', 'success');
    resetEpayUI();
}

function onEpayErrorMsg(data) {
    if (!data) return;
    showToast(data.message || 'Verification failed!', 'error');
    resetEpayUI();
}

// Bind to window initialization
window.addEventListener('pywebviewready', function() {
    initEpayDownloader();
});
