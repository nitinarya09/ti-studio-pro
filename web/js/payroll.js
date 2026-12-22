/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro v3.1 — PayRoll Analyser UI Logic
   Screen 1: File selection | Screen 2: Preview | Screen 3: Analysis
   Includes UC-1 to UC-10, Dashboard, Employee Inspector, Case Management,
   Summary/Detail Toggle, and Multi-Sheet Excel Export.
   ═══════════════════════════════════════════════════════════════ */

var selectedPayrollFiles = [];
var skippedPayrollFiles = [];
var payrollMergeResult = null;
var payrollAnalysisResults = {};
var currentPayrollFlag = null;
var currentPayrollView = 'summary'; // 'summary' or 'detail'
var isShowingPayrollDashboard = false;

// Flag Definitions & Metadata — Human-Readable Check Naming
var payrollFlagDefinitions = {
    1: { uc: "Check 1", title: "Missing / Duplicate GPF/PRAN", fullTitle: "Check 1: Missing or Duplicate GPF / PRAN", cat: "audit", risk: "LOW / REVIEW", auditNote: "Field Audit Finding: Officers on deputation / transferred from MP Finance Service (म.प्र. वित्त सेवा); verify against original GPF series." },
    2: { uc: "Check 2", title: "Abnormal Basic Pay Exceeding Scale", fullTitle: "Check 2: Abnormal Basic Pay Exceeding Scale", cat: "audit", risk: "MEDIUM / REVIEW", auditNote: "Field Audit Finding: Senior Grade (प्रवर श्रेणी), Time Scale / MACP (क्रमोन्नति), 7th Pay Table fixation, or legitimate arrears." },
    3: { uc: "Check 3", title: "HRA Exceeding Ceiling", fullTitle: "Check 3: HRA Exceeding Permissible Ceiling (>10% / IAS)", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: 10% calculated on 7th CPC basic instead of 6th CPC last pay base; verify against city classification rules." },
    4: { uc: "Check 4", title: "HRA Without Basic Pay (Regular)", fullTitle: "Check 4: HRA Drawn Without Basic Pay (Regular Bills)", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: Arrear bills excluded; separate HRA arrear drawn under Head 11-006 due to regular budget shortage." },
    5: { uc: "Check 5", title: "Multiple Designations", fullTitle: "Check 5: Multiple Designations for Same Employee", cat: "audit", risk: "MEDIUM / REVIEW", auditNote: "Field Audit Finding: Promotion / cadre change (e.g. Medical Officer ➔ Specialist, Asst Gr-II ➔ Gr-I) while employee code remains same." },
    6: { uc: "Check 6", title: "Multiple Names", fullTitle: "Check 6: Multiple Names for Same Employee", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: Surname change after marriage or minor typographical spelling errors across pay records." },
    7: { uc: "Check 7", title: "Shared Bank Account", fullTitle: "Check 7: Shared Bank Account Across Codes", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: Shared bank account across employee codes (spouse accounts or 14-digit truncation ending 0000)." },
    8: { uc: "Check 8", title: "High Bill Frequency (>14 / Dup)", fullTitle: "Check 8: High Salary Bill Frequency (Multiple / Duplicate Bills)", cat: "audit", risk: "LOW / REVIEW", auditNote: "Field Audit Finding: Multiple salary bills drawn in single period (withheld salary release, regular arrears, DA/HRA arrears)." },
    9: { uc: "Check 9", title: "Irregular Basic Pay Variations", fullTitle: "Check 9: Irregular Basic Pay Variations During Year", cat: "audit", risk: "LOW / REVIEW", auditNote: "Field Audit Finding: Basic pay variation verified against 7th Pay Table, senior scale, and regular 3% annual increments." },
    10: { uc: "Check 10", title: "Wrong DA Percentage", fullTitle: "Check 10: Wrong DA Percentage Validation (6th & 7th CPC)", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: 7th CPC DA drawn at rate higher than sanctioned government schedule rates." },
    11: { uc: "Check 11", title: "Manpower Working vs Sanctioned", fullTitle: "Check 11: Manpower Working vs Sanctioned Posts", cat: "audit", risk: "HIGH / REVIEW", auditNote: "Field Audit Finding: Actual working strength exceeded sanctioned cadre posts in health/medical departments." },
    101: { uc: "Check 12", title: "Minimum GPF Deduction (6%)", fullTitle: "Check 12: Minimum GPF Deduction Compliance (6%)", cat: "statutory", risk: "LOW / REVIEW", auditNote: "Statutory Rule: Employees must contribute a minimum of 6% of (Basic + DA) to GPF/DPF; deductions should not appear in both GPF and DPF." },
    102: { uc: "Check 13", title: "Income Tax TDS Compliance", fullTitle: "Check 13: Income Tax TDS Compliance", cat: "statutory", risk: "MEDIUM / REVIEW", auditNote: "Statutory Rule: Employees with taxable annual income exceeding threshold must have at least 90% of due tax deducted at source." }
};

var payrollFlagCategories = [
    {
        title: "Audit Red Flags (Checks 1 to 11)",
        flags: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    },
    {
        title: "Statutory Compliance (Checks 12 & 13)",
        flags: [101, 102]
    }
];

function initPayroll() {
    initPayrollFiles();
    initPayrollPreview();
}

// ══════════════════════════════════════════════════════════════
// Screen 1: File Selection
// ══════════════════════════════════════════════════════════════
function initPayrollFiles() {
    var panel = document.getElementById('panel-payroll-files');
    if (!panel) return;
    panel.innerHTML =
        '<div class="page-header">' +
            '<h1 class="page-title">Step 1: Select PayRoll Files</h1>' +
            '<p class="page-subtitle">Choose XLS, XLSX, or CSV payroll reports to clean, normalize, and merge</p>' +
        '</div>' +
        '<div style="display:flex;gap:16px;margin-bottom:18px;">' +
            '<div class="action-card" style="flex:1;padding:24px;" onclick="selectPayrollSingleFile()">' +
                '<div class="action-card-icon">💵</div>' +
                '<div class="action-card-title">Select Payroll Files</div>' +
                '<p class="text-muted" style="font-size:0.78rem;position:relative;">Choose one or more Excel or CSV files</p>' +
            '</div>' +
            '<div class="action-card" style="flex:1;padding:24px;" onclick="selectPayrollFolder()">' +
                '<div class="action-card-icon">📁</div>' +
                '<div class="action-card-title">Select Payroll Folder</div>' +
                '<p class="text-muted" style="font-size:0.78rem;position:relative;">Load all Excel and CSV files from a folder</p>' +
            '</div>' +
        '</div>' +
        '<div id="payroll-file-summary" class="status-bar" style="display:none"></div>' +
        '<div id="payroll-file-list-container" class="file-list">' +
            '<div id="payroll-file-list-placeholder" style="padding:18px 14px;color:var(--text-muted);font-size:0.85rem;">No payroll files selected yet. Use the cards above to add files (.xlsx, .xls, .csv).</div>' +
        '</div>' +
        '<div style="display:flex;justify-content:center;margin-top:24px;">' +
            '<button id="payroll-merge-btn" class="btn btn-primary" style="padding:14px 48px;font-size:1.05rem;font-weight:700;letter-spacing:0.5px;min-width:260px;" onclick="startPayrollMerge()" disabled>Clean, Merge &amp; Load →</button>' +
        '</div>';
}

async function selectPayrollSingleFile() {
    try {
        var files = await pywebview.api.select_files();
        if (files && files.length > 0) {
            files.forEach(function(f) {
                if (selectedPayrollFiles.indexOf(f) === -1) selectedPayrollFiles.push(f);
            });
            renderPayrollFileList();
        }
    } catch(e) { showToast('Error selecting files: ' + e, 'error'); }
}

async function selectPayrollFolder() {
    try {
        var folder = await pywebview.api.select_folder();
        if (folder) {
            var files = await pywebview.api.get_excel_files_in_folder(folder);
            if (files && files.length > 0) {
                files.forEach(function(f) {
                    if (selectedPayrollFiles.indexOf(f) === -1) selectedPayrollFiles.push(f);
                });
                renderPayrollFileList();
            } else {
                showToast('No Excel or CSV files found in the selected folder', 'error');
            }
        }
    } catch(e) { showToast('Error: ' + e, 'error'); }
}

function renderPayrollFileList() {
    var container = document.getElementById('payroll-file-list-container');
    var placeholder = document.getElementById('payroll-file-list-placeholder');
    var summary = document.getElementById('payroll-file-summary');
    var mergeBtn = document.getElementById('payroll-merge-btn');

    if (!container) return;

    if (selectedPayrollFiles.length === 0) {
        if (placeholder) placeholder.style.display = 'block';
        if (summary) summary.style.display = 'none';
        if (mergeBtn) mergeBtn.disabled = true;
        
        var rows = container.querySelectorAll('.file-item');
        rows.forEach(function(r) { r.remove(); });
        
        if (window.pywebview && pywebview.api) {
            pywebview.api.save_session_state({ "last_selected_payroll_files": [] });
        }
        return;
    }

    if (placeholder) placeholder.style.display = 'none';
    if (summary) {
        summary.style.display = 'block';
        summary.textContent = selectedPayrollFiles.length + ' file(s) selected';
    }

    var rows = container.querySelectorAll('.file-item');
    rows.forEach(function(r) { r.remove(); });

    var frag = document.createDocumentFragment();
    selectedPayrollFiles.forEach(function(f, i) {
        var name = f.split('\\').pop().split('/').pop();
        var color = FILE_COLORS[i % FILE_COLORS.length];
        var div = document.createElement('div');
        div.className = 'file-item';
        div.innerHTML =
            '<span>📄</span>' +
            '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;color:' + color + ';font-weight:500;">' + _escHtml(name) + '</span>' +
            '<button class="btn-icon" onclick="removePayrollFile(' + i + ')" title="Remove">✕</button>';
        frag.appendChild(div);
    });
    container.appendChild(frag);
    if (mergeBtn) mergeBtn.disabled = false;

    if (window.pywebview && pywebview.api) {
        pywebview.api.save_session_state({ "last_selected_payroll_files": selectedPayrollFiles });
    }
}

function removePayrollFile(idx) {
    selectedPayrollFiles.splice(idx, 1);
    renderPayrollFileList();
}

async function cancelPayrollMerge() {
    if (window.pywebview && pywebview.api && pywebview.api.cancel_payroll_merge) {
        try {
            await pywebview.api.cancel_payroll_merge();
        } catch(e) {
            console.error('Failed to cancel payroll merge:', e);
        }
    }
}

async function startPayrollMerge() {
    if (selectedPayrollFiles.length === 0) return;
    showProgress('Parsing and merging payroll files with Polars...', { onCancel: cancelPayrollMerge });
    try {
        await pywebview.api.start_payroll_merge(selectedPayrollFiles);
    } catch(e) {
        hideProgress();
        showToast('Payroll merge failed: ' + e, 'error');
        var btn = document.getElementById('payroll-merge-btn');
        if (btn) btn.disabled = false;
    }
}

// ── Callbacks from Python ─────────────────────────────────────
function onPayrollMergeProgress(data) {
    updateProgress(data.percent || data, data.message || '');
}

function onPayrollMergeComplete(data) {
    hideProgress();
    payrollMergeResult = data;
    skippedPayrollFiles = data.skipped_files || [];
    showToast('Successfully merged ' + (data.total_rows || 0).toLocaleString() + ' employee records!', 'success');
    initPayrollPreviewTable(data);
    navigatePayroll('preview');
}

function onPayrollMergeCancelled(data) {
    hideProgress();
    var msg = (typeof data === 'string') ? data : ((data && data.message) || 'Payroll merge cancelled by user.');
    showToast(msg, 'warning');
    var btn = document.getElementById('payroll-merge-btn');
    if (btn) btn.disabled = false;
}

function onPayrollMergeError(data) {
    hideProgress();
    var msg = (typeof data === 'string') ? data : (data.message || 'Unknown error');
    showToast('Payroll merge failed: ' + msg, 'error');
    var btn = document.getElementById('payroll-merge-btn');
    if (btn) btn.disabled = false;
}

// ══════════════════════════════════════════════════════════════
// Screen 2: Data Preview
// ══════════════════════════════════════════════════════════════
function initPayrollPreview() {
    var panel = document.getElementById('panel-payroll-preview');
    if (!panel) return;
    panel.innerHTML =
        '<div class="page-header" style="display:flex;justify-content:space-between;align-items:flex-start;">' +
            '<div>' +
                '<h1 class="page-title">Step 2: Payroll Database Preview</h1>' +
                '<p id="payroll-preview-stats" class="page-subtitle">Loading...</p>' +
            '</div>' +
            '<div style="display:flex;gap:8px;">' +
                '<button class="btn btn-secondary btn-sm" onclick="navigatePayroll(\'files\')">← Back</button>' +
                '<button class="btn btn-secondary btn-sm" id="payroll-skipped-btn" onclick="showPayrollSkippedFiles()" style="display:none">Skipped Files</button>' +
                '<button class="btn btn-secondary btn-sm export-btn" id="payroll-export-btn" onclick="togglePayrollPreviewExportMenu(event)">Export ▾</button>' +
                '<button class="btn btn-primary btn-sm" style="background:#2563eb;" onclick="navigatePayroll(\'analysis\')">Proceed to Analysis →</button>' +
            '</div>' +
        '</div>' +
        '<div id="payroll-preview-table" class="data-table-container" style="flex:1"></div>';
}

function togglePayrollPreviewExportMenu(event) {
    event.stopPropagation();
    var menu = document.getElementById('payroll-export-menu');
    if (!menu) return;
    if (menu.style.display === 'none' || !menu.style.display) {
        var rect = event.currentTarget.getBoundingClientRect();
        menu.style.top = (rect.bottom + 4) + 'px';
        menu.style.left = rect.left + 'px';
        menu.style.display = 'block';
    } else {
        menu.style.display = 'none';
    }
}

async function exportPayrollMergedData(format, largeChoice) {
    var menu = document.getElementById('payroll-export-menu');
    if (menu) menu.style.display = 'none';

    showExportSpinner(format === 'csv' ? 'Exporting merged payroll database to CSV…' : 'Exporting merged payroll database to Excel…');
    try {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_merged_payroll(format, largeChoice, maskFlag);
        if (res && res.prompt_large_dataset) {
            hideExportSpinner();
            showLargePayrollExportPromptDialog(res);
            return;
        }
        if (res && res.error) {
            hideExportSpinner();
            showToast('Export error: ' + res.error, 'error');
        } else if (!res) {
            // User cancelled file dialog
            hideExportSpinner();
        }
        // Success is handled by onExportComplete callback from Python
    } catch(e) {
        hideExportSpinner();
        showToast('Export failed: ' + e, 'error');
    }
}

function showLargePayrollExportPromptDialog(info) {
    var existing = document.getElementById('large-export-modal');
    if (existing) existing.remove();

    var formattedCount = Number(info.total_rows).toLocaleString('en-IN');
    var flagTitle = info.flag_title || 'Merged Payroll Database';

    var modal = document.createElement('div');
    modal.id = 'large-export-modal';
    modal.className = 'custom-modal-overlay';
    modal.innerHTML = `
        <div class="custom-modal large-export-modal-box">
            <div class="large-export-header">
                <div class="large-export-icon-badge">⚡</div>
                <div>
                    <h3 class="large-export-title">Large Dataset Detected</h3>
                    <div class="large-export-subtitle">${flagTitle} &bull; <strong>${formattedCount}</strong> Records</div>
                </div>
            </div>

            <div class="large-export-body">
                <p class="large-export-desc">
                    The merged payroll database contains <strong>${formattedCount}</strong> records, which exceeds Microsoft Excel's single-sheet limit of <strong>1,048,576 rows</strong>.
                    Please select your preferred export format:
                </p>

                <div class="large-export-options">
                    <div class="large-export-card" id="large-opt-payroll-excel">
                        <div class="large-export-card-icon">📑</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Split Excel Workbook (.xlsx)
                                <span class="large-export-badge-rec">Excel Native</span>
                            </div>
                            <div class="large-export-card-desc">
                                Splits data across sequential tabs (<code>Part 1</code>, <code>Part 2</code>, etc.) in a single Excel file. Includes styling and zebra striping.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="large-opt-payroll-csv">
                        <div class="large-export-card-icon">📊</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Single Continuous CSV (.csv)
                                <span class="large-export-badge-db">Fastest / DB Ready</span>
                            </div>
                            <div class="large-export-card-desc">
                                Exports all ${formattedCount} records into one continuous flat CSV file with UTF-8 encoding. Ideal for Power BI, SQL databases, or Pandas.
                            </div>
                        </div>
                    </div>
                </div>
                ${typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('modal') : ''}
            </div>

            <div class="large-export-footer">
                <button class="btn btn-secondary" id="large-export-payroll-cancel">Cancel</button>
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    document.getElementById('large-opt-payroll-excel').onclick = function() {
        modal.remove();
        exportPayrollMergedData('excel', 'split_excel');
    };

    document.getElementById('large-opt-payroll-csv').onclick = function() {
        modal.remove();
        exportPayrollMergedData('csv', 'single_csv');
    };

    document.getElementById('large-export-payroll-cancel').onclick = function() {
        modal.remove();
    };
}

function initPayrollPreviewTable(data) {
    var stats = document.getElementById('payroll-preview-stats');
    if (stats) stats.textContent = (data.total_rows || 0).toLocaleString() + ' employee records · ' + (data.columns || []).length + ' columns';
    
    var btn = document.getElementById('payroll-skipped-btn');
    if (btn) {
        btn.style.display = 'inline-flex';
        var count = (data.skipped_files || []).length;
        btn.textContent = count > 0 ? ('⚠ Skipped Files (' + count + ')') : 'Skipped Files';
        btn.style.background = count > 0 ? 'rgba(245,158,11,0.15)' : '';
        btn.style.borderColor = count > 0 ? 'var(--warning)' : '';
        btn.style.color      = count > 0 ? 'var(--warning)' : '';
    }
    if (data.preview && data.preview.length > 0) {
        renderDataTable('payroll-preview-table', data.columns, data.preview, { maxRows: 100 });
    }
}
var renderPayrollPreviewTable = initPayrollPreviewTable;
window.renderPayrollPreviewTable = initPayrollPreviewTable;

function showPayrollSkippedFiles() {
    var body = document.getElementById('skipped-body');
    if (!body) return;
    body.innerHTML = skippedPayrollFiles.length === 0
        ? '<p>No files were skipped.</p>'
        : '<ul style="list-style:none;padding:0;margin:0;">' + skippedPayrollFiles.map(function(f) {
            var escaped = _escHtml(f);
            var jsEscaped = f.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
            return '<li style="margin-bottom:8px;padding:8px 12px;background:rgba(245,158,11,0.06);border:1px solid rgba(245,158,11,0.15);border-radius:4px;cursor:pointer;display:flex;align-items:center;gap:8px;transition:background 0.2s;" onclick="openPayrollSkippedFile(\'' + jsEscaped + '\')" onmouseover="this.style.background=\'rgba(245,158,11,0.12)\'" onmouseout="this.style.background=\'rgba(245,158,11,0.06)\'">' +
                       '<span style="color:#f59e0b;font-size:1.1rem;">⚠</span>' +
                       '<span style="flex:1;font-family:monospace;font-size:0.85rem;color:var(--text);word-break:break-all;">' + escaped + '</span>' +
                       '<span class="text-muted" style="font-size:0.75rem;border-bottom:1px dashed var(--text-muted);">Click to open</span>' +
                   '</li>';
          }).join('') + '</ul>';
    document.getElementById('skipped-modal').style.display = 'flex';
}

function closePayrollSkippedFiles() {
    var modal = document.getElementById('skipped-modal');
    if (modal) modal.style.display = 'none';
}
window.closePayrollSkippedFiles = closePayrollSkippedFiles;

function closeSkippedModal() {
    var staticModal = document.getElementById('skipped-modal');
    if (staticModal) staticModal.style.display = 'none';
    var dynModal = document.getElementById('skipped-files-modal');
    if (dynModal) dynModal.remove();
}
window.closeSkippedModal = closeSkippedModal;

function openPayrollSkippedFile(filepath) {
    if (window.pywebview && pywebview.api) {
        pywebview.api.open_file(filepath).then(function(res) {
            if (res && res.error) {
                showToast('Failed to open file: ' + res.error, 'error');
            } else {
                showToast('Opening file...', 'success');
            }
        });
    }
}

function _escHtml(str) {
    if (str === undefined || str === null) return '';
    var s = String(str);
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// ══════════════════════════════════════════════════════════════
// Screen 3: Payroll Analysis & Red Flags
// ══════════════════════════════════════════════════════════════

function initPayrollAnalysis() {
    var sidebar = document.getElementById('payroll-flag-sidebar');
    if (!sidebar) return;
    
    sidebar.innerHTML = 
        '<div style="padding:10px 12px 6px 12px; display:flex; flex-direction:column; gap:8px;">' +
            '<button id="payroll-run-all-btn" class="btn btn-primary btn-sm" style="width:100%; justify-content:center; gap:8px; font-weight:700; background:#2563eb;" onclick="runAllPayrollChecks()">' +
                '<span id="payroll-run-all-icon">▶</span> <span id="payroll-run-all-text">Run All Checks</span>' +
            '</button>' +
            '<div id="payroll-run-all-progress-wrap" style="display:none; flex-direction:column; gap:4px; padding:6px 8px; background:var(--bg-elevated); border:1px solid var(--border-color); border-radius:6px;">' +
                '<div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--text-secondary);">' +
                    '<span id="payroll-run-all-status" style="max-width:140px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">Starting...</span>' +
                    '<span id="payroll-run-all-count">0/13</span>' +
                '</div>' +
                '<div style="width:100%; height:4px; background:var(--bg-secondary); border-radius:2px; overflow:hidden;">' +
                    '<div id="payroll-run-all-progress-bar" style="width:0%; height:100%; background:#2563eb; transition:width 0.2s ease;"></div>' +
                '</div>' +
            '</div>' +
            '<button id="payroll-nav-dashboard-btn" class="btn btn-secondary btn-sm" style="width:100%; justify-content:center; gap:8px; font-weight:700; background:linear-gradient(135deg, rgba(37,99,235,0.15), rgba(124,58,237,0.15)); border:1px solid rgba(37,99,235,0.3); color:#60a5fa;" onclick="renderPayrollDashboard()">' +
                '<span>📊</span> Red Flag Dashboard' +
            '</button>' +
        '</div>' +
        '<div class="flag-search-container" style="padding-top:4px;">' +
            '<label for="payroll-flag-search" class="sr-only">Search PayRoll audit checks</label>' +
'<input type="text" id="payroll-flag-search" class="flag-search-input" aria-label="Search PayRoll audit checks" placeholder="Search checks..." oninput="filterPayrollFlags()">' +
        '</div>' +
        '<div class="flag-categories-list" id="payroll-flag-categories-list"></div>' +
        '<div style="padding:12px; border-top:1px solid var(--border-color); background:var(--bg-secondary);">' +
            '<button class="btn btn-secondary" style="width:100%; justify-content:center;" onclick="navigatePayroll(\'preview\')">← Back to Preview</button>' +
        '</div>';
        
    renderPayrollFlagItemsList();
    loadPayrollFlag(1); // Default to UC-1
}

function renderPayrollFlagItemsList() {
    var container = document.getElementById('payroll-flag-categories-list');
    if (!container) return;
    
    var html = '';
    payrollFlagCategories.forEach(function(cat) {
        html += '<div class="flag-category">' +
                    '<div class="flag-category-title">' + _escHtml(cat.title) + '</div>' +
                    '<div class="flag-category-items">';

        cat.flags.forEach(function(num) {
            var def = payrollFlagDefinitions[num] || { title: "Flag " + num, uc: "FLAG-" + num };
            var cached = payrollAnalysisResults[num];
            var countHtml = '';
            var flaggedActiveCls = '';
            if (cached) {
                var count = (cached.flagged_count !== undefined) ? cached.flagged_count : (cached.flagged ? cached.flagged.length : 0);
                countHtml = '<span class="flag-count-badge">' + count.toLocaleString() + '</span>';
                if (count > 0) flaggedActiveCls = ' flagged-active';
            } else {
                countHtml = '<span class="flag-count-badge">—</span>';
            }
            
            var activeCls = (!isShowingPayrollDashboard && currentPayrollFlag === num) ? ' active' : '';
            html += '<div class="flag-item' + activeCls + flaggedActiveCls + '" id="payroll-flag-item-' + num + '" role="button" tabindex="0" onclick="loadPayrollFlag(' + num + ')">' +
                        '<span class="flag-item-text" title="' + _escHtml(def.fullTitle || def.title) + '">' + _escHtml(def.title) + '</span>' +
                        countHtml +
                    '</div>';
        });

        html += '</div></div>';
    });
    
    container.innerHTML = html;
}

function filterPayrollFlags() {
    var query = (document.getElementById('payroll-flag-search').value || '').toLowerCase().trim();
    Object.keys(payrollFlagDefinitions).forEach(function(numKey) {
        var num = parseInt(numKey);
        var itemEl = document.getElementById('payroll-flag-item-' + num);
        if (itemEl) {
            var def = payrollFlagDefinitions[num];
            var text = (def.title + " " + def.fullTitle + " " + def.uc).toLowerCase();
            itemEl.style.display = (text.indexOf(query) !== -1) ? 'flex' : 'none';
        }
    });
}

function setPayrollActiveFlag(flagNum) {
    isShowingPayrollDashboard = false;
    document.querySelectorAll('#payroll-flag-sidebar .flag-item').forEach(function(el) {
        el.classList.remove('active');
    });
    var dBtn = document.getElementById('payroll-nav-dashboard-btn');
    if (dBtn) dBtn.style.borderColor = 'rgba(37,99,235,0.3)';

    var el = document.getElementById('payroll-flag-item-' + flagNum);
    if (el) el.classList.add('active');
}

// ══════════════════════════════════════════════════════════════
// Red Flag Dashboard View
// ══════════════════════════════════════════════════════════════
async function renderPayrollDashboard() {
    isShowingPayrollDashboard = true;
    currentPayrollFlag = null;
    document.querySelectorAll('#payroll-flag-sidebar .flag-item').forEach(function(el) { el.classList.remove('active'); });
    var dBtn = document.getElementById('payroll-nav-dashboard-btn');
    if (dBtn) dBtn.style.borderColor = '#2563eb';

    var content = document.getElementById('payroll-flag-content');
    if (!content) return;

    content.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-secondary);">⏳ Loading Red Flag Dashboard metrics...</div>';

    try {
        var stats = await pywebview.api.get_payroll_dashboard_stats();
        if (!stats) stats = {};

        var totalFlaggedCases = 0;
        var checksWithAnomalies = 0;
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102].forEach(function(k) {
            var r = payrollAnalysisResults[k];
            if (r) {
                var cnt = (r.flagged_count !== undefined) ? r.flagged_count : (r.flagged ? r.flagged.length : 0);
                if (cnt > 0) {
                    totalFlaggedCases += cnt;
                    checksWithAnomalies++;
                }
            }
        });

        function _kpiFontSize(valStr) {
            if (!valStr) return '1.55rem';
            var len = String(valStr).length;
            if (len >= 22) return '1.02rem';
            if (len >= 18) return '1.14rem';
            if (len >= 15) return '1.24rem';
            if (len >= 12) return '1.38rem';
            return '1.55rem';
        }

        var totalRecsStr = (stats.total_records || 0).toLocaleString('en-IN');
        var uniqueEmpsStr = (stats.unique_employees || 0).toLocaleString('en-IN');
        var uniqueDdosStr = (stats.unique_ddos || 0).toLocaleString('en-IN');
        var flaggedCasesStr = totalFlaggedCases.toLocaleString('en-IN');
        var checksWithAnomaliesStr = String(checksWithAnomalies);

        var html = 
            '<div style="padding:20px 24px; overflow-y:auto; flex:1; display:flex; flex-direction:column; gap:20px;">' +
                '<div style="display:flex; justify-content:space-between; align-items:center;">' +
                    '<div>' +
                        '<h2 style="margin:0; font-size:1.4rem; font-weight:800; letter-spacing:-0.5px;">📊 Payroll Audit &amp; Red Flag Dashboard</h2>' +
                        '<p style="margin:4px 0 0 0; color:var(--text-secondary); font-size:0.85rem;">High-level establishment audit findings, anomaly indicators, and check summary</p>' +
                    '</div>' +
                    '<div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">' +
                        '<button class="btn btn-secondary btn-sm" onclick="exportPayrollFullReport(false)" title="Export comprehensive multi-sheet Excel report">📊 Export Full Audit Workbook</button>' +
                        '<button class="btn btn-secondary btn-sm" id="btn-payroll-export-all-zip" onclick="exportAllPayrollReportsZip()" title="Export all flagged checks and audit summary into a single ZIP archive" style="border-color:rgba(148,163,184,0.4); color:var(--text-secondary); font-weight:600;">📦 Export All Checks (ZIP)</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderPayrollDashboard()">⟳ Refresh</button>' +
                    '</div>' +
                '</div>' +

                '<!-- KPI Metrics -->' +
                '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:14px;">' +
                    '<div class="payroll-dash-kpi" title="Total Payroll Records: ' + totalRecsStr + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">TOTAL PAYROLL RECORDS</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(totalRecsStr) + '; font-weight:800; color:var(--text-primary);">' + totalRecsStr + '</span>' +
                    '</div>' +
                    '<div class="payroll-dash-kpi" title="Unique Employees: ' + uniqueEmpsStr + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">UNIQUE EMPLOYEES</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(uniqueEmpsStr) + '; font-weight:800; color:var(--accent);">' + uniqueEmpsStr + '</span>' +
                    '</div>' +
                    '<div class="payroll-dash-kpi" title="DDOs Analysed: ' + uniqueDdosStr + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">DDOs ANALYSED</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(uniqueDdosStr) + '; font-weight:800; color:#8b5cf6;">' + uniqueDdosStr + '</span>' +
                    '</div>' +
                    '<div class="payroll-dash-kpi" style="border-color:rgba(239,68,68,0.3); background:rgba(239,68,68,0.05);" title="Total Flagged Cases: ' + flaggedCasesStr + '">' +
                        '<span style="font-size:0.72rem; color:#ef4444; font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">TOTAL FLAGGED CASES</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(flaggedCasesStr) + '; font-weight:800; color:#ef4444;">' + flaggedCasesStr + '</span>' +
                    '</div>' +
                    '<div class="payroll-dash-kpi" style="border-color:rgba(245,158,11,0.3); background:rgba(245,158,11,0.05);" title="Checks With Anomalies: ' + checksWithAnomaliesStr + '">' +
                        '<span style="font-size:0.72rem; color:#f59e0b; font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">CHECKS WITH ANOMALIES</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(checksWithAnomaliesStr) + '; font-weight:800; color:#f59e0b;">' + checksWithAnomaliesStr + '</span>' +
                    '</div>' +
                '</div>' +

                '<!-- Audit Checks Matrix -->' +
                '<div>' +
                    '<h3 style="font-size:1.05rem; font-weight:700; margin-bottom:12px;">Audit Red Flag Checks (SDMH Establishment Audit Standards)</h3>' +
                    '<div class="payroll-dashboard-grid">';

        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102].forEach(function(num) {
            var def = payrollFlagDefinitions[num];
            var cached = payrollAnalysisResults[num];
            var cnt = cached ? ((cached.flagged_count !== undefined) ? cached.flagged_count : (cached.flagged ? cached.flagged.length : 0)) : 0;
            var countStr = cached ? (cnt.toLocaleString() + " cases") : "Not Analyzed Yet";
            var countColor = cached ? (cnt > 0 ? "var(--warning)" : "var(--success)") : "var(--text-muted)";

            var riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(255,255,255,0.06); color:var(--text-secondary);">' + _escHtml(def.risk) + '</span>';
            if (def.risk.includes('HIGH')) {
                riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(239,68,68,0.15); color:#ef4444; border:1px solid rgba(239,68,68,0.3);">HIGH REVIEW</span>';
            }

            html += 
                '<div class="payroll-dash-card" onclick="loadPayrollFlag(' + num + ')">' +
                    '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
                        '<span style="font-size:0.8rem; font-weight:800; color:#60a5fa; background:rgba(37,99,235,0.12); padding:2px 6px; border-radius:4px;">' + _escHtml(def.uc) + '</span>' +
                        riskPill +
                    '</div>' +
                    '<div style="font-weight:700; font-size:0.95rem; color:var(--text-primary); line-height:1.3;">' + _escHtml(def.title) + '</div>' +
                    '<div style="font-size:0.78rem; color:var(--text-secondary); line-height:1.4; flex:1;">' + _escHtml(def.auditNote) + '</div>' +
                    '<div style="display:flex; justify-content:space-between; align-items:center; border-top:1px solid var(--border-color); padding-top:10px; margin-top:6px;">' +
                        '<span style="font-size:0.82rem; font-weight:700; color:' + countColor + ';">' + countStr + '</span>' +
                        '<span style="font-size:0.8rem; color:var(--accent); font-weight:600;">Inspect Check →</span>' +
                    '</div>' +
                '</div>';
        });

        html += '</div></div></div>';
        content.innerHTML = html;

    } catch(e) {
        content.innerHTML = '<div class="status-bar text-danger">Failed to load dashboard: ' + _escHtml(String(e)) + '</div>';
    }
}

// ══════════════════════════════════════════════════════════════
// Flag Loading & Execution
// ══════════════════════════════════════════════════════════════
async function loadPayrollFlag(flagNum) {
    setPayrollActiveFlag(flagNum);
    currentPayrollFlag = flagNum;
    currentPayrollView = 'summary';

    // Check cache
    if (payrollAnalysisResults[flagNum]) {
        renderPayrollFlagPanel(payrollAnalysisResults[flagNum]);
        return;
    }

    // Show loading skeleton
    var content = document.getElementById('payroll-flag-content');
    content.innerHTML =
        '<div class="toolbar" style="margin-bottom:8px;">' +
            '<div class="toolbar-spacer"></div>' +
            '<div style="width:105px; height:28px; background:var(--bg-elevated); border-radius:4px;"></div>' +
        '</div>' +
        '<div style="padding:10px 16px; display:flex; align-items:center; justify-content:space-between; border:1px solid var(--border-color); background:var(--bg-card); margin-bottom:8px; border-radius:6px;">' +
            '<span id="payroll-flag-progress-text" style="font-size:0.85rem; color:var(--text-secondary); font-weight:500;">⏳ Running ' + (payrollFlagDefinitions[flagNum] ? payrollFlagDefinitions[flagNum].uc : 'Flag ' + flagNum) + ' analysis...</span>' +
            '<div class="progress-bar-container" style="width:200px; height:6px; margin:0; border-radius:3px;">' +
                '<div id="payroll-flag-progress-bar" class="progress-bar-fill" style="width:0%; height:6px; border-radius:3px;"></div>' +
            '</div>' +
        '</div>' +
        '<div style="flex:1; display:flex; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.9rem;">Processing payroll records with Polars engine...</div>';

    try {
        await pywebview.api.run_payroll_flag_analysis(flagNum);
    } catch(e) {
        showToast('Failed to start analysis: ' + e, 'error');
    }
}

function onPayrollAnalysisProgress(data) {
    var bar = document.getElementById('payroll-flag-progress-bar');
    var txt = document.getElementById('payroll-flag-progress-text');
    if (bar) bar.style.width = (data.percent || 0) + '%';
    if (txt && data.message) txt.textContent = '⏳ ' + data.message;
}

function onPayrollAnalysisComplete(data) {
    payrollAnalysisResults[data.flag_num] = data;
    window.dispatchEvent(new CustomEvent('payrollAnalysisDone_' + data.flag_num));
    renderPayrollFlagItemsList();
    if (currentPayrollFlag === data.flag_num && !isShowingPayrollDashboard) {
        renderPayrollFlagPanel(data);
    }
}

function onPayrollAnalysisError(data) {
    if (data && data.flag_num) {
        window.dispatchEvent(new CustomEvent('payrollAnalysisDone_' + data.flag_num));
    }
    var checkPrefix = (data && data.flag_num && payrollFlagDefinitions[data.flag_num])
        ? (payrollFlagDefinitions[data.flag_num].uc + ': ')
        : '';
    showToast('Analysis failed (' + checkPrefix + (data.message || 'Unknown error') + ')', 'error');
}

var isRunningAllPayrollChecks = false;

async function runAllPayrollChecks() {
    if (isRunningAllPayrollChecks) {
        showToast('Batch analysis already in progress...', 'warning');
        return;
    }

    var checksToRun = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102];
    var total = checksToRun.length;
    isRunningAllPayrollChecks = true;

    var progressWrap = document.getElementById('payroll-run-all-progress-wrap');
    var progressBar  = document.getElementById('payroll-run-all-progress-bar');
    var statusText   = document.getElementById('payroll-run-all-status');
    var countText    = document.getElementById('payroll-run-all-count');
    var btn          = document.getElementById('payroll-run-all-btn');
    var icon         = document.getElementById('payroll-run-all-icon');
    var label        = document.getElementById('payroll-run-all-text');

    if (progressWrap) progressWrap.style.display = 'flex';
    if (btn) btn.disabled = true;
    if (icon) icon.textContent = '⏳';
    if (label) label.textContent = 'Running All...';

    var completedCount = 0;

    for (var i = 0; i < total; i++) {
        var fNum = checksToRun[i];
        var def = payrollFlagDefinitions[fNum] || { title: "Check " + fNum };
        if (statusText) statusText.textContent = def.title;
        if (countText) countText.textContent = (i + 1) + '/' + total;
        if (progressBar) progressBar.style.width = Math.round((i / total) * 100) + '%';

        try {
            await new Promise(function(resolve) {
                var timeout = setTimeout(function() { resolve(); }, 60000);
                var cleanup = function() {
                    clearTimeout(timeout);
                    window.removeEventListener('payrollAnalysisDone_' + fNum, onDone);
                };
                var onDone = function() {
                    cleanup();
                    resolve();
                };
                window.addEventListener('payrollAnalysisDone_' + fNum, onDone, { once: true });

                if (window.pywebview && pywebview.api && pywebview.api.run_payroll_flag_analysis) {
                    pywebview.api.run_payroll_flag_analysis(fNum).catch(function(err) {
                        console.error("Error launching payroll check " + fNum, err);
                        cleanup();
                        resolve();
                    });
                } else {
                    cleanup();
                    resolve();
                }
            });
        } catch(e) {
            console.error("Error running payroll check " + fNum, e);
        }

        completedCount++;
        if (progressBar) progressBar.style.width = Math.round((completedCount / total) * 100) + '%';
        renderPayrollFlagItemsList();
    }

    isRunningAllPayrollChecks = false;
    if (btn) btn.disabled = false;
    if (icon) icon.textContent = '▶';
    if (label) label.textContent = 'Run All Checks';
    if (statusText) statusText.textContent = 'Completed!';
    showToast('All ' + total + ' checks completed successfully!', 'success');
    renderPayrollFlagItemsList();
    if (isShowingPayrollDashboard) {
        renderPayrollDashboard();
    } else if (currentPayrollFlag && payrollAnalysisResults[currentPayrollFlag]) {
        renderPayrollFlagPanel(payrollAnalysisResults[currentPayrollFlag]);
    }
}

// ══════════════════════════════════════════════════════════════
// Flag Panel Rendering (Summary & Detail Views)
// ══════════════════════════════════════════════════════════════
function renderPayrollFlagPanel(data) {
    var content = document.getElementById('payroll-flag-content');
    if (!content) return;

    if (data.error) {
        content.innerHTML = '<div class="status-bar text-danger">❌ ' + _escHtml(data.error) + '</div>';
        return;
    }

    var def = payrollFlagDefinitions[data.flag_num] || { uc: "FLAG-" + data.flag_num, title: data.title || "", risk: "REVIEW", auditNote: "" };
    var stats = data.stats || {};
    var rowsToRender = (currentPayrollView === 'detail' && data.has_detail) ? (data.detail || []) : (data.flagged || []);

    // Risk Pill Color
    var riskColor = "#3b82f6";
    if (def.risk.includes("HIGH")) riskColor = "#ef4444";
    else if (def.risk.includes("MEDIUM")) riskColor = "#f59e0b";

    // KPI Summary Banner
    var statsHtml = '';
    if (rowsToRender.length > 0 || (data.flagged && data.flagged.length > 0)) {
        statsHtml = 
            '<div style="display:flex; flex-wrap:wrap; gap:16px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px 18px; margin-bottom:8px; align-items:center;">' +
                '<div>📁 Total Cases: <strong style="color:var(--accent); font-size:1.05rem;">' + (stats.total_cases || 0).toLocaleString() + '</strong></div>' +
                '<div>👤 Flagged Employees: <strong style="color:var(--accent); font-size:1.05rem;">' + (stats.unique_codes || 0).toLocaleString() + '</strong></div>' +
                (stats.total_excess_amount ? '<div>💰 Total Excess: <strong style="color:#ef4444; font-size:1.05rem;">₹' + stats.total_excess_amount.toLocaleString() + '</strong></div>' : '') +
                '<div style="margin-left:auto; display:flex; align-items:center; gap:8px;">' +
                    '<span style="font-size:0.75rem; font-weight:700; padding:3px 10px; border-radius:12px; background:' + riskColor + '20; color:' + riskColor + '; border:1px solid ' + riskColor + '40;">' + _escHtml(def.risk) + '</span>' +
                '</div>' +
            '</div>';
    }

    // Domain Audit Sheet Note
    var auditNoteHtml = '';
    if (def.auditNote) {
        auditNoteHtml = 
            '<div style="background:rgba(37,99,235,0.06); border:1px solid rgba(37,99,235,0.2); border-radius:6px; padding:8px 14px; margin-bottom:8px; display:flex; align-items:center; gap:10px; font-size:0.8rem; color:var(--text-secondary);">' +
                '<span style="font-size:1.1rem;">💡</span>' +
                '<div style="flex:1;"><strong style="color:#60a5fa;">Establishment Field Audit Standard (SDMH 12 DDOs):</strong> ' + _escHtml(def.auditNote) + '</div>' +
            '</div>';
    }

    // Toolbar
    var viewToggleBtn = '';
    if (data.has_detail) {
        viewToggleBtn = 
            '<button class="btn btn-secondary btn-sm" onclick="togglePayrollView()" style="font-weight:600;">' +
                (currentPayrollView === 'summary' ? '🔍 Switch to Detail View' : '📋 Switch to Summary View') +
            '</button>';
    }

    // Record count badge & Load More / Load All controls
    var totalRecordsCount = (currentPayrollView === 'detail') ? (data.detail_count || (stats.total_cases || 0)) : (data.flagged_count || (stats.total_cases || rowsToRender.length));
    var showLoadControls = totalRecordsCount > rowsToRender.length;
    var loadControlsHtml = 
        '<div id="payroll-load-controls" style="display:' + (showLoadControls ? 'inline-flex' : 'none') + '; gap:6px; align-items:center;">' +
            '<button class="btn btn-secondary btn-sm" id="payroll-load-more-btn" onclick="loadMorePayrollRows(5000)" title="Load next 5,000 records into table" style="padding:2px 8px; font-size:0.78rem; font-weight:600;">⏬ +5,000</button>' +
            '<button class="btn btn-secondary btn-sm" id="payroll-load-all-btn" onclick="loadAllPayrollRows()" title="Stream all records into table" style="padding:2px 8px; font-size:0.78rem; font-weight:600; color:#60a5fa; border-color:rgba(96,165,250,0.4);">⚡ Load All</button>' +
        '</div>';

    var recordBadgeHtml = 
        '<div id="payroll-record-badge" class="record-count-badge" style="font-size:0.8rem; color:var(--text-secondary); background:var(--bg-elevated); padding:3px 8px; border-radius:4px; border:1px solid var(--border-color);">' +
            (totalRecordsCount > rowsToRender.length ? ('Showing: <b>' + rowsToRender.length.toLocaleString() + '</b> of <b>' + totalRecordsCount.toLocaleString() + '</b> records') : ('Records: <b>' + totalRecordsCount.toLocaleString() + '</b>')) +
        '</div>';

    content.innerHTML =
        '<div class="toolbar" style="margin-bottom:8px; display:flex; align-items:center; gap:8px;">' +
            '<div style="font-weight:700; font-size:1rem; color:var(--text-primary); margin-right:4px;">' + _escHtml(def.fullTitle || def.title) + '</div>' +
            recordBadgeHtml +
            loadControlsHtml +
            viewToggleBtn +
            '<div class="toolbar-spacer"></div>' +
            '<button class="btn btn-secondary btn-sm export-btn payroll-export-btn" style="background:#16a34a; color:#fff; font-weight:600; border:none;" onclick="togglePayrollCheckExportMenu(event)">📊 Export ▾</button>' +
            '<button class="btn btn-secondary btn-sm" onclick="rerunPayrollFlag(' + data.flag_num + ')">⟳ Re-run</button>' +
            '<button class="btn btn-secondary btn-sm" onclick="openPayrollFlagSettings(' + data.flag_num + ')">⚙ Settings</button>' +
        '</div>' +
        auditNoteHtml +
        statsHtml +
        '<div id="payroll-flag-table-container" class="data-table-container" style="flex:1; margin-top:4px; display:flex; flex-direction:column; min-height:0;"></div>';

    if (rowsToRender.length > 0) {
        var rawCols = (currentPayrollView === 'detail') ? data.detail_columns : data.flagged_columns;
        var columns = rawCols || Object.keys(rowsToRender[0]).filter(function(c) { return c.charAt(0) !== '_'; });

        // Strip unwanted metadata clutter (auditor status, remarks, case id, uc code)
        var excludedCols = ['id', 'Auditor_Status_Label', 'Case_ID', 'CASE_ID', 'case_id', 'Auditor_Status', 'Auditor_Remark', 'Reviewed_By', 'UC_Code', 'uc_code', 'Audit_Status'];
        var cleanCols = columns.filter(function(c) {
            return c.charAt(0) !== '_' && excludedCols.indexOf(c) === -1;
        });

        // Ensure Source_File / Raw File is ALWAYS the very last column of every row
        var srcIdx = cleanCols.findIndex(function(c) {
            var cl = c.toLowerCase();
            return cl === 'source_file' || cl === 'raw_file' || cl === 'source file' || cl === 'raw file' || cl === 'raw paybill file';
        });
        if (srcIdx !== -1) {
            var srcCol = cleanCols.splice(srcIdx, 1)[0];
            cleanCols.push(srcCol);
        }

        renderDataTable('payroll-flag-table-container', cleanCols, rowsToRender, {
            checkboxes: false,
            groupByCol: null,
            onReachEnd: function() { loadMorePayrollRows(5000); },
            onRowClick: function(row) {
                handlePayrollRowClick(data.flag_num, row);
            }
        });
    } else {
        document.getElementById('payroll-flag-table-container').innerHTML = 
            '<div style="flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.95rem; padding:40px; background:var(--bg-card); border:1px dashed var(--border-color); border-radius:6px;">' +
                '<span style="font-size:2.2rem; margin-bottom:8px; color:#22c55e;">✔</span>' +
                '<span style="font-weight:600; color:var(--text-primary);">No anomalies detected for this check.</span>' +
                '<span style="font-size:0.82rem; margin-top:4px; color:var(--text-muted);">All employee records comply with configured rules.</span>' +
            '</div>';
    }
}

var _isPayrollLoadingMore = false;

function _updatePayrollRecordBadge() {
    var data = payrollAnalysisResults[currentPayrollFlag];
    if (!data) return;
    var view = currentPayrollView;
    var rowsNow = (view === 'detail') ? (data.detail || []) : (data.flagged || []);
    var total = (view === 'detail') ? (data.detail_count || (data.stats && data.stats.total_cases) || rowsNow.length) : (data.flagged_count || (data.stats && data.stats.total_cases) || rowsNow.length);
    var badge = document.getElementById('payroll-record-badge');
    if (badge) {
        badge.innerHTML = (total > rowsNow.length) ? ('Showing: <b>' + rowsNow.length.toLocaleString() + '</b> of <b>' + total.toLocaleString() + '</b> records') : ('Records: <b>' + total.toLocaleString() + '</b>');
    }
    var loadControls = document.getElementById('payroll-load-controls');
    if (loadControls) {
        loadControls.style.display = (total > rowsNow.length) ? 'inline-flex' : 'none';
    }
}

async function loadMorePayrollRows(chunkSize) {
    if (_isPayrollLoadingMore) return;
    chunkSize = chunkSize || 5000;
    var data = payrollAnalysisResults[currentPayrollFlag];
    if (!data) return;

    var view = (currentPayrollView === 'detail' && data.has_detail) ? 'detail' : 'flagged';
    var currentRows = (view === 'detail') ? (data.detail || []) : (data.flagged || []);
    var total = (view === 'detail') ? (data.detail_count || (data.stats && data.stats.total_cases) || 0) : (data.flagged_count || (data.stats && data.stats.total_cases) || 0);

    var offset = currentRows.length;
    if (offset >= total) {
        return;
    }

    _isPayrollLoadingMore = true;
    if (typeof setDataTableLoadingMore === 'function') {
        setDataTableLoadingMore('payroll-flag-table-container', true);
    }
    var loadMoreBtn = document.getElementById('payroll-load-more-btn');
    if (loadMoreBtn) {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = '⏳ Loading...';
    }

    try {
        var res = await pywebview.api.get_payroll_flag_more_rows(data.flag_num, view, offset, chunkSize);
        if (res && res.rows && res.rows.length > 0) {
            if (view === 'detail') {
                data.detail = (data.detail || []).concat(res.rows);
                if (res.total_rows) data.detail_count = res.total_rows;
            } else {
                data.flagged = (data.flagged || []).concat(res.rows);
                if (res.total_rows) data.flagged_count = res.total_rows;
            }
            if (typeof appendDataTableRows === 'function') {
                appendDataTableRows('payroll-flag-table-container', res.rows, res.total_rows || total);
            }
            _updatePayrollRecordBadge();
            renderPayrollFlagItemsList();
        }
    } catch(err) {
        console.error("Error loading more payroll rows:", err);
    } finally {
        _isPayrollLoadingMore = false;
        if (typeof setDataTableLoadingMore === 'function') {
            setDataTableLoadingMore('payroll-flag-table-container', false);
        }
        if (loadMoreBtn) {
            loadMoreBtn.disabled = false;
            loadMoreBtn.textContent = '⏬ +5,000';
        }
    }
}

async function loadAllPayrollRows() {
    var data = payrollAnalysisResults[currentPayrollFlag];
    if (!data || _isPayrollLoadingMore) return;

    var view = (currentPayrollView === 'detail' && data.has_detail) ? 'detail' : 'flagged';
    var currentRows = (view === 'detail') ? (data.detail || []) : (data.flagged || []);
    var total = (view === 'detail') ? (data.detail_count || (data.stats && data.stats.total_cases) || 0) : (data.flagged_count || (data.stats && data.stats.total_cases) || 0);

    if (currentRows.length >= total) {
        showToast('All records are already loaded', 'info');
        return;
    }

    var loadAllBtn = document.getElementById('payroll-load-all-btn');
    if (loadAllBtn) {
        loadAllBtn.disabled = true;
        loadAllBtn.textContent = '⏳ Streaming...';
    }

    if (typeof showTaskDock === 'function') {
        showTaskDock('Streaming records: ' + currentRows.length.toLocaleString() + ' of ' + total.toLocaleString(), Math.round((currentRows.length / total) * 100));
    }

    try {
        while (true) {
            var rowsNow = (view === 'detail') ? (data.detail || []) : (data.flagged || []);
            var offset = rowsNow.length;
            if (offset >= total) break;

            var chunkSize = 10000;
            var res = await pywebview.api.get_payroll_flag_more_rows(data.flag_num, view, offset, chunkSize);
            if (!res || !res.rows || res.rows.length === 0) break;

            if (view === 'detail') {
                data.detail = (data.detail || []).concat(res.rows);
                if (res.total_rows) data.detail_count = res.total_rows;
            } else {
                data.flagged = (data.flagged || []).concat(res.rows);
                if (res.total_rows) data.flagged_count = res.total_rows;
            }

            if (typeof appendDataTableRows === 'function') {
                appendDataTableRows('payroll-flag-table-container', res.rows, res.total_rows || total);
            }

            var pct = Math.min(99, Math.round(((offset + res.rows.length) / total) * 100));
            if (typeof updateTaskDock === 'function') {
                updateTaskDock(pct, 'Streaming records: ' + (offset + res.rows.length).toLocaleString() + ' of ' + total.toLocaleString());
            }
            _updatePayrollRecordBadge();
        }
        if (typeof hideTaskDock === 'function') hideTaskDock();
        showToast('Successfully loaded all ' + total.toLocaleString() + ' records!', 'success');
        _updatePayrollRecordBadge();
        renderPayrollFlagItemsList();
    } catch(err) {
        if (typeof hideTaskDock === 'function') hideTaskDock();
        console.error("Error streaming all payroll rows:", err);
        showToast('Streaming stopped: ' + err, 'error');
    } finally {
        if (loadAllBtn) {
            loadAllBtn.disabled = false;
            loadAllBtn.textContent = '⚡ Load All';
        }
    }
}

function togglePayrollView() {
    currentPayrollView = (currentPayrollView === 'summary') ? 'detail' : 'summary';
    if (payrollAnalysisResults[currentPayrollFlag]) {
        renderPayrollFlagPanel(payrollAnalysisResults[currentPayrollFlag]);
    }
}

function rerunPayrollFlag(flagNum) {
    delete payrollAnalysisResults[flagNum];
    loadPayrollFlag(flagNum);
}

// ══════════════════════════════════════════════════════════════
// Employee Payroll Inspector Modal
// ══════════════════════════════════════════════════════════════
// ══════════════════════════════════════════════════════════════
// Row Click Dispatcher & Drill-down Handlers
// ══════════════════════════════════════════════════════════════
function handlePayrollRowClick(flagNum, row) {
    if (!row) return;
    if (flagNum === 7 && currentPayrollView === 'summary') {
        openSharedBankAccountModal(row);
    } else if (flagNum === 11 && currentPayrollView === 'summary') {
        openManpowerDesignationModal(row);
    } else if (row.Employee_Code || row.employee_code) {
        openPayrollInspector(row);
    } else if (row.Bank_Account_Masked || row.Bank_Account_Full || row.Bank_A_c_No) {
        openSharedBankAccountModal(row);
    } else if (row.Designation) {
        openManpowerDesignationModal(row);
    } else {
        openPayrollInspector(row);
    }
}

// ══════════════════════════════════════════════════════════════
// Employee Payroll Inspector Modal
// ══════════════════════════════════════════════════════════════
var currentInspectorRow = null;

async function openPayrollInspector(row) {
    if (!row) return;
    currentInspectorRow = row;

    var empCode = row.Employee_Code || row.employee_code || "";
    var empName = row.Employee_Name || row.employee_name || "Employee";
    var desg = row.Designation || row.designation || "N/A";
    var ddo = row.DDO || row.ddo || row.ddo_name || "N/A";

    var nameEl = document.getElementById('p-insp-name');
    var metaEl = document.getElementById('p-insp-meta');
    var statEl = document.getElementById('p-insp-save-status');

    if (nameEl) nameEl.textContent = empName;
    if (metaEl) metaEl.textContent = 'EMP Code: ' + empCode + ' · Designation: ' + desg + ' · DDO: ' + ddo;
    if (statEl) statEl.textContent = '';

    var body = document.getElementById('payroll-inspector-body');
    body.innerHTML = '<div style="padding:30px; text-align:center; color:var(--text-muted);">⏳ Loading complete payroll history for ' + _escHtml(empName) + '...</div>';
    document.getElementById('payroll-inspector-modal').style.display = 'flex';

    try {
        var res = await pywebview.api.get_employee_payroll_timeline(empCode);
        if (res.error) {
            body.innerHTML = '<div class="status-bar text-danger">Error: ' + _escHtml(res.error) + '</div>';
            return;
        }

        var emp = res.employee || {};
        var timeline = res.timeline || [];
        var flags = res.flags || [];

        // Build HTML
        var html = '';

        // 1. Red Flag Audit Diagnosis
        var whyFlagged = row.Why_Flagged || (flags.length > 0 ? flags[0].why_flagged : "Flagged by check rule.");
        var possibleExpl = row.Possible_Explanation || (flags.length > 0 ? flags[0].possible_explanation : "Review with service book.");

        html += 
            '<div style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:16px 20px; display:flex; flex-direction:column; gap:12px;">' +
                '<div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border-color); padding-bottom:10px;">' +
                    '<div style="display:flex; align-items:center; gap:10px;">' +
                        '<span style="font-size:1.1rem; color:#ef4444;">🚨</span>' +
                        '<span style="font-weight:700; font-size:0.95rem;">Check Observation &amp; Diagnosis</span>' +
                    '</div>' +
                '</div>' +
                '<div>' +
                    '<div style="font-size:0.78rem; font-weight:700; color:var(--text-muted); text-transform:uppercase;">Reason Why Flagged</div>' +
                    '<div style="font-size:0.88rem; color:var(--text-primary); margin-top:2px;">' + _escHtml(whyFlagged) + '</div>' +
                '</div>' +
                '<div style="background:rgba(37,99,235,0.06); border:1px solid rgba(37,99,235,0.2); border-radius:6px; padding:10px 14px;">' +
                    '<div style="font-size:0.75rem; font-weight:700; color:#60a5fa; text-transform:uppercase;">💡 Field Audit Observations (SDMH Standards)</div>' +
                    '<div style="font-size:0.85rem; color:var(--text-secondary); margin-top:2px;">' + _escHtml(possibleExpl) + '</div>' +
                '</div>' +
            '</div>';

        // 2. Month-by-Month Salary History Table
        html += 
            '<div style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:16px 20px;">' +
                '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">' +
                    '<h4 style="margin:0; font-size:0.95rem; font-weight:700;">📅 Month-by-Month Payment History (' + timeline.length + ' Periods)</h4>' +
                    '<div style="font-size:0.78rem; color:var(--text-muted);">Bank: ' + _escHtml(emp.bank_account_masked || "N/A") + ' · GPF: ' + _escHtml(emp.gpf_no || "N/A") + ' · Scale: ' + _escHtml(emp.pay_scale || "N/A") + '</div>' +
                '</div>' +
                '<div style="max-height:280px; overflow-y:auto; border:1px solid var(--border-color); border-radius:6px;">' +
                    '<table class="payroll-timeline-table">' +
                        '<thead>' +
                            '<tr>' +
                                '<th>Period</th>' +
                                '<th>Bill Type</th>' +
                                '<th>Basic Pay</th>' +
                                '<th>DA</th>' +
                                '<th>HRA</th>' +
                                '<th>Gross Pay</th>' +
                                '<th>Deductions</th>' +
                                '<th>Net Salary</th>' +
                                '<th style="text-align:center;">Raw File</th>' +
                            '</tr>' +
                        '</thead>' +
                        '<tbody>';

        timeline.forEach(function(t) {
            var fileBtn = '<span class="text-muted">—</span>';
            if (t.source_file && t.source_file !== 'N/A' && t.source_file !== 'None' && t.source_file !== '') {
                var fname = t.source_file_name || t.source_file.split('\\').pop().split('/').pop();
                var ctxJson = JSON.stringify({period: t.period || '', bill_type: t.bill_type || ''}).replace(/"/g, '&quot;');
                fileBtn = '<button class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; white-space:nowrap; display:inline-flex; align-items:center; gap:4px; border-color:rgba(59,130,246,0.35); color:#60a5fa; cursor:pointer;" onclick="event.stopPropagation(); window.openPayrollSourceFile(\'' + escPath + '\', ' + ctxJson + ')" title="' + _escHtml(t.source_file) + '"><span>📄</span> <span style="max-width:110px; overflow:hidden; text-overflow:ellipsis; display:inline-block; vertical-align:bottom;">' + _escHtml(fname) + '</span></button>';
            }

            var btBadge = (typeof getBillTypeBadge === 'function') ? getBillTypeBadge(t.bill_type) : _escHtml(t.bill_type);

            html += 
                '<tr>' +
                    '<td style="font-weight:600;">' + _escHtml(t.period) + '</td>' +
                    '<td>' + btBadge + '</td>' +
                    '<td style="font-weight:600; color:var(--accent);">₹' + t.basic_pay.toLocaleString() + '</td>' +
                    '<td>₹' + t.da.toLocaleString() + '</td>' +
                    '<td>₹' + t.hra.toLocaleString() + '</td>' +
                    '<td style="font-weight:600;">₹' + t.gross_salary.toLocaleString() + '</td>' +
                    '<td style="color:#ef4444;">₹' + t.total_deductions.toLocaleString() + '</td>' +
                    '<td style="font-weight:700; color:#10b981;">₹' + t.net_salary.toLocaleString() + '</td>' +
                    '<td style="text-align:center;">' + fileBtn + '</td>' +
                '</tr>';
        });

        html += '</tbody></table></div></div>';

        body.innerHTML = html;

    } catch(e) {
        body.innerHTML = '<div class="status-bar text-danger">Error loading details: ' + _escHtml(String(e)) + '</div>';
    }
}

function closePayrollInspector() {
    document.getElementById('payroll-inspector-modal').style.display = 'none';
    currentInspectorRow = null;
}

// ══════════════════════════════════════════════════════════════
// Shared Bank Account Detailed Transactions Modal (Check 7)
// ══════════════════════════════════════════════════════════════
var currentSharedAccountData = null;

async function openSharedBankAccountModal(row) {
    if (!row) return;
    var rawAcc = row.Bank_Account_Full || row.Bank_Account_Masked || row.Bank_A_c_No || row.Bank_Account || "";
    var maskedAcc = row.Bank_Account_Masked || rawAcc;
    var risk = row.Risk_Level || "HIGH / REVIEW";
    var classif = row.Classification || "Shared Bank Account";

    var modal = document.getElementById('payroll-shared-account-modal');
    if (!modal) return;

    var titleEl = document.getElementById('p-acc-title');
    var badgeEl = document.getElementById('p-acc-risk-badge');
    var metaEl = document.getElementById('p-acc-meta');
    var body = document.getElementById('payroll-shared-account-body');

    if (titleEl) titleEl.textContent = 'Shared Account: ' + maskedAcc;
    if (badgeEl) {
        badgeEl.textContent = risk;
        badgeEl.className = 'badge ' + (risk.includes('HIGH') ? 'badge-high-risk' : 'badge-warning');
    }
    if (metaEl) metaEl.textContent = 'Classification: ' + classif + (row.Employee_Names ? (' · Involved: ' + row.Employee_Names) : '');
    if (body) body.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-muted);">⏳ Loading all salary credits for this bank account...</div>';

    modal.style.display = 'flex';

    try {
        var res = await pywebview.api.get_bank_account_payroll_timeline(rawAcc);
        if (res.error) {
            body.innerHTML = '<div class="status-bar text-danger">Error: ' + _escHtml(res.error) + '</div>';
            return;
        }

        currentSharedAccountData = res;
        var txs = res.transactions || [];

        var summaryHtml = 
            '<div style="display:flex; flex-wrap:wrap; gap:16px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px 18px; align-items:center;">' +
                '<div>🏦 Account: <strong style="font-family:monospace; color:var(--accent); font-size:1rem;">' + _escHtml(res.bank_account_clean) + '</strong></div>' +
                '<div>👥 Distinct Employees: <strong style="color:var(--text-primary);">' + res.unique_employees_count + '</strong> (' + _escHtml((res.employee_names || []).join(', ')) + ')</div>' +
                '<div>📑 Total Credits: <strong style="color:var(--text-primary);">' + res.total_transactions + '</strong></div>' +
                '<div>💰 Total Net Disbursed: <strong style="color:#10b981; font-size:1.05rem;">₹' + Number(res.total_net_amount || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + '</strong></div>' +
            '</div>';

        var auditExplanation = 
            '<div style="background:rgba(37,99,235,0.06); border:1px solid rgba(37,99,235,0.2); border-radius:6px; padding:10px 14px; font-size:0.83rem; color:var(--text-secondary);">' +
                '<strong style="color:#60a5fa;">Audit Observation:</strong> ' + _escHtml(row.Why_Flagged || "Bank account receives multiple salary credits across distinct employee codes.") +
                (row.Possible_Explanation ? ('<div style="margin-top:4px;"><strong style="color:#94a3b8;">Field Audit Observation:</strong> ' + _escHtml(row.Possible_Explanation) + '</div>') : '') +
            '</div>';

        var tableHtml = 
            '<div style="flex:1; display:flex; flex-direction:column; min-height:0; border:1px solid var(--border-color); border-radius:8px; overflow:hidden; background:var(--bg-card);">' +
                '<div style="padding:10px 16px; border-bottom:1px solid var(--border-color); background:var(--bg-secondary); font-weight:700; font-size:0.88rem; display:flex; justify-content:space-between; align-items:center;">' +
                    '<span>Individual Salary Credits (' + txs.length + ' Transactions)</span>' +
                    '<span style="font-size:0.75rem; color:var(--text-muted); font-weight:normal;">Click "📄 View File" on any row to open the raw paybill voucher</span>' +
                '</div>' +
                '<div style="max-height:420px; overflow-y:auto; overflow-x:auto;">' +
                    '<table class="payroll-timeline-table" style="width:100%; border-collapse:collapse; font-size:0.82rem;">' +
                        '<thead>' +
                            '<tr>' +
                                '<th style="width:40px; text-align:center;">#</th>' +
                                '<th>Period</th>' +
                                '<th>Employee Code</th>' +
                                '<th>Employee Name</th>' +
                                '<th>Designation</th>' +
                                '<th>DDO</th>' +
                                '<th style="text-align:right;">Net Salary</th>' +
                                '<th>Bill Type</th>' +
                                '<th style="text-align:center;">Raw Paybill File</th>' +
                            '</tr>' +
                        '</thead>' +
                        '<tbody>';

        txs.forEach(function(t, idx) {
            var fileBtn = '<span class="text-muted">—</span>';
            if (t.source_file && t.source_file !== 'N/A' && t.source_file !== 'None' && t.source_file !== '') {
                var fname = t.source_file_name || t.source_file.split('\\').pop().split('/').pop();
                var ctxJson = JSON.stringify({period: t.period || '', bill_type: t.bill_type || ''}).replace(/"/g, '&quot;');
                fileBtn = '<button class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; white-space:nowrap; display:inline-flex; align-items:center; gap:4px; border-color:rgba(59,130,246,0.35); color:#60a5fa; cursor:pointer;" onclick="event.stopPropagation(); window.openPayrollSourceFile(\'' + escPath + '\', ' + ctxJson + ')" title="' + _escHtml(t.source_file) + '"><span>📄</span> <span style="max-width:120px; overflow:hidden; text-overflow:ellipsis; display:inline-block; vertical-align:bottom;">' + _escHtml(fname) + '</span></button>';
            }

            var btBadge = (typeof getBillTypeBadge === 'function') ? getBillTypeBadge(t.bill_type) : _escHtml(t.bill_type);

            tableHtml += 
                '<tr>' +
                    '<td style="text-align:center; color:var(--text-muted);">' + (idx + 1) + '</td>' +
                    '<td style="font-weight:600; white-space:nowrap;">' + _escHtml(t.period) + '</td>' +
                    '<td style="font-family:monospace; color:var(--accent); font-weight:600;">' + _escHtml(t.employee_code) + '</td>' +
                    '<td style="font-weight:600;">' + _escHtml(t.employee_name) + '</td>' +
                    '<td>' + _escHtml(t.designation) + '</td>' +
                    '<td style="max-width:180px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="' + _escHtml(t.ddo) + '">' + _escHtml(t.ddo) + '</td>' +
                    '<td style="text-align:right; font-weight:700; color:#10b981;">₹' + Number(t.net_salary || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + '</td>' +
                    '<td>' + btBadge + '</td>' +
                    '<td style="text-align:center;">' + fileBtn + '</td>' +
                '</tr>';
        });

        tableHtml += '</tbody></table></div></div>';

        body.innerHTML = summaryHtml + auditExplanation + tableHtml;

    } catch(err) {
        body.innerHTML = '<div class="status-bar text-danger">Failed to load transactions: ' + _escHtml(String(err)) + '</div>';
    }
}

function closeSharedAccountModal() {
    var modal = document.getElementById('payroll-shared-account-modal');
    if (modal) modal.style.display = 'none';
    currentSharedAccountData = null;
}

function exportSharedAccountTransactions() {
    if (!currentSharedAccountData || !currentSharedAccountData.transactions) {
        showToast('No transaction data to export', 'error');
        return;
    }
    var rows = currentSharedAccountData.transactions;
    _downloadCsv(rows, 'Shared_Account_' + currentSharedAccountData.bank_account_clean + '_Transactions.xlsx');
}

// ══════════════════════════════════════════════════════════════
// Manpower Working vs Sanctioned Posts Drilldown (Check 11)
// ══════════════════════════════════════════════════════════════
var currentManpowerModalData = null;

async function openManpowerDesignationModal(row) {
    if (!row) return;
    var modal = document.getElementById('payroll-manpower-modal');
    if (!modal) return;

    var desg = row.Designation || row.designation || "";
    var fy = row.Financial_Year || row.financial_year || "";
    var ddo = row.DDO || row.ddo || "";
    var working = row.Working_Strength || row.working_strength || "0";
    var sanctioned = row.Sanctioned_Strength || row.sanctioned_strength || "Not Set";
    var excess = row.Excess_Staff || row.excess_staff || 0;

    var titleEl = document.getElementById('p-manpower-title');
    var badgeEl = document.getElementById('p-manpower-badge');
    var metaEl = document.getElementById('p-manpower-meta');
    var body = document.getElementById('payroll-manpower-body');

    if (titleEl) titleEl.textContent = 'Post Staff: ' + desg;
    if (badgeEl) {
        if (excess > 0) {
            badgeEl.textContent = '+' + excess + ' EXCESS CADRE';
            badgeEl.className = 'badge badge-high-risk';
        } else {
            badgeEl.textContent = 'CADRE REVIEW';
            badgeEl.className = 'badge badge-warning';
        }
    }
    if (metaEl) metaEl.textContent = 'Designation: ' + desg + ' · FY: ' + fy + (ddo ? (' · DDO: ' + ddo) : '');
    if (body) body.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-muted);">⏳ Loading working staff records for this post...</div>';

    modal.style.display = 'flex';

    try {
        var res = await pywebview.api.get_designation_manpower_timeline(desg, fy, ddo);
        if (res.error) {
            body.innerHTML = '<div class="status-bar text-danger">Error: ' + _escHtml(res.error) + '</div>';
            return;
        }

        currentManpowerModalData = res;
        var emps = res.employees || [];

        var summaryHtml = 
            '<div style="display:flex; flex-wrap:wrap; gap:16px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px 18px; align-items:center;">' +
                '<div>📋 Post: <strong style="color:var(--text-primary);">' + _escHtml(desg) + '</strong></div>' +
                '<div>📅 FY: <strong style="color:var(--text-primary);">' + _escHtml(fy) + '</strong></div>' +
                '<div>🎯 Sanctioned: <strong style="color:#60a5fa;">' + sanctioned + '</strong></div>' +
                '<div>👥 Working Staff: <strong style="color:var(--accent);">' + res.total_working_employees + '</strong></div>' +
                (excess > 0 ? ('<div>🚨 Excess Over Cadre: <strong style="color:#ef4444; font-size:1.05rem;">+' + excess + '</strong></div>') : '') +
            '</div>';

        var tableHtml = 
            '<div style="flex:1; display:flex; flex-direction:column; min-height:0; border:1px solid var(--border-color); border-radius:8px; overflow:hidden; background:var(--bg-card);">' +
                '<div style="padding:10px 16px; border-bottom:1px solid var(--border-color); background:var(--bg-secondary); font-weight:700; font-size:0.88rem; display:flex; justify-content:space-between; align-items:center;">' +
                    '<span>Working Staff Roster (' + emps.length + ' Monthly Records)</span>' +
                    '<span style="font-size:0.75rem; color:var(--text-muted); font-weight:normal;">Click "📄 View File" to open raw paybill voucher</span>' +
                '</div>' +
                '<div style="max-height:420px; overflow-y:auto; overflow-x:auto;">' +
                    '<table class="payroll-timeline-table" style="width:100%; border-collapse:collapse; font-size:0.82rem;">' +
                        '<thead>' +
                            '<tr>' +
                                '<th style="width:40px; text-align:center;">#</th>' +
                                '<th>Employee Code</th>' +
                                '<th>Employee Name</th>' +
                                '<th>Period</th>' +
                                '<th>DDO</th>' +
                                '<th style="text-align:right;">Basic Pay</th>' +
                                '<th style="text-align:right;">Gross Salary</th>' +
                                '<th>Bill Type</th>' +
                                '<th style="text-align:center;">Raw Paybill File</th>' +
                            '</tr>' +
                        '</thead>' +
                        '<tbody>';

        emps.forEach(function(e, idx) {
            var fileBtn = '<span class="text-muted">—</span>';
            if (e.source_file && e.source_file !== 'N/A' && e.source_file !== 'None' && e.source_file !== '') {
                var fname = e.source_file_name || e.source_file.split('\\').pop().split('/').pop();
                var ctxJson = JSON.stringify({period: e.period || '', bill_type: e.bill_type || ''}).replace(/"/g, '&quot;');
                fileBtn = '<button class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; white-space:nowrap; display:inline-flex; align-items:center; gap:4px; border-color:rgba(59,130,246,0.35); color:#60a5fa; cursor:pointer;" onclick="event.stopPropagation(); window.openPayrollSourceFile(\'' + escPath + '\', ' + ctxJson + ')" title="' + _escHtml(e.source_file) + '"><span>📄</span> <span style="max-width:120px; overflow:hidden; text-overflow:ellipsis; display:inline-block; vertical-align:bottom;">' + _escHtml(fname) + '</span></button>';
            }

            var btBadge = (typeof getBillTypeBadge === 'function') ? getBillTypeBadge(e.bill_type) : _escHtml(e.bill_type);

            tableHtml += 
                '<tr>' +
                    '<td style="text-align:center; color:var(--text-muted);">' + (idx + 1) + '</td>' +
                    '<td style="font-family:monospace; color:var(--accent); font-weight:600;">' + _escHtml(e.employee_code) + '</td>' +
                    '<td style="font-weight:600;">' + _escHtml(e.employee_name) + '</td>' +
                    '<td style="white-space:nowrap;">' + _escHtml(e.period) + '</td>' +
                    '<td style="max-width:180px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="' + _escHtml(e.ddo) + '">' + _escHtml(e.ddo) + '</td>' +
                    '<td style="text-align:right; font-weight:600;">₹' + Number(e.basic_pay || 0).toLocaleString('en-IN') + '</td>' +
                    '<td style="text-align:right; font-weight:700; color:var(--accent);">₹' + Number(e.gross_salary || 0).toLocaleString('en-IN') + '</td>' +
                    '<td>' + btBadge + '</td>' +
                    '<td style="text-align:center;">' + fileBtn + '</td>' +
                '</tr>';
        });

        tableHtml += '</tbody></table></div></div>';

        body.innerHTML = summaryHtml + tableHtml;

    } catch(err) {
        body.innerHTML = '<div class="status-bar text-danger">Failed to load manpower records: ' + _escHtml(String(err)) + '</div>';
    }
}

function closeManpowerModal() {
    var modal = document.getElementById('payroll-manpower-modal');
    if (modal) modal.style.display = 'none';
    currentManpowerModalData = null;
}

function exportManpowerEmployees() {
    if (!currentManpowerModalData || !currentManpowerModalData.employees) {
        showToast('No manpower data to export', 'error');
        return;
    }
    var rows = currentManpowerModalData.employees;
    _downloadCsv(rows, 'Manpower_' + (currentManpowerModalData.designation || 'Staff').replace(/[^a-zA-Z0-9]/g, '_') + '.xlsx');
}

// ══════════════════════════════════════════════════════════════
// Export Menu & Multi-Sheet Audit Report
// ══════════════════════════════════════════════════════════════
function togglePayrollCheckExportMenu(event) {
    if (event) event.stopPropagation();
    var menu = document.getElementById('payroll-check-export-menu');
    if (!menu) return;
    if (menu.style.display === 'none' || !menu.style.display) {
        var btn = (event && event.currentTarget) || (event && event.target ? event.target.closest('button') : null) || document.querySelector('.payroll-export-btn');
        if (btn) {
            var rect = btn.getBoundingClientRect();
            menu.style.top = (rect.bottom + 4) + 'px';
            menu.style.left = Math.max(10, (rect.right - 230)) + 'px';
        }
        menu.style.display = 'block';
    } else {
        menu.style.display = 'none';
    }
}
window.togglePayrollCheckExportMenu = togglePayrollCheckExportMenu;

async function exportPayrollCurrentTable(format) {
    var menu = document.getElementById('payroll-check-export-menu');
    if (menu) menu.style.display = 'none';

    var data = payrollAnalysisResults[currentPayrollFlag];
    var def = payrollFlagDefinitions[currentPayrollFlag] || { uc: "Check " + currentPayrollFlag };
    var view = currentPayrollView || 'summary';

    var spinnerMsg = "Exporting " + def.uc + " (" + (view === 'detail' ? 'Detail' : 'Summary') + ") to " + (format === 'csv' ? 'CSV' : 'Excel') + "...";
    if (typeof showProgress === 'function') showProgress(spinnerMsg);
    else if (typeof showExportSpinner === 'function') showExportSpinner(spinnerMsg);

    try {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_payroll_check_table(currentPayrollFlag, view, format, maskFlag);
        if (typeof hideProgress === 'function') hideProgress();
        else if (typeof hideExportSpinner === 'function') hideExportSpinner();

        if (res && res.cancelled) {
            return;
        }
        if (res && res.success) {
            showToast("Exported " + (res.total_rows || 0).toLocaleString() + " rows to " + res.filename, "success");
            if (typeof showExportDoneDialog === 'function' && res.filepath) {
                showExportDoneDialog(
                    res.filename || ('Payroll_Check_' + currentPayrollFlag + (format === 'csv' ? '.csv' : '.xlsx')),
                    res.filepath,
                    format === 'csv' ? 'CSV' : 'Excel'
                );
            } else if (window.pywebview && pywebview.api && pywebview.api.open_file && res.filepath) {
                pywebview.api.open_file(res.filepath);
            }
        } else {
            showToast("Export failed: " + (res ? res.error : "Unknown error"), "error");
        }
    } catch(e) {
        if (typeof hideProgress === 'function') hideProgress();
        else if (typeof hideExportSpinner === 'function') hideExportSpinner();
        showToast("Export error: " + e, "error");
    }
}
window.exportPayrollCurrentTable = exportPayrollCurrentTable;


function onPayrollExportProgress(data) {
    if (typeof updateProgress === 'function') {
        updateProgress(data && data.percent != null ? data.percent : null,
                       (data && data.message) || 'Exporting...');
    }
}

async function exportPayrollFullReport(unmask) {
    var menu = document.getElementById('payroll-check-export-menu');
    if (menu) menu.style.display = 'none';

    var spinnerMsg = "Generating comprehensive Multi-Sheet Payroll Audit Report...";
    if (typeof showProgress === 'function') showProgress(spinnerMsg);
    else if (typeof showExportSpinner === 'function') showExportSpinner(spinnerMsg);

    try {
        var maskFlag = (unmask === true) ? false : (typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false);
        var res = await pywebview.api.export_payroll_audit_report(unmask === true, maskFlag);
        if (typeof hideProgress === 'function') hideProgress();
        else if (typeof hideExportSpinner === 'function') hideExportSpinner();

        if (res && res.cancelled) {
            return;
        }
        if (res && res.success) {
            showToast("Report generated: " + res.filename, "success");
            if (typeof showExportDoneDialog === 'function' && res.filepath) {
                showExportDoneDialog(res.filename || 'Payroll_Full_Audit_Report.xlsx', res.filepath, 'Payroll Full Audit Report');
            } else if (window.pywebview && pywebview.api && pywebview.api.open_file && res.filepath) {
                pywebview.api.open_file(res.filepath);
            }
        } else {
            showToast("Export failed: " + (res ? res.error : "Unknown error"), "error");
        }
    } catch(e) {
        if (typeof hideProgress === 'function') hideProgress();
        else if (typeof hideExportSpinner === 'function') hideExportSpinner();
        showToast("Export error: " + e, "error");
    }
}
window.exportPayrollFullReport = exportPayrollFullReport;

// ── Batch Export All Payroll Checks (ZIP) ───────────────────────────
function exportAllPayrollReportsZip() {
    var menu = document.getElementById('payroll-check-export-menu');
    if (menu) menu.style.display = 'none';

    if (!window.pywebview || !pywebview.api || !pywebview.api.export_all_payroll_checks_zip) {
        if (typeof showToast === 'function') showToast('Batch export is only available in desktop application mode.', 'error');
        return;
    }
    showPayrollBatchExportOptionsModal();
}
window.exportAllPayrollReportsZip = exportAllPayrollReportsZip;

function showPayrollBatchExportOptionsModal() {
    var existing = document.getElementById('payroll-batch-export-modal');
    if (existing) existing.remove();

    var modal = document.createElement('div');
    modal.id = 'payroll-batch-export-modal';
    modal.className = 'custom-modal-overlay';
    modal.style.cssText = 'position:fixed !important; inset:0 !important; top:0 !important; left:0 !important; width:100vw !important; height:100vh !important; background:rgba(0,0,0,0.75) !important; z-index:999999 !important; display:flex !important; align-items:center !important; justify-content:center !important; backdrop-filter:blur(4px);';
    modal.innerHTML = `
        <div class="custom-modal large-export-modal-box" style="max-width: 620px;">
            <div class="large-export-header">
                <div class="large-export-icon-badge" style="background: rgba(34, 197, 94, 0.15); color: #22c55e;">📦</div>
                <div>
                    <h3 class="large-export-title">Batch Export All Payroll Checks (ZIP)</h3>
                    <div class="large-export-subtitle">Comprehensive Payroll Audit Dossier &bull; Multi-Sheet Master Report &bull; All Checks Archive</div>
                </div>
            </div>

            <div class="large-export-body">
                <p class="large-export-desc">
                    Compile all Payroll establishment audit findings, summary &amp; detail evidence, and master report into your chosen format. Select your preferred mode:
                </p>

                <div class="large-export-options">
                    <div class="large-export-card" id="payroll-batch-opt-excel">
                        <div class="large-export-card-icon">📊</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Formatted Excel Dossier Archive (.xlsx in ZIP)
                                <span class="large-export-badge-rec">Recommended &bull; Fast</span>
                            </div>
                            <div class="large-export-card-desc">
                                Individual styled Excel workbooks per check with <strong>Summary View</strong> + <strong>Detail Evidence</strong> + 00 Master Payroll Audit Report.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="payroll-batch-opt-csv">
                        <div class="large-export-card-icon">📄</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                High-Speed Raw CSV Archive (.csv in ZIP)
                                <span class="large-export-badge-db" style="background:#0284c7;color:#fff;">100% Records &bull; Ultra-Light</span>
                            </div>
                            <div class="large-export-card-desc">
                                Standalone CSV files (Summary + Detail) for each check with <strong>100% complete records</strong>. Zero RAM overhead and CPU friendly.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="payroll-batch-opt-master-excel">
                        <div class="large-export-card-icon">📑</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Master Multi-Sheet Audit Workbook (.xlsx)
                                <span class="large-export-badge-rec" style="background:rgba(59,130,246,0.15);color:#3b82f6;">Single File</span>
                            </div>
                            <div class="large-export-card-desc">
                                Comprehensive single Excel workbook containing Audit Summary, UC-1 to UC-13 sheets, Sustained Cases, and Auditor Remarks.
                            </div>
                        </div>
                    </div>
                </div>

                <div style="margin-top: 14px; padding: 10px 14px; background: rgba(255,255,255,0.03); border: 1px solid var(--border-color); border-radius: 6px; display: flex; align-items: center; gap: 10px;">
                    <input type="checkbox" id="payroll-batch-chk-only-flagged" checked style="cursor: pointer; width: 16px; height: 16px; accent-color: #22c55e;">
                    <label for="payroll-batch-chk-only-flagged" style="cursor: pointer; font-size: 0.83rem; color: var(--text-primary); margin: 0; user-select: none;">
                        <span>Only export checks with flagged findings</span>
                        <span style="display: block; font-size: 0.75rem; color: var(--text-muted);">(Uncheck to include all checks even with 0 findings)</span>
                    </label>
                </div>
                ${typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('modal') : ''}
            </div>

            <div class="large-export-footer">
                <button class="btn btn-secondary btn-sm" id="payroll-batch-export-cancel">Cancel</button>
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    document.getElementById('payroll-batch-export-cancel').onclick = function() {
        modal.remove();
    };

    modal.onclick = function(e) {
        if (e.target === modal) modal.remove();
    };

    document.getElementById('payroll-batch-opt-excel').onclick = function() {
        var onlyFlagged = document.getElementById('payroll-batch-chk-only-flagged').checked;
        modal.remove();
        executePayrollBatchZipExport('excel', onlyFlagged);
    };

    document.getElementById('payroll-batch-opt-csv').onclick = function() {
        var onlyFlagged = document.getElementById('payroll-batch-chk-only-flagged').checked;
        modal.remove();
        executePayrollBatchZipExport('csv', onlyFlagged);
    };

    document.getElementById('payroll-batch-opt-master-excel').onclick = function() {
        modal.remove();
        exportPayrollFullReport(false);
    };
}

async function executePayrollBatchZipExport(format, onlyFlagged) {
    var btn = document.getElementById('btn-payroll-export-all-zip');
    try {
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Preparing Export...';
        }
        var spinnerMsg = format === 'csv' ? 'Streaming High-Speed CSV Archive ZIP…' : 'Preparing Payroll Check Reports ZIP archive…';
        if (typeof showExportSpinner === 'function') {
            showExportSpinner(spinnerMsg);
        } else if (typeof showProgress === 'function') {
            showProgress(spinnerMsg);
        }

        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_all_payroll_checks_zip(null, onlyFlagged, format, maskFlag);
        if (res && res.cancelled) {
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
            else if (typeof hideProgress === 'function') hideProgress();
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '📦 Export All Checks (ZIP)';
            }
            return;
        }
        if (res && res.error) {
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
            else if (typeof hideProgress === 'function') hideProgress();
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '📦 Export All Checks (ZIP)';
            }
            showToast('Batch export error: ' + res.error, 'error');
        }
    } catch(e) {
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        else if (typeof hideProgress === 'function') hideProgress();
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '📦 Export All Checks (ZIP)';
        }
        showToast('Error starting batch export: ' + e, 'error');
    }
}

function onPayrollExportAllProgress(data) {
    var btn = document.getElementById('btn-payroll-export-all-zip');
    if (btn && data) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Exporting (' + (data.current || 1) + '/' + (data.total || 13) + ')...';
    }
    if (data) {
        var cur = data.current || 1;
        var tot = data.total || 13;
        var pct = data.percent !== undefined ? data.percent : Math.round((cur / tot) * 100);
        var flagLabel = data.flag ? (' — ' + data.flag) : '';
        var msg = 'Exporting Payroll ZIP (' + cur + '/' + tot + ' • ' + pct + '%)' + flagLabel + '...';
        if (typeof showExportSpinner === 'function') {
            showExportSpinner(msg);
        } else if (typeof showProgress === 'function') {
            showProgress(msg);
        }
    }
}

function onPayrollExportAllComplete(data) {
    if (typeof hideExportSpinner === 'function') hideExportSpinner();
    else if (typeof hideProgress === 'function') hideProgress();

    var btn = document.getElementById('btn-payroll-export-all-zip');
    if (btn) {
        btn.disabled = false;
        btn.innerHTML = '📦 Export All Checks (ZIP)';
    }

    var filepath = (data && data.path) ? data.path : '';
    var filename = filepath.split('\\').pop().split('/').pop() || 'Payroll_Audit_Checks_Export.zip';
    var count = (data && data.files_count !== undefined) ? data.files_count : 0;

    showToast('Batch export completed! ' + count + ' files saved to ' + filename, 'success');

    if (typeof showExportDoneDialog === 'function') {
        showExportDoneDialog(filename, filepath, 'Payroll Checks ZIP (' + count + ' files)');
    }
    if (filepath && typeof window.triggerBrowserDownload === 'function') {
        window.triggerBrowserDownload(filepath);
    } else if (filepath && window.pywebview && pywebview.api && pywebview.api.open_file) {
        pywebview.api.open_file(filepath);
    }
}

function onPayrollExportAllError(errMsg) {
    if (typeof hideExportSpinner === 'function') hideExportSpinner();
    else if (typeof hideProgress === 'function') hideProgress();

    var btn = document.getElementById('btn-payroll-export-all-zip');
    if (btn) {
        btn.disabled = false;
        btn.innerHTML = '📦 Export All Checks (ZIP)';
    }
    showToast('Payroll batch export error: ' + (errMsg && errMsg.error ? errMsg.error : errMsg), 'error');
}

window.onPayrollExportAllProgress = onPayrollExportAllProgress;
window.onPayrollExportAllComplete = onPayrollExportAllComplete;
window.onPayrollExportAllError = onPayrollExportAllError;

function _downloadCsv(rows, filename) {
    if (!rows || rows.length === 0) return;
    if (window.pywebview && pywebview.api && pywebview.api.export_custom_rows) {
        var cols = Object.keys(rows[0]).filter(function(c) { return c.charAt(0) !== '_'; });
        var baseName = String(filename || 'Payroll_Export').replace(/\.(csv|xlsx|xls)$/i, '');
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        if (typeof showExportSpinner === 'function') {
            showExportSpinner('Exporting ' + rows.length + ' records to Excel…');
        }
        pywebview.api.export_custom_rows(cols, rows, baseName, maskFlag).then(function(res) {
            if (!res || res.cancelled) {
                if (typeof hideExportSpinner === 'function') hideExportSpinner();
                return;
            }
            if (res.error) {
                if (typeof hideExportSpinner === 'function') hideExportSpinner();
                showToast('Export error: ' + res.error, 'error');
            }
        }).catch(function(err) {
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
            showToast('Export failed: ' + err, 'error');
        });
        return;
    }
    var cols = Object.keys(rows[0]).filter(function(c) { return c.charAt(0) !== '_'; });
    var csvLines = [];
    csvLines.push(cols.join(','));
    rows.forEach(function(r) {
        var line = cols.map(function(c) {
            var v = r[c] === undefined || r[c] === null ? '' : String(r[c]);
            if (v.includes(',') || v.includes('"') || v.includes('\n')) {
                v = '"' + v.replace(/"/g, '""') + '"';
            }
            return v;
        }).join(',');
        csvLines.push(line);
    });
    var blob = new Blob([csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    var link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    if (typeof showToast === 'function') showToast('Exported ' + rows.length + ' records', 'success');
}

// ══════════════════════════════════════════════════════════════
// Settings Dialog For PayRoll
// ══════════════════════════════════════════════════════════════
var currentPayrollSettingsFlag = null;
var currentPayrollSettingsFields = [];

async function openPayrollFlagSettings(flagNum) {
    currentPayrollSettingsFlag = flagNum;
    var def = payrollFlagDefinitions[flagNum] || { uc: "Flag " + flagNum, title: "Settings" };
    document.getElementById('payroll-flag-settings-title').textContent = def.uc + ' — Settings';

    try {
        var data = await pywebview.api.get_payroll_flag_settings(flagNum);
        currentPayrollSettingsFields = data.fields || [];

        var html = '';
        currentPayrollSettingsFields.forEach(function(field) {
            html += '<div class="form-group" style="margin-bottom:14px;">';

            switch (field.type) {
                case 'boolean':
                    html += '<label style="display:flex; align-items:center; gap:10px; cursor:pointer; font-size:0.88rem; font-weight:600; color:var(--text-primary); padding:6px 0;">' +
                        '<input type="checkbox" id="pfs-' + field.key + '"' + (field.value ? ' checked' : '') + ' style="width:18px; height:18px; cursor:pointer;" />' +
                        '<span>' + _escHtml(field.label) + '</span>' +
                    '</label>';
                    break;
                case 'slider':
                    html += '<label class="form-label" style="font-weight:600; font-size:0.85rem; margin-bottom:4px; display:block;">' + _escHtml(field.label) + '</label>';
                    html += '<div style="display:flex;align-items:center;gap:12px;">' +
                        '<input type="range" id="pfs-' + field.key + '" min="' + field.min + '" max="' + field.max + '" step="' + field.step + '" value="' + field.value + '" oninput="document.getElementById(\'pfs-' + field.key + '-val\').textContent=this.value" style="flex:1" />' +
                        '<span id="pfs-' + field.key + '-val" style="min-width:40px;text-align:right;font-weight:600;color:var(--accent);">' + field.value + '</span>' +
                    '</div>';
                    break;
                case 'number':
                    html += '<label class="form-label" style="font-weight:600; font-size:0.85rem; margin-bottom:4px; display:block;">' + _escHtml(field.label) + '</label>';
                    html += '<input type="number" id="pfs-' + field.key + '" value="' + field.value + '" min="' + (field.min || 0) + '" max="' + (field.max || 100000000) + '" step="' + (field.step || 0.5) + '" style="width:100%; padding:8px 12px; font-size:0.85rem; border-radius:6px; background:var(--bg-elevated); color:var(--text-primary); border:1px solid var(--border-color);" />';
                    break;
                case 'multiselect':
                    html += '<label class="form-label" style="font-weight:600; font-size:0.85rem; margin-bottom:4px; display:block;">' + _escHtml(field.label) + '</label>';
                    var selectedList = Array.isArray(field.value) ? field.value : (field.value ? String(field.value).split(',').map(function(s){return s.trim();}) : []);
                    html += '<div style="margin-bottom:6px; display:flex; flex-wrap:wrap; gap:8px;">' +
                        '<button type="button" class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem;" onclick="toggleAllPayrollBillTypes(true)">Select All</button>' +
                        '<button type="button" class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem;" onclick="toggleAllPayrollBillTypes(false)">Clear All</button>' +
                        '<button type="button" class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; color:#10b981; border-color:rgba(16,185,129,0.4);" onclick="selectOnlyRegularPayrollBillTypes()">🎯 Only Regular Paybills</button>' +
                        '<button type="button" class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; color:#ef4444; border-color:rgba(239,68,68,0.4);" onclick="deselectArrearPayrollBillTypes()">🚫 Uncheck All Arrear Bills</button>' +
                    '</div>';
                    html += '<div id="pfs-bill_types-box" style="max-height:160px; overflow-y:auto; border:1px solid var(--border-color); background:var(--bg-elevated); padding:8px 12px; border-radius:6px; display:flex; flex-direction:column; gap:6px;">';
                    (field.options || []).forEach(function(opt) {
                        var isChecked = opt.selected || selectedList.indexOf(opt.value) !== -1;
                        html += '<label style="display:flex; align-items:center; gap:8px; margin:0; cursor:pointer; font-size:0.85rem; color:var(--text);">' +
                            '<input type="checkbox" class="pfs-bill-type-cb" value="' + _escHtml(opt.value) + '"' + (isChecked ? ' checked' : '') + ' style="cursor:pointer;" />' +
                            '<span>' + _escHtml(opt.label) + '</span>' +
                        '</label>';
                    });
                    html += '</div>';
                    break;
                case 'textarea':
                    html += '<label class="form-label" style="font-weight:600; font-size:0.85rem; margin-bottom:4px; display:block;">' + _escHtml(field.label) + '</label>';
                    html += '<textarea id="pfs-' + field.key + '" rows="' + (field.rows || 6) + '" placeholder="' + _escHtml(field.placeholder || '') + '" style="width:100%; padding:8px 12px; font-size:0.85rem; font-family:Consolas, Monaco, monospace; border-radius:6px; background:var(--bg-elevated); color:var(--text-primary); border:1px solid var(--border-color); resize:vertical; line-height:1.4;">' + _escHtml(field.value || '') + '</textarea>';
                    html += '<div style="font-size:0.75rem; color:var(--text-muted); margin-top:3px;">Enter one post per line (e.g. <code>Driver = 5</code> or <code>Assistant Surgeon = 2</code>).</div>';
                    break;
                default:
                    html += '<label class="form-label" style="font-weight:600; font-size:0.85rem; margin-bottom:4px; display:block;">' + _escHtml(field.label) + '</label>';
                    html += '<input type="text" id="pfs-' + field.key + '" value="' + (field.value || '') + '" style="width:100%; padding:8px 12px; font-size:0.85rem; border-radius:6px; background:var(--bg-elevated); color:var(--text-primary); border:1px solid var(--border-color);" />';
            }
            html += '</div>';
        });

        if (currentPayrollSettingsFields.length === 0) {
            html = '<p class="text-muted">No configurable settings for this check.</p>';
        }

        document.getElementById('payroll-flag-settings-body').innerHTML = html;
        document.getElementById('payroll-flag-settings-modal').style.display = 'flex';
    } catch(e) {
        showToast('Failed to load settings: ' + e, 'error');
    }
}

function closePayrollFlagSettings() {
    var modal = document.getElementById('payroll-flag-settings-modal');
    if (modal) modal.style.display = 'none';
}

function toggleAllPayrollBillTypes(select) {
    document.querySelectorAll('.pfs-bill-type-cb').forEach(function(cb) {
        cb.checked = select;
    });
}

function selectOnlyRegularPayrollBillTypes() {
    var excludeKeywords = ["arrear", "supplementary", "withheld", "surrender", "stop salary", "subsistence", "leave salary", "grant", "bonus", "encashment"];
    document.querySelectorAll('.pfs-bill-type-cb').forEach(function(cb) {
        var val = (cb.value || '').toLowerCase().trim();
        var shouldExclude = excludeKeywords.some(function(k) { return val.includes(k); });
        if (shouldExclude) {
            cb.checked = false;
        } else {
            var isRegular = val.includes("paybill") || val.includes("pay bill") || ((val.includes("gpf") || val.includes("nps") || val.includes("dpf")) && val.includes("bill"));
            cb.checked = isRegular;
        }
    });
}

function deselectArrearPayrollBillTypes() {
    var arrearKeywords = ["arrear", "supplementary", "arrears", "suppl"];
    document.querySelectorAll('.pfs-bill-type-cb').forEach(function(cb) {
        var val = (cb.value || '').toLowerCase();
        var isArrear = arrearKeywords.some(function(k) { return val.includes(k); });
        if (isArrear) {
            cb.checked = false;
        }
    });
}

async function savePayrollFlagSettings() {
    var values = {};
    currentPayrollSettingsFields.forEach(function(field) {
        if (field.type === 'multiselect') {
            var checkedCbs = document.querySelectorAll('.pfs-bill-type-cb:checked');
            var selectedVals = [];
            checkedCbs.forEach(function(cb) {
                selectedVals.push(cb.value);
            });
            values[field.key] = selectedVals.join(', ');
        } else {
            var el = document.getElementById('pfs-' + field.key);
            if (el) {
                if (field.type === 'boolean') {
                    values[field.key] = el.checked;
                } else if (field.type === 'number' || field.type === 'slider') {
                    values[field.key] = parseFloat(el.value);
                } else {
                    values[field.key] = el.value;
                }
            }
        }
    });

    try {
        var res = await pywebview.api.save_payroll_flag_settings(currentPayrollSettingsFlag, values);
        if (res && res.error) {
            showToast('Failed to save settings: ' + res.error, 'error');
            return;
        }
        
        closePayrollFlagSettings();
        showToast('Settings saved! Re-running analysis...', 'success');
        
        delete payrollAnalysisResults[currentPayrollSettingsFlag];
        loadPayrollFlag(currentPayrollSettingsFlag);
    } catch(e) {
        showToast('Failed to save settings: ' + e, 'error');
    }
}

async function resetPayrollAnalyser() {
    if (!(await showConfirmDialog("Reset PayRoll Analyser", "Are you sure you want to reset PayRoll Analyser? This will clear all loaded files and database.", "Reset PayRoll", "#dc2626"))) {
        return;
    }
    showProgress("Resetting PayRoll Analyser...");
    pywebview.api.reset_payroll_analyser().then(function(res) {
        hideProgress();
        payrollAnalysisResults = {};
        selectedPayrollFiles = [];
        skippedPayrollFiles = [];
        payrollMergeResult = null;
        renderPayrollFileList();
        navigatePayroll('files');
        showToast("PayRoll Analyser reset successfully.", "success");
    }).catch(function(e) {
        hideProgress();
        showToast("Error resetting: " + e, "error");
    });
}

// ══════════════════════════════════════════════════════════════
// Session Save & Restore for PayRoll
// ══════════════════════════════════════════════════════════════
function openPayrollSaveSessionModal() {
    var modal = document.getElementById('payroll-save-session-modal');
    var input = document.getElementById('payroll-session-name-input');
    if (!modal) return;

    var defaultName = "Payroll_" + (window.currentTreasuryName || "Audit") + "_" + (new Date().toISOString().slice(0, 10).replace(/-/g, ''));
    if (input) input.value = defaultName;
    modal.style.display = 'flex';
    if (input) input.focus();
}

function closePayrollSaveSessionModal() {
    var modal = document.getElementById('payroll-save-session-modal');
    if (modal) modal.style.display = 'none';
}

async function confirmSavePayrollSession() {
    var input = document.getElementById('payroll-session-name-input');
    var sessName = input ? input.value.trim() : "";
    if (!sessName) {
        showToast("Please enter a session name", "warning");
        return;
    }

    showProgress("Saving payroll session: " + sessName + "...");
    try {
        var res = await pywebview.api.save_payroll_session(sessName, window.currentTreasuryName || "");
        hideProgress();
        if (res && res.status === "success") {
            closePayrollSaveSessionModal();
            showToast("Payroll session '" + sessName + "' saved successfully (" + (res.total_rows || 0).toLocaleString() + " rows)!", "success");
        } else {
            showToast("Failed to save session: " + (res ? res.error : "Unknown error"), "error");
        }
    } catch(e) {
        hideProgress();
        showToast("Error saving session: " + e, "error");
    }
}

async function openPayrollRestoreSessionModal() {
    var modal = document.getElementById('payroll-restore-session-modal');
    var listContainer = document.getElementById('payroll-restore-session-list');
    if (!modal) return;

    modal.style.display = 'flex';
    if (listContainer) listContainer.innerHTML = '<div style="padding:30px; text-align:center; color:var(--text-muted);">⏳ Loading saved sessions...</div>';

    try {
        var res = await pywebview.api.list_payroll_sessions();
        if (res && res.sessions && res.sessions.length > 0) {
            var html = '<div style="display:flex; flex-direction:column; gap:8px;">';
            res.sessions.forEach(function(s) {
                var sName = s.session_name || "Untitled Session";
                var tName = s.treasury_name || "Treasury N/A";
                var timeStr = s.timestamp || "Unknown Date";
                var rCount = (s.row_count || 0).toLocaleString();
                var cCount = s.cached_flags_count !== undefined ? s.cached_flags_count : "—";

                html += 
                    '<div style="display:flex; justify-content:space-between; align-items:center; padding:12px 16px; background:var(--bg-elevated); border:1px solid var(--border-color); border-radius:8px; transition:border-color 0.15s;">' +
                        '<div>' +
                            '<div style="font-weight:700; font-size:0.95rem; color:var(--text-primary);">' + _escHtml(sName) + '</div>' +
                            '<div style="font-size:0.78rem; color:var(--text-secondary); margin-top:3px;">' +
                                '🏛️ ' + _escHtml(tName) + ' · 📅 ' + _escHtml(timeStr) + ' · 📊 ' + rCount + ' rows' + (cCount !== "—" ? ' · 🚩 ' + cCount + ' checks cached' : '') +
                            '</div>' +
                        '</div>' +
                        '<button class="btn btn-primary btn-sm" style="background:#2563eb; padding:6px 16px; font-weight:600;" onclick="confirmRestorePayrollSession(\'' + _escHtml(sName).replace(/'/g, "\\'") + '\')">Restore ➔</button>' +
                    '</div>';
            });
            html += '</div>';
            listContainer.innerHTML = html;
        } else {
            listContainer.innerHTML = '<div style="padding:30px; text-align:center; color:var(--text-muted);">No saved payroll sessions found. Merge payroll files and click "Save Session" to create one.</div>';
        }
    } catch(e) {
        if (listContainer) listContainer.innerHTML = '<div class="status-bar text-danger">Failed to load sessions: ' + _escHtml(String(e)) + '</div>';
    }
}

function closePayrollRestoreSessionModal() {
    var modal = document.getElementById('payroll-restore-session-modal');
    if (modal) modal.style.display = 'none';
}

async function confirmRestorePayrollSession(sessionName) {
    closePayrollRestoreSessionModal();
    showProgress("Restoring session: " + sessionName + "...");
    try {
        var res = await pywebview.api.restore_payroll_session(sessionName);
        hideProgress();
        if (res && res.status === "success") {
            payrollAnalysisResults = res.results || {};
            payrollMergeResult = {
                total_rows: res.total_rows || 0,
                columns: res.columns || [],
                preview: res.preview || []
            };

            // Initialize Preview Table
            initPayrollPreview();
            initPayrollPreviewTable(payrollMergeResult);

            // Update sidebar badges
            renderPayrollFlagItemsList();

            // Navigate to Analysis panel
            navigatePayroll('analysis');
            if (Object.keys(payrollAnalysisResults).length > 0) {
                var firstFlag = parseInt(Object.keys(payrollAnalysisResults)[0]);
                loadPayrollFlag(firstFlag);
            } else {
                loadPayrollFlag(1);
            }

            showToast("Session '" + sessionName + "' restored successfully (" + (res.total_rows || 0).toLocaleString() + " rows)!", "success");
        } else {
            showToast("Failed to restore session: " + (res ? res.error : "Unknown error"), "error");
        }
    } catch(e) {
        hideProgress();
        showToast("Error restoring session: " + e, "error");
    }
}
