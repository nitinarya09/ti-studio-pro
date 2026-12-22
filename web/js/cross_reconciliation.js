// ==============================================================================
// TI Studio Pro v3.4 — POL ⇄ PayBill Cross-Reconciliation Controller
// High-Performance Vectorized SIMD Audit & Unified Master Dataset UI
// ==============================================================================

var crossReconData = null;
var currentReconFilter = 'ALL';
var crossReconSearchQuery = '';
var isRunningCrossRecon = false;
var availableReconDatasets = { pol_datasets: [], payroll_datasets: [], vlc_datasets: [] };
var selectedPolDatasetPath = null;
var selectedPayDatasetPath = null;
var selectedVlcDatasetPath = null;

function initCrossReconView() {
    var container = document.getElementById('panel-cross-recon');
    if (!container) return;

    if (!crossReconData) {
        renderCrossReconPlaceholder();
    } else {
        renderCrossReconDashboard();
    }
}

// ── 1. Initial State / Setup Wizard Launcher ──────────────────────────────
function renderCrossReconPlaceholder() {
    var container = document.getElementById('panel-cross-recon');
    if (!container) return;

    container.innerHTML = 
        '<div style="flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:40px; text-align:center; color:var(--text-primary);">' +
            '<div style="width:76px; height:76px; border-radius:20px; background:rgba(37,99,235,0.12); display:flex; align-items:center; justify-content:center; font-size:2.4rem; margin-bottom:18px; color:#3b82f6;">⇄</div>' +
            '<h2 style="font-size:1.5rem; font-weight:800; color:var(--text-primary); margin-bottom:8px;">POL ⇄ PayBill Cross-Reconciliation Master</h2>' +
            '<p style="max-width:620px; font-size:0.92rem; color:var(--text-muted); line-height:1.6; margin-bottom:26px;">' +
                'Cross-audits treasury banking disbursements (POL) against DDO establishment paybills (HRMS) using SIMD-accelerated DuckDB. ' +
                'Generates a permanent <strong>Unified Master Dataset</strong> and executes 6 high-confidence forensic audit checks.' +
            '</p>' +
            '<div style="display:flex; gap:12px; align-items:center;">' +
                '<button id="open-dataset-wizard-btn" class="btn btn-primary" onclick="openDatasetSetupWizard()" style="padding:12px 28px; font-weight:700; font-size:1rem; border-radius:8px; display:flex; align-items:center; gap:10px; background:linear-gradient(135deg, #2563eb, #7c3aed); box-shadow:0 4px 14px rgba(37,99,235,0.35);">' +
                    '<span>⚙️</span> Configure Datasets &amp; Run Analysis' +
                '</button>' +
            '</div>' +
            '<div id="cross-recon-progress-box" style="display:none; margin-top:28px; width:380px; text-align:left; background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:8px; padding:16px;">' +
                '<div style="display:flex; justify-content:space-between; font-size:0.84rem; margin-bottom:8px;">' +
                    '<span id="cross-recon-progress-text" style="color:var(--text-secondary); font-weight:600;">Preparing datasets...</span>' +
                    '<span id="cross-recon-progress-pct" style="font-weight:700; color:#3b82f6;">0%</span>' +
                '</div>' +
                '<div style="height:8px; background:var(--bg-card); border-radius:4px; overflow:hidden; border:1px solid var(--border-color);">' +
                    '<div id="cross-recon-progress-bar" style="height:100%; width:0%; background:linear-gradient(90deg, #3b82f6, #8b5cf6); transition:width 0.3s ease;"></div>' +
                '</div>' +
            '</div>' +
        '</div>';
}

// ── 2. Dataset Selection & Provenance Setup Wizard Modal ───────────────────
function openDatasetSetupWizard() {
    var modal = document.getElementById('recon-setup-wizard-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'recon-setup-wizard-modal';
        modal.className = 'modal-backdrop';
        modal.style.cssText = 'position:fixed; top:0; left:0; width:100vw; height:100vh; background:rgba(0,0,0,0.7); z-index:10001; display:flex; align-items:center; justify-content:center; padding:20px;';
        document.body.appendChild(modal);
    }

    modal.innerHTML = 
        '<div style="background:var(--bg-card, #1e293b); border:1px solid var(--border-color, #334155); border-radius:12px; width:100%; max-width:820px; max-height:92vh; display:flex; flex-direction:column; box-shadow:0 25px 50px -12px rgba(0,0,0,0.5); overflow:hidden; color:var(--text-primary, #f8fafc);">' +
            '<div style="padding:16px 22px; border-bottom:1px solid var(--border-color, #334155); display:flex; align-items:center; justify-content:space-between; background:var(--bg-secondary, #0f172a);">' +
                '<div style="display:flex; align-items:center; gap:10px;">' +
                    '<div style="width:36px; height:36px; border-radius:8px; background:rgba(37,99,235,0.15); display:flex; align-items:center; justify-content:center; font-size:1.3rem; color:#3b82f6;">⚙️</div>' +
                    '<div>' +
                        '<h3 style="margin:0; font-size:1.15rem; font-weight:700;">Reconciliation Dataset Setup &amp; Provenance</h3>' +
                        '<div style="font-size:0.78rem; color:var(--text-muted, #94a3b8); margin-top:2px;">Select the Treasury POL and DDO PayBill datasets to build the Unified Master</div>' +
                    '</div>' +
                '</div>' +
                '<button onclick="closeDatasetSetupWizard()" style="background:none; border:none; font-size:1.4rem; color:var(--text-muted, #94a3b8); cursor:pointer;">&times;</button>' +
            '</div>' +

            '<div style="padding:20px 24px; overflow-y:auto; display:flex; flex-direction:column; gap:18px; flex:1;">' +
                // Explanation Banner
                '<div style="background:rgba(59,130,246,0.08); border:1px solid rgba(59,130,246,0.25); border-radius:8px; padding:12px 16px; font-size:0.85rem; line-height:1.5;">' +
                    '<strong>ℹ️ How Cross-Reconciliation Works:</strong>' +
                    '<div style="color:var(--text-secondary, #cbd5e1); margin-top:4px;">' +
                        '1. Compares employee bank accounts &amp; net pay approved in <strong>Paybills (HRMS)</strong> against actual treasury clearing in <strong>POL Disbursements</strong>.<br>' +
                        '2. Builds a permanent <strong>Unified Combined Master Dataset</strong> (`unified_reconciliation.db`).<br>' +
                        '3. Automatically flags <strong>6 Actionable Forensic Discrepancies (CR-01 to CR-06)</strong> for CAG field audit paras.' +
                    '</div>' +
                '</div>' +

                // Dataset Selectors
                '<div style="display:grid; grid-template-columns: 1fr 1fr; gap:16px;">' +
                    // POL Dataset Selector
                    '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:8px; padding:16px; display:flex; flex-direction:column;">' +
                        '<div style="font-size:0.85rem; font-weight:700; color:#38bdf8; text-transform:uppercase; margin-bottom:8px; display:flex; align-items:center; justify-content:space-between;">' +
                            '<span style="display:flex; align-items:center; gap:6px;"><span>🏛️</span> 1. POL Dataset (Treasury Disbursements)</span>' +
                            '<button type="button" class="btn btn-secondary btn-sm" onclick="browseCustomPolDataset()" style="font-size:0.75rem; padding:3px 10px; cursor:pointer; background:var(--bg-card, #1e293b); border:1px solid #38bdf8; color:#38bdf8; border-radius:4px;" title="Browse and pick any custom SQLite database file">📂 Browse...</button>' +
                        '</div>' +
                        '<select id="wizard-pol-select" class="form-control" onchange="selectedPolDatasetPath=this.value; onWizardPolChanged(this.value);" style="width:100%; font-size:0.85rem; padding:8px 12px; background:var(--bg-card, #1e293b); border:1px solid var(--border-color, #334155); border-radius:6px; color:var(--text-primary, #f8fafc); margin-bottom:8px;">' +
                            '<option value="">Detecting POL datasets...</option>' +
                        '</select>' +
                        '<div id="wizard-pol-details" style="font-size:0.75rem; color:var(--text-muted, #94a3b8); line-height:1.4; flex:1;">' +
                            'Scanning regional databases in D:\\TI STUDIO DATA...' +
                        '</div>' +
                    '</div>' +

                    // PayBill Dataset Selector
                    '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:8px; padding:16px; display:flex; flex-direction:column;">' +
                        '<div style="font-size:0.85rem; font-weight:700; color:#a78bfa; text-transform:uppercase; margin-bottom:8px; display:flex; align-items:center; justify-content:space-between;">' +
                            '<span style="display:flex; align-items:center; gap:6px;"><span>📋</span> 2. PayBill Dataset (HRMS DDO Salary)</span>' +
                            '<button type="button" class="btn btn-secondary btn-sm" onclick="browseCustomPayrollDataset()" style="font-size:0.75rem; padding:3px 10px; cursor:pointer; background:var(--bg-card, #1e293b); border:1px solid #a78bfa; color:#a78bfa; border-radius:4px;" title="Browse and pick any custom SQLite database file">📂 Browse...</button>' +
                        '</div>' +
                        '<select id="wizard-pay-select" class="form-control" onchange="selectedPayDatasetPath=this.value; onWizardPayChanged(this.value);" style="width:100%; font-size:0.85rem; padding:8px 12px; background:var(--bg-card, #1e293b); border:1px solid var(--border-color, #334155); border-radius:6px; color:var(--text-primary, #f8fafc); margin-bottom:8px;">' +
                            '<option value="">Detecting PayBill datasets...</option>' +
                        '</select>' +
                        '<div id="wizard-pay-details" style="font-size:0.75rem; color:var(--text-muted, #94a3b8); line-height:1.4; flex:1;">' +
                            'Scanning establishment databases in USER_DATA and workspace...' +
                        '</div>' +
                    '</div>' +
                '</div>' +

                // 6 Forensic Checks Included Preview
                '<div>' +
                    '<div style="font-size:0.82rem; font-weight:700; color:var(--text-secondary, #cbd5e1); margin-bottom:8px; text-transform:uppercase;">' +
                        '6 Detail-Level Forensic Checks Executed Automatically' +
                    '</div>' +
                    '<div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; font-size:0.8rem;">' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#ef4444;">CR-01 Diverted Accounts:</strong> Paybill employee name matches but credit diverted to different bank account.</div>' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#f59e0b;">CR-02 Excess Drawal:</strong> POL amount paid exceeds approved Paybill net salary.</div>' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#ec4899;">CR-03 Dual Salary Drawal:</strong> Same bank account credited multiple salary payments in same month.</div>' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#8b5cf6;">CR-04 Off-the-Book Salary:</strong> POL salary voucher cleared with no approved Paybill record.</div>' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#3b82f6;">CR-05 Unrealized Paybill:</strong> Paybill passed by DDO, but no treasury clearance found.</div>' +
                        '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; padding:8px 12px;"><strong style="color:#10b981;">CR-06 Vendor Funds to Staff:</strong> Non-salary / contingency funds deposited into salaried employee account.</div>' +
                    '</div>' +
                '</div>' +
            '</div>' +

            '<div style="padding:14px 22px; border-top:1px solid var(--border-color, #334155); display:flex; justify-content:space-between; align-items:center; background:var(--bg-secondary, #0f172a);">' +
                '<button class="btn btn-secondary btn-sm" onclick="closeDatasetSetupWizard()">Cancel</button>' +
                '<button id="wizard-run-btn" class="btn btn-primary" onclick="startWizardReconciliation()" style="padding:10px 24px; font-weight:700; font-size:0.95rem; background:linear-gradient(135deg, #2563eb, #7c3aed); border:none; border-radius:6px; display:flex; align-items:center; gap:8px;">' +
                    '<span>▶</span> Build Unified Master Dataset &amp; Run 6 Forensic Checks' +
                '</button>' +
            '</div>' +
        '</div>';

    modal.style.display = 'flex';
    loadReconAvailableDatasets();
}

function closeDatasetSetupWizard() {
    var modal = document.getElementById('recon-setup-wizard-modal');
    if (modal) modal.style.display = 'none';
}

function loadReconAvailableDatasets() {
    if (window.pywebview && pywebview.api && pywebview.api.get_available_reconciliation_datasets) {
        pywebview.api.get_available_reconciliation_datasets().then(function(res) {
            availableReconDatasets = res || {};
            
            // Populate POL Select
            var polSelect = document.getElementById('wizard-pol-select');
            if (polSelect) {
                polSelect.innerHTML = '';
                var polList = availableReconDatasets.pol_datasets || [];
                if (polList.length === 0) {
                    polSelect.innerHTML = '<option value="">No POL database found — click Browse to select</option>';
                    var pDet = document.getElementById('wizard-pol-details');
                    if (pDet) pDet.textContent = 'No database found. Click "Browse..." to select an external SQLite database.';
                } else {
                    polList.forEach(function(ds) {
                        var opt = document.createElement('option');
                        opt.value = ds.path;
                        var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() + ' records' : (ds.records || 'Active');
                        var sizeStr = ds.size_mb ? ' · ' + ds.size_mb + ' MB' : '';
                        opt.textContent = ds.name + ' (' + recStr + sizeStr + ')';
                        opt.title = ds.path;
                        polSelect.appendChild(opt);
                    });
                    if (!selectedPolDatasetPath || !polList.some(function(d){ return d.path === selectedPolDatasetPath; })) {
                        selectedPolDatasetPath = polList[0].path;
                    }
                    polSelect.value = selectedPolDatasetPath;
                    onWizardPolChanged(selectedPolDatasetPath);
                }
            }

            // Populate PayBill Select
            var paySelect = document.getElementById('wizard-pay-select');
            if (paySelect) {
                paySelect.innerHTML = '';
                var payList = availableReconDatasets.payroll_datasets || [];
                if (payList.length === 0) {
                    paySelect.innerHTML = '<option value="">No PayBill database found — click Browse to select</option>';
                    var pyDet = document.getElementById('wizard-pay-details');
                    if (pyDet) pyDet.textContent = 'No database found. Click "Browse..." to select an external SQLite database.';
                } else {
                    payList.forEach(function(ds) {
                        var opt = document.createElement('option');
                        opt.value = ds.path;
                        var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() + ' records' : (ds.records || 'Active');
                        var sizeStr = ds.size_mb ? ' · ' + ds.size_mb + ' MB' : '';
                        opt.textContent = ds.name + ' (' + recStr + sizeStr + ')';
                        opt.title = ds.path;
                        paySelect.appendChild(opt);
                    });
                    if (!selectedPayDatasetPath || !payList.some(function(d){ return d.path === selectedPayDatasetPath; })) {
                        selectedPayDatasetPath = payList[0].path;
                    }
                    paySelect.value = selectedPayDatasetPath;
                    onWizardPayChanged(selectedPayDatasetPath);
                }
            }
        }).catch(function(err) {
            console.error('Error loading available datasets:', err);
        });
    }
}

function onWizardPolChanged(path) {
    var details = document.getElementById('wizard-pol-details');
    if (!details || !availableReconDatasets || !availableReconDatasets.pol_datasets) return;
    var ds = availableReconDatasets.pol_datasets.find(function(d) { return d.path === path; });
    if (ds) {
        var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() : (ds.records || '0');
        var sizeStr = ds.size_mb ? ds.size_mb + ' MB' : '';
        details.innerHTML = 
            '<div style="color:#38bdf8; font-weight:600; margin-bottom:2px;">' + (ds.name || 'POL Dataset') + '</div>' +
            '<div style="margin-bottom:2px;">📊 <strong>' + recStr + '</strong> disbursements' + (sizeStr ? ' · ' + sizeStr : '') + '</div>' +
            '<div style="font-family:monospace; font-size:0.71rem; color:var(--text-muted, #94a3b8); word-break:break-all; background:rgba(0,0,0,0.25); padding:3px 6px; border-radius:4px;">' + ds.path + '</div>';
    }
}

function onWizardPayChanged(path) {
    var details = document.getElementById('wizard-pay-details');
    if (!details || !availableReconDatasets || !availableReconDatasets.payroll_datasets) return;
    var ds = availableReconDatasets.payroll_datasets.find(function(d) { return d.path === path; });
    if (ds) {
        var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() : (ds.records || '0');
        var sizeStr = ds.size_mb ? ds.size_mb + ' MB' : '';
        details.innerHTML = 
            '<div style="color:#a78bfa; font-weight:600; margin-bottom:2px;">' + (ds.name || 'PayBill Dataset') + '</div>' +
            '<div style="margin-bottom:2px;">👥 <strong>' + recStr + '</strong> salary records' + (sizeStr ? ' · ' + sizeStr : '') + '</div>' +
            '<div style="font-family:monospace; font-size:0.71rem; color:var(--text-muted, #94a3b8); word-break:break-all; background:rgba(0,0,0,0.25); padding:3px 6px; border-radius:4px;">' + ds.path + '</div>';
    }
}

function browseCustomPolDataset() {
    if (window.pywebview && pywebview.api && pywebview.api.select_custom_pol_dataset) {
        pywebview.api.select_custom_pol_dataset().then(function(ds) {
            if (ds && ds.path) {
                if (!availableReconDatasets) availableReconDatasets = {};
                if (!availableReconDatasets.pol_datasets) availableReconDatasets.pol_datasets = [];
                availableReconDatasets.pol_datasets = availableReconDatasets.pol_datasets.filter(function(d) { return d.path !== ds.path; });
                availableReconDatasets.pol_datasets.unshift(ds);

                selectedPolDatasetPath = ds.path;
                var polSelect = document.getElementById('wizard-pol-select');
                if (polSelect) {
                    var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() + ' records' : (ds.records || 'Custom');
                    var sizeStr = ds.size_mb ? ' · ' + ds.size_mb + ' MB' : '';
                    var opt = document.createElement('option');
                    opt.value = ds.path;
                    opt.textContent = ds.name + ' (' + recStr + sizeStr + ')';
                    opt.title = ds.path;
                    polSelect.insertBefore(opt, polSelect.firstChild);
                    polSelect.value = ds.path;
                    onWizardPolChanged(ds.path);
                }
                if (typeof showToast === 'function') {
                    showToast('Selected POL Database: ' + ds.name + ' (' + (ds.records ? ds.records.toLocaleString() : 0) + ' records)', 'success');
                }
            } else if (ds && ds.error) {
                if (typeof showToast === 'function') {
                    showToast(ds.error, 'warning');
                } else {
                    showToast(ds.error, 'warning');
                }
            }
        }).catch(function(err) {
            console.error('Error selecting custom POL dataset:', err);
        });
    } else {
        showToast('File dialog not available.', 'warning');
    }
}

function browseCustomPayrollDataset() {
    if (window.pywebview && pywebview.api && pywebview.api.select_custom_payroll_dataset) {
        pywebview.api.select_custom_payroll_dataset().then(function(ds) {
            if (ds && ds.path) {
                if (!availableReconDatasets) availableReconDatasets = {};
                if (!availableReconDatasets.payroll_datasets) availableReconDatasets.payroll_datasets = [];
                availableReconDatasets.payroll_datasets = availableReconDatasets.payroll_datasets.filter(function(d) { return d.path !== ds.path; });
                availableReconDatasets.payroll_datasets.unshift(ds);

                selectedPayDatasetPath = ds.path;
                var paySelect = document.getElementById('wizard-pay-select');
                if (paySelect) {
                    var recStr = (typeof ds.records === 'number') ? ds.records.toLocaleString() + ' records' : (ds.records || 'Custom');
                    var sizeStr = ds.size_mb ? ' · ' + ds.size_mb + ' MB' : '';
                    var opt = document.createElement('option');
                    opt.value = ds.path;
                    opt.textContent = ds.name + ' (' + recStr + sizeStr + ')';
                    opt.title = ds.path;
                    paySelect.insertBefore(opt, paySelect.firstChild);
                    paySelect.value = ds.path;
                    onWizardPayChanged(ds.path);
                }
                if (typeof showToast === 'function') {
                    showToast('Selected PayBill Database: ' + ds.name + ' (' + (ds.records ? ds.records.toLocaleString() : 0) + ' records)', 'success');
                }
            } else if (ds && ds.error) {
                if (typeof showToast === 'function') {
                    showToast(ds.error, 'warning');
                } else {
                    showToast(ds.error, 'warning');
                }
            }
        }).catch(function(err) {
            console.error('Error selecting custom PayBill dataset:', err);
        });
    } else {
        showToast('File dialog not available.', 'warning');
    }
}

function startWizardReconciliation() {
    closeDatasetSetupWizard();

    if (isRunningCrossRecon) return;
    isRunningCrossRecon = true;

    var progBox = document.getElementById('cross-recon-progress-box');
    if (progBox) progBox.style.display = 'block';

    var btn = document.getElementById('open-dataset-wizard-btn');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner" style="display:inline-block; width:14px; height:14px; border:2px solid #fff; border-top-color:transparent; border-radius:50%; animation:spin 0.8s linear infinite;"></span> Reconciling 3.5M+ Records...';
    }

    if (window.pywebview && pywebview.api && pywebview.api.start_cross_reconciliation) {
        pywebview.api.start_cross_reconciliation(selectedPolDatasetPath, selectedPayDatasetPath, selectedVlcDatasetPath)
            .catch(function(err) {
                isRunningCrossRecon = false;
                showToast('Failed to start reconciliation: ' + err, 'error');
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = '<span>⚙️</span> Configure Datasets &amp; Run Analysis';
                }
            });
    } else {
        isRunningCrossRecon = false;
        showToast('API Bridge not ready.', 'error');
    }
}

// ── 3. Progress & Completion Telemetry Hooks ───────────────────────────────
function onCrossReconProgress(data) {
    var txt = document.getElementById('cross-recon-progress-text');
    var pct = document.getElementById('cross-recon-progress-pct');
    var bar = document.getElementById('cross-recon-progress-bar');

    if (txt && data.message) txt.textContent = data.message;
    if (pct && data.percent !== undefined) pct.textContent = data.percent + '%';
    if (bar && data.percent !== undefined) bar.style.width = data.percent + '%';
}

function onCrossReconComplete(data) {
    isRunningCrossRecon = false;
    crossReconData = data;
    crossReconData.currentRows = (data && data.rows) ? data.rows : [];
    currentReconFilter = 'ALL';
    crossReconSearchQuery = '';
    showToast('Cross-reconciliation completed! Unified Master Dataset created.', 'success');
    renderCrossReconDashboard(crossReconData.currentRows);
}

function onCrossReconError(data) {
    isRunningCrossRecon = false;
    showToast('Cross-Reconciliation Error: ' + (data.message || 'Unknown error'), 'error');
    renderCrossReconPlaceholder();
}

// ── 4. Unified Dashboard for 6 Forensic Checks ────────────────────────────
function renderCrossReconDashboard(activeRows) {
    var container = document.getElementById('panel-cross-recon');
    if (!container || !crossReconData) return;

    var stats = crossReconData.stats || {};
    var rows = activeRows !== undefined ? activeRows : (crossReconData.currentRows || crossReconData.rows || []);
    crossReconData.currentRows = rows;

    // KPI Summary Cards (All 6 Checks + Total Master)
    var kpisHtml = 
        '<div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap:10px; margin-bottom:12px;">' +
            // Total Unified Records
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'MASTER' ? '#64748b' : 'var(--border-color)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'MASTER' ? ' box-shadow:0 0 0 2px #64748b; background:rgba(100,116,139,0.12);' : '') + '" onclick="filterCrossRecon(\'MASTER\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:var(--text-muted); text-transform:uppercase;">Unified Master Records</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:var(--text-primary); margin-top:2px;">' + (stats.total_unified_records || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">Permanent SQLite Master</div>' +
            '</div>' +
            // CR-01: Diverted Accounts
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_01' ? '#ef4444' : 'rgba(239,68,68,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_01' ? ' box-shadow:0 0 0 2px #ef4444; background:rgba(239,68,68,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_01\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#ef4444; text-transform:uppercase;">🚨 CR-01 Diverted Accounts</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#ef4444; margin-top:2px;">' + (stats.cr01_diverted_accounts || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">₹' + (stats.cr01_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 0, maximumFractionDigits: 0}) + ' Value</div>' +
            '</div>' +
            // CR-02: Excess Drawal
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_02' ? '#f59e0b' : 'rgba(245,158,11,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_02' ? ' box-shadow:0 0 0 2px #f59e0b; background:rgba(245,158,11,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_02\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#f59e0b; text-transform:uppercase;">⚠️ CR-02 Excess Drawals</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#f59e0b; margin-top:2px;">' + (stats.cr02_excess_drawals || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">₹' + (stats.cr02_variance || 0).toLocaleString(undefined, {minimumFractionDigits: 0, maximumFractionDigits: 0}) + ' Discrepancy</div>' +
            '</div>' +
            // CR-03: Dual Salary
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_03' ? '#ec4899' : 'rgba(236,72,153,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_03' ? ' box-shadow:0 0 0 2px #ec4899; background:rgba(236,72,153,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_03\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#ec4899; text-transform:uppercase;">👥 CR-03 Dual Salaries</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#ec4899; margin-top:2px;">' + (stats.cr03_dual_salaries || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">Multiple Vouchers in Month</div>' +
            '</div>' +
            // CR-04: Off-the-Book
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_04' ? '#8b5cf6' : 'rgba(139,92,246,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_04' ? ' box-shadow:0 0 0 2px #8b5cf6; background:rgba(139,92,246,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_04\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#8b5cf6; text-transform:uppercase;">⚡ CR-04 Off-the-Book</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#8b5cf6; margin-top:2px;">' + (stats.cr04_off_the_book || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">POL Salary Without Paybill</div>' +
            '</div>' +
            // CR-05: Unrealized Paybills
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_05' ? '#3b82f6' : 'rgba(59,130,246,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_05' ? ' box-shadow:0 0 0 2px #3b82f6; background:rgba(59,130,246,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_05\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#3b82f6; text-transform:uppercase;">⏳ CR-05 Unrealized Paybills</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#3b82f6; margin-top:2px;">' + (stats.cr05_unrealized_bills || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">Pending Treasury Clearance</div>' +
            '</div>' +
            // CR-06: Vendor to Staff
            '<div class="kpi-card" style="background:var(--bg-card); border:1px solid ' + (currentReconFilter === 'CR_06' ? '#10b981' : 'rgba(16,185,129,0.3)') + '; border-radius:8px; padding:10px 14px; cursor:pointer;' + (currentReconFilter === 'CR_06' ? ' box-shadow:0 0 0 2px #10b981; background:rgba(16,185,129,0.12);' : '') + '" onclick="filterCrossRecon(\'CR_06\')">' +
                '<div style="font-size:0.72rem; font-weight:700; color:#10b981; text-transform:uppercase;">💼 CR-06 Contingency to Staff</div>' +
                '<div style="font-size:1.35rem; font-weight:800; color:#10b981; margin-top:2px;">' + (stats.cr06_vendor_to_staff || 0).toLocaleString() + '</div>' +
                '<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:2px;">Non-Salary into Personal A/c</div>' +
            '</div>' +
        '</div>';

    // Toolbar & Filter Pills
    var pills = [
        { id: 'ALL', label: 'All Flagged Cases', count: stats.total_flagged_cases || 0, color: 'var(--accent)' },
        { id: 'CR_01', label: 'CR-01 Diverted Accounts', count: stats.cr01_diverted_accounts || 0, color: '#ef4444' },
        { id: 'CR_02', label: 'CR-02 Excess Drawals', count: stats.cr02_excess_drawals || 0, color: '#f59e0b' },
        { id: 'CR_03', label: 'CR-03 Dual Salaries', count: stats.cr03_dual_salaries || 0, color: '#ec4899' },
        { id: 'CR_04', label: 'CR-04 Off-the-Book', count: stats.cr04_off_the_book || 0, color: '#8b5cf6' },
        { id: 'CR_05', label: 'CR-05 Unrealized Paybills', count: stats.cr05_unrealized_bills || 0, color: '#3b82f6' },
        { id: 'CR_06', label: 'CR-06 Contingency to Staff', count: stats.cr06_vendor_to_staff || 0, color: '#10b981' },
        { id: 'MASTER', label: 'Full Master Dataset', count: stats.total_unified_records || 0, color: '#64748b' }
    ];

    var filterPillsHtml = '<div style="display:flex; flex-wrap:wrap; gap:6px; align-items:center;">';
    pills.forEach(function(p) {
        var isActive = currentReconFilter === p.id;
        var style = 'padding:4px 12px; border-radius:14px; font-size:0.76rem; font-weight:700; cursor:pointer; border:1px solid var(--border-color); ';
        if (isActive) {
            style += 'background:' + p.color + '; color:#fff; border-color:' + p.color + ';';
        } else {
            style += 'background:var(--bg-card); color:var(--text-secondary);';
        }
        filterPillsHtml += '<button class="filter-pill ' + (isActive ? 'active' : '') + '" onclick="filterCrossRecon(\'' + p.id + '\')" style="' + style + '">' + p.label + ' (' + Number(p.count).toLocaleString() + ')</button>';
    });
    filterPillsHtml += '</div>';

    var toolbarHtml = 
        '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:10px; flex-wrap:wrap;">' +
            filterPillsHtml +
            '<div style="display:flex; gap:8px; align-items:center; margin-left:auto;">' +
                '<input type="text" id="cross-recon-search-input" placeholder="🔍 Search employee, account, UTR..." value="' + _escHtml(crossReconSearchQuery) + '" oninput="onCrossReconSearch(this.value)" style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:6px; padding:6px 12px; font-size:0.82rem; color:var(--text-primary); width:230px;" />' +
                (typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('pill') : '') +
                '<button class="btn btn-secondary btn-sm" onclick="exportCrossReconReport()" style="background:#16a34a; color:#fff; font-weight:700; border:none; display:flex; align-items:center; gap:6px;">' +
                    '<span>📊</span> Multi-Sheet Excel' +
                '</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="openDatasetSetupWizard()" title="Configure datasets &amp; re-run">' +
                    '⚙️ Datasets' +
                '</button>' +
            '</div>' +
        '</div>';

    var windowNoticeHtml = '';
    if (crossReconData.is_windowed) {
        windowNoticeHtml = 
            '<div style="background:rgba(59,130,246,0.06); border:1px solid rgba(59,130,246,0.2); border-radius:6px; padding:6px 12px; margin-bottom:8px; font-size:0.78rem; color:var(--text-secondary); display:flex; align-items:center; gap:8px;">' +
                '<span>ℹ</span>' +
                '<span>Displaying first <strong>2,500</strong> records in table for smooth high-speed scrolling. Full records are stored in <code>unified_reconciliation.db</code> and included in the Multi-Sheet Excel Export.</span>' +
            '</div>';
    }

    container.innerHTML = 
        '<div style="display:flex; flex-direction:column; width:100%; height:100%; padding:14px; overflow:hidden;">' +
            kpisHtml +
            toolbarHtml +
            windowNoticeHtml +
            '<div id="cross-recon-table-container" class="data-table-container" style="flex:1; margin-top:2px; display:flex; flex-direction:column; min-height:0;"></div>' +
        '</div>';

    renderCrossReconTable(rows);
}

function filterCrossRecon(flagCode) {
    currentReconFilter = flagCode;
    if (window.pywebview && pywebview.api && pywebview.api.get_cross_reconciliation_page) {
        pywebview.api.get_cross_reconciliation_page(flagCode, 0, 2500, crossReconSearchQuery).then(function(res) {
            var rows = (res && res.rows) ? res.rows : [];
            if (crossReconData) {
                crossReconData.currentRows = rows;
            }
            renderCrossReconDashboard(rows);
        }).catch(function(err) {
            console.error("Failed to filter cross recon:", err);
            showToast("Error loading forensic records: " + err, "error");
        });
    } else {
        renderCrossReconDashboard();
    }
}

var _searchDebounceTimer = null;
function onCrossReconSearch(val) {
    crossReconSearchQuery = val || '';
    clearTimeout(_searchDebounceTimer);
    _searchDebounceTimer = setTimeout(function() {
        if (window.pywebview && pywebview.api && pywebview.api.get_cross_reconciliation_page) {
            pywebview.api.get_cross_reconciliation_page(currentReconFilter, 0, 2500, crossReconSearchQuery).then(function(res) {
                var rows = (res && res.rows) ? res.rows : [];
                if (crossReconData) {
                    crossReconData.currentRows = rows;
                }
                renderCrossReconTable(rows);
            }).catch(function(err) {
                console.error("Cross recon search failed:", err);
            });
        }
    }, 250);
}

function renderCrossReconTable(rows) {
    var tableWrap = document.getElementById('cross-recon-table-container');
    if (!tableWrap) return;

    if (!rows || rows.length === 0) {
        tableWrap.innerHTML = 
            '<div style="flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.95rem; padding:40px; background:var(--bg-card); border:1px dashed var(--border-color); border-radius:6px;">' +
                '<span style="font-size:2rem; margin-bottom:8px; color:#3b82f6;">ℹ</span>' +
                '<span style="font-weight:600; color:var(--text-primary);">No records match the selected forensic filter or query.</span>' +
            '</div>';
        return;
    }

    var columns = [
        'Audit_Flag', 'Account_Number', 'PayBill_Employee_Name', 'POL_Payee_Name',
        'PayBill_Net_Salary', 'POL_Amount_Paid', 'Net_Difference', 'UTR_Number',
        'PayBill_DDO', 'POL_DDO', 'POL_Payment_Date', 'Audit_Finding'
    ];

    renderDataTable('cross-recon-table-container', columns, rows, {
        checkboxes: false,
        groupByCol: null,
        onRowClick: function(row) {
            openCrossReconInspector(row);
        }
    });
}

// ── 5. Side-by-Side Transaction Forensic Dossier Inspector ─────────────────
function openCrossReconInspector(row) {
    if (!row) return;

    var modal = document.getElementById('cross-recon-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'cross-recon-modal';
        modal.className = 'modal-backdrop';
        modal.style.cssText = 'position:fixed; top:0; left:0; width:100vw; height:100vh; background:rgba(0,0,0,0.7); z-index:10000; display:flex; align-items:center; justify-content:center; padding:20px;';
        document.body.appendChild(modal);
    }

    var flagColor = '#3b82f6';
    var flagStr = String(row.Audit_Flag || '');
    if (flagStr.includes('CR-01') || flagStr.includes('CR-02') || flagStr.includes('CR-04')) {
        flagColor = '#ef4444';
    } else if (flagStr.includes('CR-03') || flagStr.includes('CR-06')) {
        flagColor = '#f59e0b';
    } else if (flagStr.includes('RECONCILED')) {
        flagColor = '#16a34a';
    }

    modal.innerHTML = 
        '<div style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:12px; width:100%; max-width:880px; max-height:92vh; display:flex; flex-direction:column; box-shadow:var(--shadow-xl); overflow:hidden;">' +
            '<div style="padding:16px 20px; border-bottom:1px solid var(--border-color); display:flex; align-items:center; justify-content:space-between; background:var(--bg-secondary);">' +
                '<div>' +
                    '<div style="display:flex; align-items:center; gap:8px;">' +
                        '<span style="font-size:0.75rem; font-weight:700; padding:3px 10px; border-radius:12px; background:' + flagColor + '20; color:' + flagColor + '; border:1px solid ' + flagColor + '40;">' + _escHtml(row.Audit_Flag || '') + '</span>' +
                        '<strong style="font-size:1.05rem; color:var(--text-primary);">Comparative Forensic Dossier</strong>' +
                    '</div>' +
                    '<div style="font-size:0.8rem; color:var(--text-muted); margin-top:2px;">Bill Reference: ' + _escHtml(row.Bill_ID || row.POL_Bill_Reference || 'N/A') + ' | Bank Account: ' + _escHtml(row.Account_Number || row.Registered_PayBill_Account || '') + '</div>' +
                '</div>' +
                '<button onclick="closeCrossReconInspector()" style="background:none; border:none; font-size:1.5rem; color:var(--text-muted); cursor:pointer;">&times;</button>' +
            '</div>' +
            
            '<div style="padding:20px; overflow-y:auto; display:flex; flex-direction:column; gap:16px;">' +
                // Forensic Finding Box
                '<div style="background:' + flagColor + '10; border:1px solid ' + flagColor + '30; border-radius:8px; padding:12px 16px; font-size:0.85rem; color:var(--text-primary); display:flex; align-items:flex-start; gap:10px;">' +
                    '<span style="font-size:1.2rem;">💡</span>' +
                    '<div><strong>Forensic Observation:</strong> ' + _escHtml(row.Audit_Finding || 'No anomalies detected.') + '</div>' +
                '</div>' +

                // Side-by-Side Comparison
                '<div style="display:grid; grid-template-columns: 1fr 1fr; gap:16px;">' +
                    // Left: Paybill Entitlement
                    '<div style="background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:8px; padding:16px;">' +
                        '<div style="font-size:0.82rem; font-weight:700; color:#3b82f6; text-transform:uppercase; margin-bottom:12px; display:flex; align-items:center; gap:6px;">' +
                            '<span>📋</span> PayBill Entitlement (HRMS / DDO)' +
                        '</div>' +
                        '<div style="display:flex; flex-direction:column; gap:8px; font-size:0.85rem;">' +
                            '<div><span style="color:var(--text-muted);">Employee Name:</span> <strong style="color:var(--text-primary);">' + _escHtml(row.PayBill_Employee_Name || 'N/A (Off-the-Book)') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Employee Code:</span> <strong>' + _escHtml(row.PayBill_Employee_Code || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Designation:</span> <strong>' + _escHtml(row.Designation || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">DDO Office:</span> <strong>' + _escHtml(row.PayBill_DDO || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Month / Period:</span> <strong>' + _escHtml(row.PayBill_Month || 'N/A') + '</strong></div>' +
                            '<div style="height:1px; background:var(--border-color); margin:4px 0;"></div>' +
                            '<div><span style="color:var(--text-muted);">Gross Salary:</span> <strong>₹' + (row.PayBill_Gross ? Number(row.PayBill_Gross).toLocaleString() : 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Total Deduction:</span> <strong>₹' + (row.PayBill_Deduction ? Number(row.PayBill_Deduction).toLocaleString() : 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted); font-weight:700;">Approved Net Pay:</span> <strong style="color:#16a34a; font-size:1.05rem;">₹' + (row.PayBill_Net_Salary ? Number(row.PayBill_Net_Salary).toLocaleString() : '0.00') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Registered A/c:</span> <code style="background:var(--bg-card); padding:2px 6px; border-radius:4px;">' + _escHtml(row.Registered_PayBill_Account || row.Account_Number || 'N/A') + '</code></div>' +
                        '</div>' +
                    '</div>' +

                    // Right: POL Treasury Realization
                    '<div style="background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:8px; padding:16px;">' +
                        '<div style="font-size:0.82rem; font-weight:700; color:#16a34a; text-transform:uppercase; margin-bottom:12px; display:flex; align-items:center; gap:6px;">' +
                            '<span>🏛️</span> Treasury Realization (POL Banking)' +
                        '</div>' +
                        '<div style="display:flex; flex-direction:column; gap:8px; font-size:0.85rem;">' +
                            '<div><span style="color:var(--text-muted);">Beneficiary Payee:</span> <strong style="color:var(--text-primary);">' + _escHtml(row.POL_Payee_Name || 'N/A (Unrealized)') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Party Code:</span> <strong>' + _escHtml(row.POL_Party_Code || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Treasury DDO:</span> <strong>' + _escHtml(row.POL_DDO || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Voucher No:</span> <strong>' + _escHtml(row.POL_Voucher_No || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Payment Date:</span> <strong>' + _escHtml(row.POL_Payment_Date || 'N/A') + '</strong></div>' +
                            '<div style="height:1px; background:var(--border-color); margin:4px 0;"></div>' +
                            '<div><span style="color:var(--text-muted); font-weight:700;">Realized Treasury Payout:</span> <strong style="color:#16a34a; font-size:1.05rem;">₹' + (row.POL_Amount_Paid ? Number(row.POL_Amount_Paid).toLocaleString('en-IN') : '0.00') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted); font-weight:700;">Net Difference:</span> <strong style="font-size:1.05rem; color:' + (Number(row.Net_Difference) > 0 ? '#f59e0b' : Number(row.Net_Difference) < 0 ? '#60a5fa' : '#16a34a') + ';">' + (Number(row.Net_Difference) > 0 ? '+₹' : Number(row.Net_Difference) < 0 ? '-₹' : '₹') + Math.abs(Number(row.Net_Difference || 0)).toLocaleString('en-IN') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">Credited Bank A/c:</span> <code style="background:var(--bg-card); padding:2px 6px; border-radius:4px; color:' + (row.Disbursed_POL_Account && row.Registered_PayBill_Account && row.Disbursed_POL_Account !== row.Registered_PayBill_Account ? '#ef4444' : 'inherit') + ';">' + _escHtml(row.Disbursed_POL_Account || row.Account_Number || 'N/A') + '</code></div>' +
                            '<div><span style="color:var(--text-muted);">Bank IFSC Code:</span> <strong>' + _escHtml(row.IFSC_Code || 'N/A') + '</strong></div>' +
                            '<div><span style="color:var(--text-muted);">RBI / Bank UTR:</span> <code style="background:var(--bg-card); padding:2px 6px; border-radius:4px; font-weight:700; color:#60a5fa;">' + _escHtml(row.UTR_Number || 'N/A') + '</code></div>' +
                        '</div>' +
                    '</div>' +
                '</div>' +
            '</div>' +

            '<div style="padding:12px 20px; border-top:1px solid var(--border-color); display:flex; justify-content:flex-end; background:var(--bg-secondary);">' +
                '<button class="btn btn-secondary btn-sm" onclick="closeCrossReconInspector()">Close</button>' +
            '</div>' +
        '</div>';

    modal.style.display = 'flex';
}

function closeCrossReconInspector() {
    var modal = document.getElementById('cross-recon-modal');
    if (modal) modal.style.display = 'none';
}

// ── 6. Multi-Sheet Excel Exporter ─────────────────────────────────────────
function exportCrossReconReport(unmask) {
    if (!crossReconData) {
        showToast('No reconciliation data to export. Please run analysis first.', 'warning');
        return;
    }

    var maskFlag = (typeof unmask === 'boolean') ? !unmask : (typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false);
    showToast('Generating Multi-Sheet CAG Audit Excel Report...', 'info');
    if (window.pywebview && pywebview.api && pywebview.api.export_cross_reconciliation_report) {
        pywebview.api.export_cross_reconciliation_report(null, !maskFlag, maskFlag).then(function(res) {
            if (res && res.cancelled) {
                return;
            }
            if (res && res.success) {
                showToast('Report exported successfully to ' + res.filename, 'success');
                if (typeof showExportDoneDialog === 'function') {
                    showExportDoneDialog(
                        res.filename || 'POL_PayBill_Cross_Audit_Report.xlsx',
                        res.filepath,
                        'POL ↔ PayBill Cross-Reconciliation Report'
                    );
                }
            } else if (res && res.error) {
                showToast('Export failed: ' + res.error, 'error');
            }
        }).catch(function(err) {
            showToast('Export error: ' + err, 'error');
        });
    }
}
