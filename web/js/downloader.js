/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — POL Downloader UI
   Matches original PySide6 n5.py ReportAutomationGUI layout:
   Left: Login + Download Params | Center: DDO Checklist | Right: Log
   ═══════════════════════════════════════════════════════════════ */

var dlDDOList = [];         // [{code, name, checked}]
var dlExcelTasks = null;
var dlIsRunning = false;
var dlIsPaused = false;
var dlStats = { downloaded: 0, skipped: 0, failed: 0 };

function initDownloader() {
    var panel = document.getElementById('panel-downloader');
    if (!panel) return;
    panel.innerHTML =
        /* ── Header ── */
        '<div style="display:flex;align-items:center;justify-content:space-between;padding-bottom:14px;border-bottom:1px solid var(--border-color);margin-bottom:14px;flex-shrink:0;">' +
            '<div style="display:flex;align-items:center;gap:14px;">' +
                '<img src="assets/cag_logo.png" alt="CAG" style="width:40px;height:40px;border-radius:8px;" onerror="this.style.display=\'none\'" />' +
                '<div>' +
                    '<div style="font-weight:700;color:var(--accent);font-size:1rem;">POL Downloader</div>' +
                    '<div style="font-size:0.78rem;color:var(--text-secondary);">Automated IFMIS Payment Order List Downloader</div>' +
                    '<div style="font-size:0.7rem;color:var(--text-muted);"><span class="text-accent">Version 3.5.2</span></div>' +
                '</div>' +
            '</div>' +
            '<div style="display:flex;align-items:center;gap:10px;">' +
                '<div id="dl-session-badge" style="display:inline-flex;align-items:center;gap:6px;padding:4px 12px;border-radius:14px;font-size:0.75rem;font-weight:600;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);color:#94a3b8;">' +
                    '<span id="dl-session-dot" style="width:8px;height:8px;border-radius:50%;background:#94a3b8;transition:all 0.3s ease;"></span>' +
                    '<span id="dl-session-text">Session: Idle</span>' +
                '</div>' +
                '<button class="btn btn-sm" id="dl-logout-btn" onclick="dlLogoutSession()" style="background:#334155;color:#e2e8f0;border:1px solid #475569;font-size:0.75rem;padding:5px 12px;border-radius:6px;cursor:pointer;" title="Safely release IFMIS user session to prevent 5-minute login lock">' +
                    '🚪 Logout Session' +
                '</button>' +
            '</div>' +
        '</div>' +

        /* ── 3-Column Body ── */
        '<div style="display:flex;gap:16px;flex:1;min-height:0;">' +

            /* ════ LEFT COLUMN: Login + Download Params ════ */
            '<div style="width:280px;min-width:280px;display:flex;flex-direction:column;gap:14px;overflow-y:auto;">' +

                /* Login Credentials Card */
                '<div class="dl-card">' +
                    '<div class="dl-card-title">Login Credentials</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">Username:</label>' +
                        '<input type="text" id="dl-operator" placeholder="Operator ID" class="dl-input" />' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">Password:</label>' +
                        '<input type="password" id="dl-password" placeholder="Password" class="dl-input" />' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">Treasury:</label>' +
                        '<button class="dl-treasury-btn" id="dl-treasury-btn" onclick="openTreasuryPicker()">Select Treasury</button>' +
                        '<input type="hidden" id="dl-treasury" value="" />' +
                    '</div>' +
                    '<div style="display:flex;gap:8px;margin-top:6px;">' +
                        '<button class="btn btn-sm" id="dl-fetch-ifms-btn" style="flex:1;background:var(--success);color:#fff;font-size:0.75rem;" onclick="fetchDDOFromIFMS()">Fetch DDO from IFMS</button>' +
                        '<button class="btn btn-sm" id="dl-fetch-local-btn" style="flex:1;background:var(--accent);color:#fff;font-size:0.75rem;" onclick="fetchLocalDDO()">Fetch Local DDO</button>' +
                    '</div>' +
                '</div>' +

                /* Download Parameters Card */
                '<div class="dl-card">' +
                    '<div class="dl-card-title">Download Parameters</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">From Date:</label>' +
                        '<input type="date" id="dl-date-from" class="dl-input" />' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">To Date:</label>' +
                        '<input type="date" id="dl-date-to" class="dl-input" />' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">Type:</label>' +
                        '<select id="dl-type" class="dl-input">' +
                            '<option value="Non-SNA">Non-SNA</option>' +
                            '<option value="SNA">SNA</option>' +
                        '</select>' +
                    '</div>' +
                    '<div class="dl-field">' +
                        '<label class="dl-label">Speed (Threads):</label>' +
                        '<input type="number" id="dl-threads" value="2" min="1" max="5" class="dl-input" />' +
                    '</div>' +
                    '<div style="margin-top:8px;">' +
                        '<label style="display:flex;align-items:center;gap:8px;font-size:0.78rem;color:var(--text-primary);cursor:pointer;">' +
                            '<input type="checkbox" id="dl-keep-alive" checked style="accent-color:#10b981;" />' +
                            '<span>Keep Session Alive / Heartbeat ON</span>' +
                        '</label>' +
                    '</div>' +
                '</div>' +

                /* Excel Batch Input Card */
                '<div class="dl-card" id="dl-excel-card" style="margin-top:14px;">' +
                    '<div class="dl-card-title">Excel Batch Input</div>' +
                    '<div style="display:flex;gap:6px;">' +
                        '<button class="btn btn-sm" style="flex:1;background:var(--accent);color:#fff;font-size:0.78rem;padding:7px;border-radius:6px;" onclick="loadExcelInputFile()">📂 Browse Excel File</button>' +
                        '<button class="btn btn-sm" id="dl-excel-clear-btn" style="width:32px;background:var(--danger);color:#fff;font-size:0.78rem;padding:7px;border-radius:6px;" onclick="clearExcelInput()" title="Clear loaded Excel" disabled>✕</button>' +
                    '</div>' +
                    '<div id="dl-excel-status" style="font-size:0.73rem;color:var(--text-muted);margin-top:6px;display:none;"></div>' +
                '</div>' +

            '</div>' +

            /* ════ CENTER COLUMN: Stats + DDO Checklist ════ */
            '<div style="flex:1;display:flex;flex-direction:column;min-width:0;">' +

                /* Stats Bar: all on ONE line, progress bar below spanning full width */
                '<div style="flex-shrink:0;margin-bottom:10px;">' +
                    '<div style="display:flex;align-items:center;gap:20px;margin-bottom:5px;">' +
                        '<span style="font-size:0.82rem;">Downloaded: <b id="dl-stat-ok" class="text-accent">0</b></span>' +
                        '<span style="font-size:0.82rem;">Skipped: <b id="dl-stat-skip" style="color:var(--warning);">0</b></span>' +
                        '<span style="font-size:0.82rem;">Failed: <b id="dl-stat-fail" class="text-danger">0</b></span>' +
                        '<div style="flex:1;"></div>' +
                        '<span id="dl-progress-pct" style="font-size:0.8rem;color:var(--text-muted);">0%</span>' +
                    '</div>' +
                    '<div class="progress-bar-container" style="width:100%;margin:0;">' +
                        '<div id="dl-progress-bar" class="progress-bar-fill" style="width:0%"></div>' +
                    '</div>' +
                '</div>' +

                /* DDO Checklist Card */
                '<div class="dl-card" style="flex:1;display:flex;flex-direction:column;min-height:0;">' +
                    '<div class="dl-card-title">Checklist DDOs</div>' +
                    /* Search at top */
                    '<input type="text" id="dl-ddo-search" placeholder="Search Fetched DDOs..." class="dl-input" style="margin-bottom:8px;flex-shrink:0;" oninput="filterDDOList()" />' +
                    /* Select All row below search */
                    '<div id="dl-select-all-row" style="display:flex;align-items:center;gap:6px;margin-bottom:8px;flex-shrink:0;">' +
                        '<label style="display:flex;align-items:center;gap:4px;cursor:pointer;font-size:0.82rem;font-weight:700;">' +
                            '<input type="checkbox" id="dl-select-all" onchange="toggleAllDDOs(this.checked)" /> SELECT ALL' +
                        '</label>' +
                        '<span id="dl-ddo-count" style="font-size:0.78rem;color:var(--accent);">(0 selected)</span>' +
                    '</div>' +
                    /* DDO List at bottom, scrollable, takes remaining height */
                    '<div id="dl-ddo-list" style="flex:1;overflow-y:auto;background:var(--bg-primary);border:1px solid var(--border-color);border-radius:6px;padding:4px;min-height:0;">' +
                        '<p class="text-accent" style="text-align:center;padding:20px;font-size:0.82rem;">Click \'Fetch DDO from IFMS\' to load list.</p>' +
                    '</div>' +
                '</div>' +

            '</div>' +

            /* ════ RIGHT COLUMN: Execution Log ════ */
            '<div style="flex:1;display:flex;flex-direction:column;min-width:0;">' +
                '<div class="dl-card" style="flex:1;display:flex;flex-direction:column;min-height:0;">' +
                    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
                        '<div class="dl-card-title" style="margin-bottom:0;">Execution Log</div>' +
                        '<div style="display:flex;align-items:center;gap:6px;">' +
                            '<button id="dl-copy-logs-btn" class="btn btn-sm" onclick="dlCopyLogs()" style="background:#27272a;border:1px solid #3f3f46;color:#e4e4e7;cursor:pointer;font-size:0.72rem;padding:2px 8px;border-radius:4px;" title="Copy all logs to clipboard">📋 Copy Logs</button>' +
                            '<button class="btn btn-sm" onclick="dlClearLogs()" style="background:#27272a;border:1px solid #3f3f46;color:#a1a1aa;cursor:pointer;font-size:0.72rem;padding:2px 8px;border-radius:4px;" title="Clear log window">🗑 Clear</button>' +
                        '</div>' +
                    '</div>' +
                    '<div id="dl-log" style="flex:1;overflow-y:auto;background:var(--bg-primary);border:1px solid var(--border-color);border-radius:6px;padding:10px;font-family:\'Consolas\',\'Courier New\',monospace;font-size:0.76rem;user-select:text;-webkit-user-select:text;cursor:text;">' +
                    '</div>' +
                '</div>' +
            '</div>' +

        '</div>' +

        /* ── Bottom Action Bar ── */
        '<div style="display:flex;gap:10px;padding-top:12px;border-top:1px solid var(--border-color);margin-top:12px;flex-shrink:0;">' +
            '<button class="btn btn-primary" id="dl-start-btn" style="flex:2;" onclick="startDownload()">Waiting for DDO Fetch...</button>' +
            '<button class="btn btn-danger" id="dl-stop-btn" style="flex:1;" onclick="stopDownload()">Stop</button>' +
            '<button class="btn btn-secondary" id="dl-retry-btn" style="flex:1;" onclick="retryFailed()">Retry Failed (0)</button>' +
            '<button class="btn btn-secondary" id="dl-rerun-skipped-btn" style="flex:1;background:var(--warning);color:#000;" onclick="retrySkipped()">Re-run Skipped</button>' +
            '<button class="btn btn-secondary" id="dl-open-folder-btn" style="flex:1;" onclick="dlOpenFolder()" title="Open POL Downloads Folder">📂 Open Downloads</button>' +
        '</div>';

    // Load saved credentials & check session status
    loadDownloaderCredentials();
    dlUpdateSessionStatus();
}

/* ── Treasury Picker ──────────────────────────────────────── */
async function openTreasuryPicker() {
    try {
        var treasuries = await pywebview.api.get_treasury_list();
        if (!treasuries || typeof treasuries !== 'object') return;

        var keys = Object.keys(treasuries);
        var html = '<div style="max-height:400px;overflow-y:auto;">';
        html += '<input type="text" id="treasury-search" placeholder="Search treasury..." class="dl-input" style="margin-bottom:8px;position:sticky;top:0;" oninput="filterTreasuryPicker()" />';
        html += '<div id="treasury-picker-list">';
        keys.forEach(function(code) {
            html += '<div class="dl-picker-item" data-code="' + code + '" onclick="selectTreasury(\'' + code + '\',\'' + _escHtml(treasuries[code]) + '\')">' +
                '<b>' + code + '</b> - ' + _escHtml(treasuries[code]) +
            '</div>';
        });
        html += '</div></div>';

        document.getElementById('flag-settings-title').textContent = 'Select Treasury';
        document.getElementById('flag-settings-body').innerHTML = html;
        document.querySelector('#flag-settings-modal .modal-footer').style.display = 'none';
        document.getElementById('flag-settings-modal').style.display = 'flex';
    } catch(e) { showToast('Error loading treasuries: ' + e, 'error'); }
}

function filterTreasuryPicker() {
    var search = (document.getElementById('treasury-search').value || '').toLowerCase();
    document.querySelectorAll('#treasury-picker-list .dl-picker-item').forEach(function(el) {
        el.style.display = el.textContent.toLowerCase().indexOf(search) !== -1 ? '' : 'none';
    });
}

function selectTreasury(code, name) {
    if (window._pldTreasuryPicking || (typeof currentPanel !== 'undefined' && currentPanel === 'payroll_downloader')) {
        window._pldTreasuryPicking = false;
        var pldInput = document.getElementById('pld-treasury');
        var pldBtn = document.getElementById('pld-treasury-btn');
        if (pldInput) pldInput.value = code;
        if (pldBtn) {
            pldBtn.textContent = code + '-' + name;
            pldBtn.title = code + ' - ' + name;
        }
        var modal = document.getElementById('flag-settings-modal');
        if (modal) modal.style.display = 'none';
        var ftr = document.querySelector('#flag-settings-modal .modal-footer');
        if (ftr) ftr.style.display = '';
        return;
    }

    document.getElementById('dl-treasury').value = code;
    document.getElementById('dl-treasury-btn').textContent = code + '-' + name;
    document.getElementById('dl-treasury-btn').title = code + ' - ' + name;
    document.getElementById('flag-settings-modal').style.display = 'none';
    document.querySelector('#flag-settings-modal .modal-footer').style.display = '';
    
    // Auto-select SNA for CTB Treasury
    var isCTB = (code || '').toUpperCase().indexOf('CTB') !== -1 || (code || '').indexOf('054') !== -1 || (name || '').toUpperCase().indexOf('CTB') !== -1;
    var typeEl = document.getElementById('dl-type');
    if (typeEl) {
        if (isCTB) {
            typeEl.value = '0'; // SNA
            typeEl.disabled = true; // Lock to SNA for CTB
            addLogEntry('CTB Treasury selected — Bill Type automatically set to SNA.', 'var(--accent)');
        } else {
            typeEl.disabled = false;
        }
    }

    // Clear previous DDO selection
    dlDDOList = [];
    renderDDOList();
    var selectAllCb = document.getElementById('dl-select-all');
    if (selectAllCb) selectAllCb.checked = false;
    updateStartButton();
    
    addLogEntry('Treasury selected: ' + code + ' - ' + name, 'var(--accent)');
}

/* ── DDO Fetching ─────────────────────────────────────────── */
async function fetchDDOFromIFMS() {
    var treasury = document.getElementById('dl-treasury').value;
    var operator = document.getElementById('dl-operator').value.trim();
    var password = document.getElementById('dl-password').value.trim();
    
    if (!treasury) {
        showToast('Please select a treasury first', 'error');
        return;
    }
    if (!operator || !password) {
        showToast('Please enter Username and Password to fetch from IFMS', 'error');
        return;
    }

    if (window.pywebview && pywebview.api && typeof pywebview.api.save_credentials === 'function') {
        pywebview.api.save_credentials(operator, password);
    }
    
    addLogEntry('Launching browser for IFMS Fetch Phase...', 'var(--text-primary)');
    addLogEntry('Fetching DDOs from IFMS for treasury: ' + treasury + '...', 'var(--warning)');
    showProgress('Fetching DDOs from IFMS...');
    
    var config = {
        treasury: treasury,
        operator: operator,
        password: password
    };
    
    try {
        await pywebview.api.fetch_ddo_from_ifms(config);
    } catch(e) {
        hideProgress();
        addLogEntry('Failed to start fetch: ' + e, 'var(--danger)');
        showToast('Fetch error: ' + e, 'error');
    }
}

async function fetchLocalDDO() {
    var treasury = document.getElementById('dl-treasury').value;
    addLogEntry('Loading local DDOs...', 'var(--warning)');
    try {
        var ddos = await pywebview.api.get_ddo_list(treasury || '');
        dlDDOList = (ddos || []).map(function(d) { return { code: d.code, name: d.name, checked: true }; });
        var selectAllCb = document.getElementById('dl-select-all');
        if (selectAllCb) selectAllCb.checked = true;
        renderDDOList();
        addLogEntry('Loaded ' + dlDDOList.length + ' local DDOs', 'var(--success)');
        updateStartButton();
    } catch(e) {
        addLogEntry('Failed to load DDOs: ' + e, 'var(--danger)');
    }
}

/* ── DDO List Rendering ───────────────────────────────────── */
function renderDDOList() {
    var container = document.getElementById('dl-ddo-list');
    var search = (document.getElementById('dl-ddo-search').value || '').toLowerCase();

    if (dlDDOList.length === 0) {
        container.innerHTML = '<p class="text-accent" style="text-align:center;padding:20px;font-size:0.82rem;">Click \'Fetch DDO from IFMS\' to load list.</p>';
        updateDDOCount();
        return;
    }

    var html = '';
    dlDDOList.forEach(function(ddo, i) {
        var text = ddo.code + ' - ' + ddo.name;
        if (search && text.toLowerCase().indexOf(search) === -1) return;
        html += '<label class="dl-ddo-item" data-idx="' + i + '">' +
            '<input type="checkbox" ' + (ddo.checked ? 'checked' : '') + ' onchange="toggleDDO(' + i + ',this.checked)" /> ' +
            '<span>' + _escHtml(text) + '</span>' +
        '</label>';
    });

    container.innerHTML = html || '<p class="text-muted" style="text-align:center;padding:10px;">No DDOs match search.</p>';
    updateDDOCount();
}

function filterDDOList() { renderDDOList(); }

function toggleDDO(idx, checked) {
    if (dlDDOList[idx]) dlDDOList[idx].checked = checked;
    updateDDOCount();
}

function toggleAllDDOs(checked) {
    dlDDOList.forEach(function(d) { d.checked = checked; });
    renderDDOList();
}

function updateDDOCount() {
    var count = dlDDOList.filter(function(d) { return d.checked; }).length;
    var el = document.getElementById('dl-ddo-count');
    if (el) el.textContent = '(' + count + ' selected)';
    updateStartButton();
}

function updateStartButton() {
    var btn = document.getElementById('dl-start-btn');
    if (!btn) return;
    if (dlIsRunning) {
        if (dlIsPaused) {
            btn.textContent = '▶ Resume Download';
            btn.style.background = '#10B981';
            btn.style.color = '#ffffff';
        } else {
            btn.textContent = '⏸ Pause Download';
            btn.style.background = '#F59E0B';
            btn.style.color = '#ffffff';
        }
        btn.disabled = false;
        return;
    }
    btn.style.background = '';
    btn.style.color = '';

    if (dlExcelTasks && dlExcelTasks.length > 0) {
        btn.textContent = '▶ Start Download (' + dlExcelTasks.length + ' tasks)';
        btn.disabled = false;
        return;
    }
    var selected = dlDDOList.filter(function(d) { return d.checked; }).length;
    if (dlDDOList.length > 0) {
        if (selected > 0) {
            btn.textContent = '▶ Start Download (' + selected + ' DDOs)';
            btn.disabled = false;
        } else {
            btn.textContent = '▶ Select DDOs to Download';
            btn.disabled = true;
        }
    } else {
        btn.textContent = 'Waiting for DDO Fetch...';
        btn.disabled = true;
    }
}

async function loadExcelInputFile() {
    try {
        var res = await pywebview.api.load_excel_input_file();
        if (!res) return;
        if (res.error) {
            showToast('Error loading Excel: ' + res.error, 'error');
            addLogEntry('❌ Error loading Excel: ' + res.error, 'var(--danger)');
            return;
        }
        if (res.success) {
            dlExcelTasks = res.tasks;
            var statusEl = document.getElementById('dl-excel-status');
            if (statusEl) {
                statusEl.style.display = 'block';
                statusEl.textContent = 'Loaded ' + res.tasks.length + ' task(s) from ' + res.filename;
            }
            document.getElementById('dl-excel-clear-btn').disabled = false;
            
            // Disable manual input & fetch fields
            document.getElementById('dl-treasury-btn').disabled = true;
            document.getElementById('dl-date-from').disabled = true;
            document.getElementById('dl-date-to').disabled = true;
            document.getElementById('dl-type').disabled = true;
            var btnIfms = document.getElementById('dl-fetch-ifms-btn');
            if (btnIfms) btnIfms.disabled = true;
            var btnLocal = document.getElementById('dl-fetch-local-btn');
            if (btnLocal) btnLocal.disabled = true;

            // Hide search bar and select all row
            var searchEl = document.getElementById('dl-ddo-search');
            if (searchEl) searchEl.style.display = 'none';
            var selAllRow = document.getElementById('dl-select-all-row');
            if (selAllRow) selAllRow.style.display = 'none';
            
            renderExcelPreview();
            updateStartButton();
            
            showToast('Loaded ' + res.tasks.length + ' tasks from Excel!', 'success');
            addLogEntry('✨ Successfully loaded ' + res.tasks.length + ' task(s) from Excel file: ' + res.filename, 'var(--success)');
        }
    } catch (err) {
        showToast('Failed to load Excel input file: ' + err, 'error');
    }
}

function clearExcelInput() {
    dlExcelTasks = null;
    var statusEl = document.getElementById('dl-excel-status');
    if (statusEl) {
        statusEl.style.display = 'none';
        statusEl.textContent = '';
    }
    var clearBtn = document.getElementById('dl-excel-clear-btn');
    if (clearBtn) clearBtn.disabled = true;
    
    // Re-enable manual input & fetch fields
    document.getElementById('dl-treasury-btn').disabled = false;
    document.getElementById('dl-date-from').disabled = false;
    document.getElementById('dl-date-to').disabled = false;
    document.getElementById('dl-type').disabled = false;
    var btnIfms = document.getElementById('dl-fetch-ifms-btn');
    if (btnIfms) btnIfms.disabled = false;
    var btnLocal = document.getElementById('dl-fetch-local-btn');
    if (btnLocal) btnLocal.disabled = false;

    // Restore search bar and select all row
    var searchEl = document.getElementById('dl-ddo-search');
    if (searchEl) searchEl.style.display = 'block';
    var selAllRow = document.getElementById('dl-select-all-row');
    if (selAllRow) selAllRow.style.display = 'flex';
    
    // Clear checklist back to default state
    dlDDOList = [];
    renderDDOList();
    updateStartButton();
    
    addLogEntry('Cleared Excel input file.', 'var(--warning)');
}

function renderExcelPreview() {
    var container = document.getElementById('dl-ddo-list');
    var countEl = document.getElementById('dl-ddo-count');
    if (!container || !dlExcelTasks) return;
    
    if (countEl) countEl.textContent = '(' + dlExcelTasks.length + ' tasks loaded from Excel)';
    
    // Group tasks by (TRY_CD, MONTH, YEAR)
    var groups = {};
    dlExcelTasks.forEach(function(t) {
        var key = t.TRY_CD + ' — ' + (t.MONTH.toString().padStart(2, '0')) + '/' + t.YEAR;
        if (!groups[key]) groups[key] = [];
        groups[key].push(t.DDO_CD);
    });
    
    var html = '<div style="padding:6px;font-size:0.8rem;">';
    Object.keys(groups).forEach(function(grpKey) {
        var ddos = groups[grpKey];
        html += '<div style="margin-bottom:8px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:4px;padding:6px;">' +
            '<div style="font-weight:700;color:var(--accent);margin-bottom:4px;">📁 ' + _escHtml(grpKey) + ' <span style="font-size:0.75rem;color:var(--text-muted);">(' + ddos.length + ' DDOs)</span></div>' +
            '<div style="max-height:80px;overflow-y:auto;padding-left:8px;">';
        ddos.forEach(function(d) {
            html += '<div style="font-size:0.75rem;color:var(--text-secondary);">• ' + _escHtml(d.toString()) + '</div>';
        });
        html += '</div></div>';
    });
    html += '</div>';
    
    container.innerHTML = html;
}

/* ── Log ──────────────────────────────────────────────────── */
function addLogEntry(text, color) {
    var log = document.getElementById('dl-log');
    if (!log) return;
    var now = new Date();
    var ts = '[' + now.getHours().toString().padStart(2, '0') + ':' +
        now.getMinutes().toString().padStart(2, '0') + ':' +
        now.getSeconds().toString().padStart(2, '0') + '] ';
    var p = document.createElement('div');
    p.style.color = color || 'var(--text-primary)';
    p.style.marginBottom = '2px';
    p.textContent = ts + text;
    log.appendChild(p);
    log.scrollTop = log.scrollHeight;
}

/* ── Download Actions ─────────────────────────────────────── */
async function startDownload() {
    var btn = document.getElementById('dl-start-btn');
    var operator = document.getElementById('dl-operator').value;
    var password = document.getElementById('dl-password').value;

    if (dlIsRunning && !dlIsPaused) {
        try {
            await pywebview.api.pause_pol_download();
            dlIsPaused = true;
            updateStartButton();
            addLogEntry('⏸ Downloads paused by user.', 'var(--warning)');
            showToast('Downloads paused', 'info');
        } catch(e) { addLogEntry('Pause error: ' + e, 'var(--danger)'); }
        return;
    }

    if (dlIsRunning && dlIsPaused) {
        try {
            await pywebview.api.resume_pol_download();
            dlIsPaused = false;
            updateStartButton();
            addLogEntry('▶ Resuming downloads...', 'var(--success)');
            showToast('Resuming downloads', 'info');
        } catch(e) { addLogEntry('Resume error: ' + e, 'var(--danger)'); }
        return;
    }

    if (!operator || !password) {
        showToast('Please enter username and password', 'error');
        return;
    }

    if (window.pywebview && pywebview.api && typeof pywebview.api.save_credentials === 'function') {
        pywebview.api.save_credentials(operator, password);
    }

    if (dlExcelTasks && dlExcelTasks.length > 0) {
        var keepAliveEl = document.getElementById('dl-keep-alive');
        var config = {
            operator: operator,
            password: password,
            excel_tasks: dlExcelTasks,
            threads: parseInt(document.getElementById('dl-threads').value) || 2,
            keep_alive: keepAliveEl ? !!keepAliveEl.checked : true
        };

        dlIsRunning = true;
        dlIsPaused = false;
        updateStartButton();
        document.getElementById('dl-stop-btn').disabled = false;
        dlStats = { downloaded: 0, skipped: 0, failed: 0 };
        updateDLStats();
        addLogEntry('Starting Excel Batch Download for ' + dlExcelTasks.length + ' tasks...', 'var(--success)');

        try { await pywebview.api.start_pol_download(config); }
        catch(e) {
            dlIsRunning = false;
            dlIsPaused = false;
            updateStartButton();
            addLogEntry('Error: ' + e, 'var(--danger)');
        }
        return;
    }

    var selected = dlDDOList.filter(function(d) { return d.checked; });
    if (selected.length === 0) {
        showToast('Please select at least one DDO or load an Excel file', 'error');
        return;
    }

    var keepAliveEl = document.getElementById('dl-keep-alive');
    var config = {
        treasury: document.getElementById('dl-treasury').value,
        operator: operator,
        password: password,
        ddo_list: selected.map(function(d) { return d.code; }),
        ddo_full_list: selected.map(function(d) { return d.name ? (d.code + '-' + d.name) : d.code; }),
        date_from: document.getElementById('dl-date-from').value,
        date_to: document.getElementById('dl-date-to').value,
        type: document.getElementById('dl-type').value,
        threads: parseInt(document.getElementById('dl-threads').value) || 2,
        keep_alive: keepAliveEl ? !!keepAliveEl.checked : true
    };

    dlIsRunning = true;
    dlIsPaused = false;
    updateStartButton();
    document.getElementById('dl-stop-btn').disabled = false;
    dlStats = { downloaded: 0, skipped: 0, failed: 0 };
    updateDLStats();
    addLogEntry('Starting download for ' + selected.length + ' DDOs...', 'var(--success)');

    try { await pywebview.api.start_pol_download(config); }
    catch(e) {
        dlIsRunning = false;
        dlIsPaused = false;
        updateStartButton();
        addLogEntry('Error: ' + e, 'var(--danger)');
    }
}

async function stopDownload() {
    dlIsRunning = false;
    dlIsPaused = false;
    var stopBtn = document.getElementById('dl-stop-btn');
    if (stopBtn) stopBtn.disabled = true;
    updateStartButton();
    addLogEntry('Download stopped by user.', 'var(--warning)');
    showToast('Download stopped', 'info');
    try { await pywebview.api.stop_pol_download(); } catch(e) {}
}

async function retryFailed() {
    var operator = document.getElementById('dl-operator').value.trim();
    var password = document.getElementById('dl-password').value.trim();

    if (!operator || !password) {
        showToast('Please enter username and password', 'error');
        return;
    }

    var hasExcel = dlExcelTasks && dlExcelTasks.length > 0;
    var selected = dlDDOList.filter(function(d) { return d.checked; });
    var hasManual = selected.length > 0;

    if (!hasExcel && !hasManual) {
        showToast('Please load an Excel file or select DDOs first', 'error');
        return;
    }

    var keepAliveEl = document.getElementById('dl-keep-alive');
    var config = {
        operator: operator,
        password: password,
        threads: parseInt(document.getElementById('dl-threads').value) || 2,
        keep_alive: keepAliveEl ? !!keepAliveEl.checked : true
    };

    if (hasExcel) {
        config.excel_tasks = dlExcelTasks;
    } else {
        config.treasury = document.getElementById('dl-treasury').value;
        config.date_from = document.getElementById('dl-date-from').value;
        config.date_to = document.getElementById('dl-date-to').value;
        config.type = document.getElementById('dl-type').value;
        config.ddo_list = selected.map(function(d) { return d.code + '-' + d.name; });
        config.ddo_full_list = selected.map(function(d) { return d.name ? (d.code + '-' + d.name) : d.code; });
    }

    addLogEntry('Retrying failed downloads...', 'var(--warning)');
    try {
        var res = await pywebview.api.retry_pol_download(config);
        if (res && res.error) {
            dlIsRunning = false;
            dlIsPaused = false;
            updateStartButton();
            addLogEntry('Retry error: ' + res.error, 'var(--danger)');
            showToast('Retry error: ' + res.error, 'error');
        } else {
            dlIsRunning = true;
            dlIsPaused = false;
            updateStartButton();
            var stopBtn = document.getElementById('dl-stop-btn');
            if (stopBtn) stopBtn.disabled = false;
            addLogEntry('Retry sequence initiated.', 'var(--success)');
        }
    } catch(e) {
        dlIsRunning = false;
        dlIsPaused = false;
        updateStartButton();
        addLogEntry('Retry exception: ' + e, 'var(--danger)');
        showToast('Retry error: ' + e, 'error');
    }
}

async function retrySkipped() {
    var operator = document.getElementById('dl-operator').value.trim();
    var password = document.getElementById('dl-password').value.trim();

    if (!operator || !password) {
        showToast('Please enter username and password', 'error');
        return;
    }

    var hasExcel = dlExcelTasks && dlExcelTasks.length > 0;
    var selected = dlDDOList.filter(function(d) { return d.checked; });
    var hasManual = selected.length > 0;

    if (!hasExcel && !hasManual) {
        showToast('Please load an Excel file or select DDOs first', 'error');
        return;
    }

    var keepAliveEl = document.getElementById('dl-keep-alive');
    var config = {
        operator: operator,
        password: password,
        threads: parseInt(document.getElementById('dl-threads').value) || 2,
        keep_alive: keepAliveEl ? !!keepAliveEl.checked : true
    };

    if (hasExcel) {
        config.excel_tasks = dlExcelTasks;
    } else {
        config.treasury = document.getElementById('dl-treasury').value;
        config.ddo_list = selected.map(function(d) { return d.code; });
        config.ddo_full_list = selected.map(function(d) { return d.name ? (d.code + '-' + d.name) : d.code; });
        config.date_from = document.getElementById('dl-date-from').value;
        config.date_to = document.getElementById('dl-date-to').value;
        config.type = document.getElementById('dl-type').value;
    }

    dlIsRunning = true;
    dlIsPaused = false;
    updateStartButton();
    var stopBtn = document.getElementById('dl-stop-btn');
    if (stopBtn) stopBtn.disabled = false;

    addLogEntry('Initiating Re-run Skipped Files sequence...', 'var(--warning)');
    showToast('Re-running skipped files...', 'info');

    try {
        var res = await pywebview.api.rerun_skipped_pol_download(config);
        if (res && res.error) {
            dlIsRunning = false;
            updateStartButton();
            addLogEntry('Re-run skipped error: ' + res.error, 'var(--danger)');
            showToast('Error: ' + res.error, 'error');
        } else {
            addLogEntry('Re-run skipped sequence initiated.', 'var(--success)');
        }
    } catch(e) {
        dlIsRunning = false;
        updateStartButton();
        addLogEntry('Exception: ' + e, 'var(--danger)');
        showToast('Error: ' + e, 'error');
    }
}



async function loadDownloaderCredentials() {
    try {
        if (window.pywebview && pywebview.api && typeof pywebview.api.load_credentials === 'function') {
            var creds = await pywebview.api.load_credentials();
            if (creds && creds.username) {
                var elOp = document.getElementById('dl-operator');
                var elPwd = document.getElementById('dl-password');
                if (elOp) elOp.value = creds.username;
                if (elPwd && creds.password) elPwd.value = creds.password;
            }
        } else {
            setTimeout(loadDownloaderCredentials, 150);
        }
    } catch(e) {
        if (appSettings.dl_operator) {
            var el = document.getElementById('dl-operator');
            if (el) el.value = appSettings.dl_operator;
        }
    }
}

/* ── Stats ────────────────────────────────────────────────── */
function updateDLStats() {
    var ok = document.getElementById('dl-stat-ok');
    var skip = document.getElementById('dl-stat-skip');
    var fail = document.getElementById('dl-stat-fail');
    if (ok) ok.textContent = dlStats.downloaded;
    if (skip) skip.textContent = dlStats.skipped;
    if (fail) fail.textContent = dlStats.failed;

    var retryBtn = document.getElementById('dl-retry-btn');
    if (retryBtn) retryBtn.textContent = 'Retry Failed (' + dlStats.failed + ')';
}

/* ── Called by Python ─────────────────────────────────────── */
function onDownloadProgress(data) {
    var pct = (typeof data === 'object') ? data.percent : data;
    var bar = document.getElementById('dl-progress-bar');
    var label = document.getElementById('dl-progress-pct');
    if (bar) bar.style.width = Math.min(100, pct) + '%';
    if (label) label.textContent = Math.round(pct) + '%';
}

function onDownloadLog(data, color) {
    if (data && typeof data === 'object') {
        addLogEntry(data.text || '', data.color || color || 'var(--text-primary)');
    } else {
        addLogEntry(data, color || 'var(--text-primary)');
    }
}

function onDownloadComplete() {
    dlIsRunning = false;
    dlIsPaused = false;
    var stopBtn = document.getElementById('dl-stop-btn');
    if (stopBtn) stopBtn.disabled = true;
    updateStartButton();
    addLogEntry('Download completed!', 'var(--success)');
    showToast('Download completed!', 'success');
    dlUpdateSessionStatus();
}

function onDownloadError(data) {
    dlIsRunning = false;
    dlIsPaused = false;
    var stopBtn = document.getElementById('dl-stop-btn');
    if (stopBtn) stopBtn.disabled = true;
    updateStartButton();
    var msg = (typeof data === 'string') ? data : (data.message || 'Unknown error');
    addLogEntry('Error: ' + msg, 'var(--danger)');
    showToast('Download error: ' + msg, 'error');
    dlUpdateSessionStatus();
}

function onDownloadStatsUpdate(data) {
    if (!data) return;
    if (data.downloaded !== undefined) dlStats.downloaded = data.downloaded;
    if (data.skipped !== undefined) dlStats.skipped = data.skipped;
    if (data.failed !== undefined) dlStats.failed = data.failed;
    updateDLStats();
}

function onDDOsFetchedFromIFMS(ddos) {
    dlDDOList = (ddos || []).map(function(d) { return { code: d.code, name: d.name, checked: true }; });
    var selectAllCb = document.getElementById('dl-select-all');
    if (selectAllCb) selectAllCb.checked = true;
    renderDDOList();
    addLogEntry('Successfully fetched ' + dlDDOList.length + ' DDOs from IFMS.', 'var(--success)');
    updateStartButton();
    hideProgress();
    showToast('Fetched ' + dlDDOList.length + ' DDOs from IFMS', 'success');
    dlUpdateSessionStatus();
}

/* ── Open Folder, Logout, Session Status, Copy/Clear Logs ───── */
async function dlOpenFolder() {
    if (!window.pywebview || !pywebview.api || typeof pywebview.api.open_pol_download_folder !== 'function') return;
    try {
        var res = await pywebview.api.open_pol_download_folder();
        if (res && res.error) {
            if (typeof showToast === 'function') showToast(res.error, 'error');
            addLogEntry('Open Downloads: ' + res.error, 'var(--danger)');
        }
    } catch(e) {
        addLogEntry('Open Downloads error: ' + e, 'var(--danger)');
    }
}

async function dlLogoutSession() {
    if (!window.pywebview || !pywebview.api || typeof pywebview.api.logout_pol_session !== 'function') return;
    var ok = typeof showConfirmDialog === 'function'
        ? await showConfirmDialog("Logout IFMIS Session", "Safely logout from IFMIS portal and release user session? This frees your user lock immediately on the server.", "Logout", "#dc2626")
        : confirm("Safely logout from IFMIS portal and release user session?");
    if (!ok) return;

    addLogEntry('Sending portal logout request...', 'var(--warning)');
    dlSetSessionUI('reauthenticating', 'Logging out...');
    try {
        await pywebview.api.logout_pol_session();
        dlIsRunning = false;
        dlIsPaused = false;
        updateStartButton();
        dlSetSessionUI('logged_out', 'Session: Logged Out');
        addLogEntry('🚪 Session logged out cleanly. IFMIS portal lock released.', 'var(--success)');
        if (typeof showToast === 'function') showToast('Logged out from IFMIS portal', 'success');
    } catch(e) {
        addLogEntry('Logout error: ' + e, 'var(--danger)');
        dlUpdateSessionStatus();
    }
}

function dlUpdateSessionStatus() {
    if (window.pywebview && pywebview.api && typeof pywebview.api.get_pol_session_status === 'function') {
        pywebview.api.get_pol_session_status().then(function(st) {
            if (st && st.status) {
                var label = st.status === 'active' ? 'Session: Active (Heartbeat ON)' :
                            st.status === 'reauthenticating' ? 'Session: Re-authenticating...' :
                            st.status === 'expired' ? 'Session: Expired' :
                            st.status === 'logged_out' ? 'Session: Logged Out' : 'Session: Idle';
                dlSetSessionUI(st.status, label);
            }
        }).catch(function() {});
    }
}

function dlSetSessionUI(status, text) {
    var dot = document.getElementById('dl-session-dot');
    var txt = document.getElementById('dl-session-text');
    var badge = document.getElementById('dl-session-badge');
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

function dlClearLogs() {
    var el = document.getElementById('dl-log');
    if (el) el.innerHTML = '';
}

function dlCopyLogs() {
    var el = document.getElementById('dl-log');
    if (!el) return;
    var text = el.innerText || el.textContent || '';
    if (!text.trim()) {
        if (typeof showToast === 'function') showToast('Logs are currently empty', 'info');
        return;
    }
    var onDone = function() {
        if (typeof showToast === 'function') showToast('Copied logs to clipboard!', 'success');
        var btn = document.getElementById('dl-copy-logs-btn');
        if (btn) {
            var orig = btn.innerHTML;
            btn.innerHTML = '✅ Copied';
            setTimeout(function() { btn.innerHTML = orig; }, 1600);
        }
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(onDone).catch(function() {});
    }
}
