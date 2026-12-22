/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — POL Analyser (3 Screens)
   Screen 1: File selection | Screen 2: Preview | Screen 3: Flags
   ═══════════════════════════════════════════════════════════════ */

var selectedFiles = selectedFiles || [];
var selectedVlcFile = null;
var skippedFiles = [];
var cachedBillTypes = [];

async function preFetchBillTypes() {
    try {
        if (window.pywebview && pywebview.api) {
            var bts = await pywebview.api.get_available_bill_types();
            if (bts && !bts.error) {
                cachedBillTypes = bts;
            }
        }
    } catch (e) {
        console.error("Error prefetching bill types:", e);
    }
}

var FLAG_NAMES = {
    1:  'Single Acc, Multi Beneficiary',
    2:  'Single Acc, Multi Party Codes',
    3:  'Single Account-Multi Payments',
    4:  'Duplicate Amount Across Bills',
    5:  'Multiple Bills in Same Account',
    6:  'Splitting of Bills',
    7:  'Multiple DPF/GPF Bills',
    8:  'TA Bill Anomalies',
    9:  'Medical Bill Anomalies',
    10: 'Pay Bills (Diff. Name)',
    11: 'Pay Bills (Multiple Payments)',
    12: 'High Value Pay Bills',
    13: 'Pay Bills (Double Payments)',
    14: 'Pay Bill (Multi Party Code)',
    15: 'Pay Bill (Multi DDO)',
    16: 'Same Payment in Different Vouchers',
    17: 'Multi Vouchers (Same Beneficiaries)',
    18: 'Detail Head (VLC - Higher Amount)',
    19: 'Scheme Head (VLC - Higher Amount)',
    20: 'Dynamic DDO Anomaly (Z-Score & IQR)',
    21: 'March Rush Spending Spikes (GFR 290)',
    22: 'Ghost Employee Cross-Audit',
    23: 'Near-Duplicate Amount (Permutations)',
    32: 'FVC Labour & Wages Payments',
    33: 'MH 2245 Disaster Relief / Aapda',
    34: 'VLC vs POL Amount Reconciliation',
    99: '📊 Red Flag Dashboard',
    'dashboard': '📊 Red Flag Dashboard',
    98: '🎯 High-Risk Entity Radar',
    'radar': '🎯 High-Risk Entity Radar'
};

var POL_FLAG_METADATA = {
    1: {
        num: 1,
        title: "Single Acc, Multi Beneficiary",
        fullTitle: "Single Account Credited to Multiple Beneficiaries",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Single bank account credited with payments against multiple distinct beneficiary names, indicating potential misdirection of treasury funds."
    },
    2: {
        num: 2,
        title: "Single Acc, Multi Party Codes",
        fullTitle: "Single Account Mapped to Multiple Party Codes",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Same bank account number mapped across different vendor / party identification codes in master data."
    },
    3: {
        num: 3,
        title: "Single Account-Multi Payments",
        fullTitle: "Frequent Multiple Payments to Same Account",
        cat: "Vendor & Contingent Bill",
        risk: "MEDIUM / REVIEW",
        auditNote: "High frequency of payment disbursements transferred into the same bank account within short time intervals."
    },
    4: {
        num: 4,
        title: "Duplicate Amount Across Bills",
        fullTitle: "Duplicate Payment Amounts Across Bills",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Identical gross payment amounts disbursed across vouchers to detect potential duplicate billing or split payments."
    },
    16: {
        num: 16,
        title: "Same Payment in Different Vouchers",
        fullTitle: "Identical Payment in Different Vouchers",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Matching payment amounts and accounts processed under different voucher numbers and bill tokens."
    },
    5: {
        num: 5,
        title: "Multiple Bills in Same Account",
        fullTitle: "Multiple Bills Credited to Same Account",
        cat: "Vendor & Contingent Bill",
        risk: "MEDIUM / REVIEW",
        auditNote: "Multiple sanctioned bills belonging to different bill types credited into a single vendor bank account."
    },
    6: {
        num: 6,
        title: "Splitting of Bills",
        fullTitle: "Splitting of Bills (FVC Threshold Anomalies)",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Potential splitting of bills below statutory sanctioning thresholds or tender limits on Fully Vouched Contingent bills."
    },
    7: {
        num: 7,
        title: "Multiple DPF/GPF Bills",
        fullTitle: "Multiple DPF / GPF Drawals",
        cat: "Salary & Establishment Bill",
        risk: "HIGH REVIEW",
        auditNote: "Multiple provident fund advances or withdrawal bills drawn for the same employee within the period."
    },
    8: {
        num: 8,
        title: "TA Bill Anomalies",
        fullTitle: "Traveling Allowance (TA) Anomalies",
        cat: "Salary & Establishment Bill",
        risk: "LOW / REVIEW",
        auditNote: "Multiple or overlapping traveling allowance claims and excessive mileage disbursements in close succession."
    },
    9: {
        num: 9,
        title: "Medical Bill Anomalies",
        fullTitle: "Medical Reimbursement Anomalies",
        cat: "Salary & Establishment Bill",
        risk: "MEDIUM / REVIEW",
        auditNote: "Frequent or high-value medical reimbursement claims processed repeatedly for the same beneficiary."
    },
    10: {
        num: 10,
        title: "Pay Bills (Diff. Name)",
        fullTitle: "Pay Bill Beneficiary Name Variations",
        cat: "Salary & Establishment Bill",
        risk: "MEDIUM / REVIEW",
        auditNote: "Discrepancies and spelling variations in employee or beneficiary name across consecutive pay bills."
    },
    11: {
        num: 11,
        title: "Pay Bills (Multiple Payments)",
        fullTitle: "Multiple Salary Payments in Single Month",
        cat: "Salary & Establishment Bill",
        risk: "HIGH REVIEW",
        auditNote: "Multiple pay bill drawals and monthly salary disbursements to the same employee within a single calendar month."
    },
    12: {
        num: 12,
        title: "High Value Pay Bills",
        fullTitle: "High Value Salary Disbursements",
        cat: "Salary & Establishment Bill",
        risk: "MEDIUM / REVIEW",
        auditNote: "Salary payments exceeding normal cadre pay ceilings or abnormal surges in monthly net salary disbursement."
    },
    13: {
        num: 13,
        title: "Pay Bills (Double Payments)",
        fullTitle: "Duplicate Pay Bill Payments",
        cat: "Salary & Establishment Bill",
        risk: "HIGH REVIEW",
        auditNote: "Exact duplicate salary amounts disbursed to the same account under separate bill tokens."
    },
    14: {
        num: 14,
        title: "Pay Bill (Multi Party Code)",
        fullTitle: "Pay Bill Across Multiple Party Codes",
        cat: "Salary & Establishment Bill",
        risk: "HIGH REVIEW",
        auditNote: "Salary credits routed through conflicting or changing party / employee master codes."
    },
    15: {
        num: 15,
        title: "Pay Bill (Multi DDO)",
        fullTitle: "Pay Bill Drawn Across Multiple DDOs",
        cat: "Salary & Establishment Bill",
        risk: "HIGH REVIEW",
        auditNote: "Salary drawn simultaneously from multiple Drawing and Disbursing Officers (DDOs) for the same employee."
    },
    17: {
        num: 17,
        title: "Multi Vouchers (Same Beneficiaries)",
        fullTitle: "Multi Vouchers Sharing Exact Same Beneficiary Account Set",
        cat: "Vendor & Contingent Bill",
        risk: "HIGH REVIEW",
        auditNote: "Multiple different payment vouchers sharing the exact same group of beneficiary bank accounts, highlighting potential repeated or split batch payments."
    },
    18: {
        num: 18,
        title: "Detail Head (VLC - Higher Amount)",
        fullTitle: "Detail Head Expenditure Spikes (VLC Linked)",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Disproportionately high expenditure under specific detail heads compared to baseline allocations."
    },
    19: {
        num: 19,
        title: "Scheme Head (VLC - Higher Amount)",
        fullTitle: "Scheme Head Expenditure Concentration (VLC Linked)",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Excessive expenditure concentration or abnormal surges under specific government scheme heads."
    },
    20: {
        num: 20,
        title: "Dynamic DDO Anomaly (Z-Score & IQR)",
        fullTitle: "Statistical Outliers (Z-Score & IQR)",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Statistical outlier detection highlighting DDO payments exceeding 3 standard deviations or 1.5× IQR."
    },
    21: {
        num: 21,
        title: "March Rush Spending Spikes",
        fullTitle: "March Rush & Year-End Spending Spike Detection (GFR Rule 290)",
        cat: "Forensic & Regulatory (GFR Rules)",
        risk: "CRITICAL REVIEW",
        auditNote: "Identifies abnormal expenditure surges in the final week of March (March 25-31) exceeding annual baseline disbursement patterns to detect potential fund lapse avoidance under GFR Rule 290."
    },
    22: {
        num: 22,
        title: "Ghost Employee Cross-Audit",
        fullTitle: "Ghost Employee Cross-Audit (PayRoll vs POL)",
        cat: "Forensic & Regulatory (GFR Rules)",
        risk: "CRITICAL REVIEW",
        auditNote: "Forensic cross-module audit identifying government employees receiving non-salary disbursements under other DDOs or external schemes."
    },
    32: {
        num: 32,
        title: "FVC Labour / Wages Payments",
        fullTitle: "FVC Labour & Wages Payments (Detail Head 02)",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Disbursements under Fully Vouched Contingent (FVC) bills for Labour / Wages (Detail Head 02 / Mazdoor narration) prohibited without competent authority sanction."
    },
    33: {
        num: 33,
        title: "MH 2245 Aapda Relief Audit",
        fullTitle: "Major Head 2245 Disaster Relief / Aapda Payments Audit",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Scheme-wise expenditure audit under Major Head 2245 (Relief on account of Natural Calamities), detecting multi-DDO claims and duplicate relief benefits."
    },
    23: {
        num: 23,
        title: "Near-Duplicate Amount (Permutations)",
        fullTitle: "Near-Duplicate Amount & Numeric Permutation Fraud (5+ Digits, 4-Digit Match)",
        cat: "Forensic & Regulatory (GFR Rules)",
        risk: "HIGH REVIEW",
        auditNote: "Identifies amounts with 5 or more digits sharing 4+ digits within the same account or party, detecting trailing zero (10x/100x) inflation and prepended leading digits."
    },
    34: {
        num: 34,
        title: "VLC vs POL Amount Reconciliation",
        fullTitle: "VLC vs POL Amount Reconciliation & Treasury Deduction Audit",
        cat: "VLC & Scheme Head Analysis",
        risk: "HIGH REVIEW",
        auditNote: "Reconciles treasury passed voucher amount in VLC against electronic disbursements in POL. Identifies statutory deductions (IT-TDS, GST-TDS, Labour Cess) and flags critical excess payouts."
    }
};

function initAnalyser() {
    initAnalyserFiles();
    initAnalyserPreview();
    initAnalyserFlags();
}

// ══════════════════════════════════════════════════════════════
// Screen 1: File Selection
// ══════════════════════════════════════════════════════════════
function initAnalyserFiles() {
    var panel = document.getElementById('panel-analyser-files');
    if (!panel) return;
    panel.innerHTML =
        '<div class="page-header" style="flex-shrink:0;margin-bottom:16px;">' +
            '<h1 class="page-title">Step 1: Select Payment &amp; VLC Files</h1>' +
            '<p class="page-subtitle">Choose POL payment Excel files and optional VLC data file to merge &amp; analyse</p>' +
        '</div>' +
        '<div style="flex:1;min-height:0;display:flex;flex-direction:column;margin-bottom:16px;">' +
            '<label style="font-weight:600;font-size:0.9rem;color:var(--accent-primary);margin-bottom:8px;display:block;flex-shrink:0;">1. POL Payment Files (Required)</label>' +
            '<div style="display:flex;gap:16px;margin-bottom:12px;flex-shrink:0;">' +
                '<div class="action-card" style="flex:1;padding:20px;" onclick="selectSingleFile()">' +
                    '<div class="action-card-icon">📄</div>' +
                    '<div class="action-card-title">Select Payment Files</div>' +
                    '<p class="text-muted" style="font-size:0.78rem;position:relative;">Choose one or more Excel files</p>' +
                '</div>' +
                '<div class="action-card" style="flex:1;padding:20px;" onclick="selectFolder()">' +
                    '<div class="action-card-icon">📁</div>' +
                    '<div class="action-card-title">Select Folder</div>' +
                    '<p class="text-muted" style="font-size:0.78rem;position:relative;">Load all Excel files from a folder</p>' +
                '</div>' +
            '</div>' +
            '<div id="file-summary" class="status-bar" style="display:none;flex-shrink:0;"></div>' +
            '<div id="file-list-container" class="file-list" style="flex:1;min-height:60px;overflow-y:auto;">' +
                '<div id="file-list-placeholder" style="padding:18px 14px;color:var(--text-muted);font-size:0.85rem;">No payment files selected yet. Use the cards above to add files.</div>' +
            '</div>' +
        '</div>' +
        '<div style="flex-shrink:0;margin-bottom:16px;">' +
            '<label style="font-weight:600;font-size:0.9rem;color:var(--accent-primary);margin-bottom:8px;display:block;">2. VLC Data File (Optional)</label>' +
            '<div style="display:flex;gap:16px;align-items:center;">' +
                '<div class="action-card" style="flex:1;padding:14px 20px;display:flex;align-items:center;gap:14px;cursor:pointer;" onclick="selectVlcFile()">' +
                    '<div class="action-card-icon" style="font-size:1.6rem;margin:0;color:#4fc3f7;">🔗</div>' +
                    '<div style="flex:1;text-align:left;">' +
                        '<div class="action-card-title" style="font-size:1rem;">Browse VLC Data File</div>' +
                        '<p class="text-muted" style="font-size:0.78rem;margin:0;">Select local VLC dataset (.xlsx, .xls, .csv) for automatic linking</p>' +
                    '</div>' +
                '</div>' +
                '<div class="action-card" style="flex:1;padding:14px 20px;display:flex;align-items:center;gap:14px;cursor:pointer;border-color:rgba(59,130,246,0.4);" onclick="openVlcDbModal()">' +
                    '<div class="action-card-icon" style="font-size:1.6rem;margin:0;color:#38bdf8;">🗄️</div>' +
                    '<div style="flex:1;text-align:left;">' +
                        '<div class="action-card-title" style="font-size:1rem;color:#38bdf8;">Extract from VLC Database</div>' +
                        '<p class="text-muted" style="font-size:0.78rem;margin:0;">Direct SQL Developer query over ZScaler (Oracle 19c Cloud)</p>' +
                    '</div>' +
                '</div>' +
            '</div>' +
            '<div id="vlc-file-container" style="margin-top:8px;">' +
                '<div id="vlc-file-placeholder" style="padding:10px 14px;color:var(--text-muted);font-size:0.85rem;background:var(--bg-secondary);border-radius:6px;border:1px dashed var(--border-color);">No VLC data file selected (linking will be skipped).</div>' +
            '</div>' +
        '</div>' +
        '<div style="flex-shrink:0;display:flex;justify-content:center;">' +
            '<button id="merge-btn" class="btn btn-primary" style="padding:14px 48px;font-size:1.05rem;font-weight:700;letter-spacing:0.5px;min-width:260px;" onclick="startMerge()" disabled>Merge &amp; Load →</button>' +
        '</div>';

    renderFileList();
    renderVlcFileStatus();
}

async function selectSingleFile() {
    try {
        var files = await pywebview.api.select_files();
        if (files && files.length > 0) {
            files.forEach(function(f) {
                if (selectedFiles.indexOf(f) === -1) selectedFiles.push(f);
            });
            renderFileList();
        }
    } catch(e) { showToast('Error selecting files: ' + e, 'error'); }
}

async function selectFolder() {
    try {
        var folder = await pywebview.api.select_folder();
        if (folder) {
            var files = await pywebview.api.get_excel_files_in_folder(folder);
            if (files && files.length > 0) {
                files.forEach(function(f) {
                    if (selectedFiles.indexOf(f) === -1) selectedFiles.push(f);
                });
                renderFileList();
            } else {
                showToast('No Excel files found in the selected folder', 'error');
            }
        }
    } catch(e) { showToast('Error: ' + e, 'error'); }
}

async function selectVlcFile() {
    try {
        if (!window.pywebview || !pywebview.api) {
            showToast('API connection error', 'error');
            return;
        }
        var file = await pywebview.api.select_vlc_file();
        if (file) {
            selectedVlcFile = file;
            renderVlcFileStatus();
        }
    } catch(e) {
        showToast('Error selecting VLC file: ' + e, 'error');
    }
}

function clearVlcFile() {
    selectedVlcFile = null;
    renderVlcFileStatus();
}

function renderVlcFileStatus() {
    var container = document.getElementById('vlc-file-container');
    if (!container) return;

    if (!selectedVlcFile) {
        container.innerHTML = '<div id="vlc-file-placeholder" style="padding:10px 14px;color:var(--text-muted);font-size:0.85rem;background:var(--bg-secondary);border-radius:6px;border:1px dashed var(--border-color);">No VLC data file selected (linking will be skipped).</div>';
        return;
    }

    var name = selectedVlcFile.split('\\').pop().split('/').pop();
    container.innerHTML =
        '<div class="file-item" style="border-left:4px solid #4fc3f7;background:rgba(79,195,247,0.08);">' +
            '<span style="font-size:1.1rem;">🔗</span>' +
            '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;color:#4fc3f7;font-weight:600;">' + _escHtml(name) + '</span>' +
            '<span class="badge" style="background:#4fc3f7;color:#000;margin-right:8px;font-size:0.75rem;padding:2px 8px;border-radius:12px;">VLC Selected</span>' +
            '<button class="btn-icon" onclick="clearVlcFile()" title="Remove VLC File">✕</button>' +
        '</div>';
}

// Rotating color palette for file names
var FILE_COLORS = ['#4fc3f7','#ce93d8','#ffd54f','#80cbc4','#f48fb1','#90caf9','#a5d6a7','#ffab91','#b39ddb','#80deea'];

function renderFileList() {
    var container = document.getElementById('file-list-container');
    var placeholder = document.getElementById('file-list-placeholder');
    var summary = document.getElementById('file-summary');
    var mergeBtn = document.getElementById('merge-btn');

    if (!container) return;

    if (selectedFiles.length === 0) {
        if (placeholder) placeholder.style.display = 'block';
        if (summary) summary.style.display = 'none';
        if (mergeBtn) mergeBtn.disabled = true;
        var rows = container.querySelectorAll('.file-item');
        rows.forEach(function(r) { r.remove(); });
        if (window.pywebview && pywebview.api) {
            pywebview.api.save_session_state({ "last_selected_files": [] });
        }
        return;
    }

    if (placeholder) placeholder.style.display = 'none';
    if (summary) {
        summary.style.display = 'inline-block';
        summary.textContent = selectedFiles.length + ' payment file(s) selected';
    }

    var rows = container.querySelectorAll('.file-item');
    rows.forEach(function(r) { r.remove(); });

    var frag = document.createDocumentFragment();
    selectedFiles.forEach(function(f, i) {
        var name = f.split('\\').pop().split('/').pop();
        var color = FILE_COLORS[i % FILE_COLORS.length];
        var div = document.createElement('div');
        div.className = 'file-item';
        div.innerHTML =
            '<span>📄</span>' +
            '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;color:' + color + ';font-weight:500;">' + _escHtml(name) + '</span>' +
            '<button class="btn-icon" onclick="removeFile(' + i + ')" title="Remove">✕</button>';
        frag.appendChild(div);
    });
    container.appendChild(frag);
    if (mergeBtn) mergeBtn.disabled = false;

    if (window.pywebview && pywebview.api) {
        pywebview.api.save_session_state({ "last_selected_files": Array.isArray(selectedFiles) ? selectedFiles.slice(0, 50) : [] });
    }
}

function removeFile(idx) {
    selectedFiles.splice(idx, 1);
    renderFileList();
}

async function cancelPOLMerge() {
    if (window.pywebview && pywebview.api && pywebview.api.cancel_merge) {
        try {
            await pywebview.api.cancel_merge();
        } catch(e) {
            console.error('Failed to cancel POL merge:', e);
        }
    }
}

async function startMerge() {
    if (selectedFiles.length === 0) return;
    var msg = selectedVlcFile ? 'Merging payment files & linking VLC data...' : 'Merging payment files...';
    showProgress(msg, { onCancel: cancelPOLMerge });
    try {
        var res = await pywebview.api.start_merge(selectedFiles, selectedVlcFile);
        if (res && res.error) {
            hideProgress();
            showToast('Merge error: ' + res.error, 'error');
            var btn = document.getElementById('merge-btn');
            if (btn) btn.disabled = false;
        }
    } catch(e) {
        hideProgress();
        showToast('Merge failed: ' + e, 'error');
        var btn = document.getElementById('merge-btn');
        if (btn) btn.disabled = false;
    }
}

// Called by Python
function onMergeProgress(data) {
    updateProgress(data.percent || data, data.message || '');
}

function onMergeComplete(data) {
    hideProgress();
    mergeResult = data;
    skippedFiles = data.skipped_files || [];

    var toastMsg = 'Merged ' + (data.total_rows || 0).toLocaleString() + ' POL rows';
    if (data.vlc_stats && data.vlc_stats.matched_rows) {
        toastMsg += ' & linked ' + data.vlc_stats.matched_rows.toLocaleString() + ' VLC rows (' + data.vlc_stats.match_rate_pct + '% match)';
    }
    toastMsg += ' successfully!';

    showToast(toastMsg, 'success');
    initPreviewTable(data);
    navigateAnalyser('preview');
    preFetchBillTypes();
}

function onMergeWarning(data) {
    var msg = (typeof data === 'string') ? data : ((data && data.message) || 'Warning occurred during merge.');
    showToast(msg, 'warning');
}

function onMergeCancelled(data) {
    hideProgress();
    var msg = (typeof data === 'string') ? data : ((data && data.message) || 'POL merge cancelled by user.');
    showToast(msg, 'warning');
    var btn = document.getElementById('merge-btn');
    if (btn) btn.disabled = false;
}

function onMergeError(data) {
    hideProgress();
    var msg = (typeof data === 'string') ? data : (data.message || 'Unknown error');
    showToast('Merge failed: ' + msg, 'error');
    var btn = document.getElementById('merge-btn');
    if (btn) btn.disabled = false;
}

// ══════════════════════════════════════════════════════════════
// Screen 2: Data Preview (Database-Wide Filtering, Pagination & Extraction)
// ══════════════════════════════════════════════════════════════
var _previewMasterData = { columns: [], rows: [] };
var _previewFilteredRows = [];
var _previewState = {
    filters: {
        major_heads: [],
        financial_years: [],
        treasuries: [],
        years: [],
        months: [],
        bill_types: [],
        min_amount: '',
        max_amount: '',
        party_name: '',
        voucher_no: '',
        search_query: ''
    },
    page: 1,
    pageSize: 100,
    totalPages: 1,
    totalFilteredRows: 0,
    totalFilteredAmount: 0,
    totalDbRows: 0,
    vlcStats: null,
    sortBy: 'Date_Of_Payment',
    sortDir: 'asc',
    options: {
        major_heads: [],
        financial_years: [],
        treasuries: [],
        years: [],
        months: [],
        bill_types: []
    },
    drawerOpen: false,
    loading: false
};

function initAnalyserPreview() {
    var panel = document.getElementById('panel-analyser-preview');
    if (!panel) return;
    panel.innerHTML =
        '<div class="page-header" style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:12px;">' +
            '<div>' +
                '<h1 class="page-title">Step 2: Database Preview</h1>' +
                '<p id="preview-stats" class="page-subtitle" style="display:flex;align-items:center;gap:8px;">' +
                    '<span>Loading database...</span>' +
                '</p>' +
            '</div>' +
            '<div style="display:flex;gap:8px;">' +
                '<button class="btn btn-secondary btn-sm" onclick="navigateAnalyser(\'files\')">← Back</button>' +
                '<button class="btn btn-secondary btn-sm" id="skipped-btn" onclick="showSkippedFiles()" style="display:none">Skipped Files</button>' +
                '<button class="btn btn-primary btn-sm" onclick="goToFlags()">Run Flags Analysis →</button>' +
            '</div>' +
        '</div>' +

        '<!-- Preview Toolbar -->' +
        '<div class="preview-toolbar" style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px;padding:8px 12px;background:var(--bg-secondary);border:1px solid var(--border-color);border-radius:8px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:10px;flex:1;min-width:320px;">' +
                '<div style="position:relative;flex:1;max-width:380px;">' +
                    '<input type="text" id="preview-table-search" placeholder="🔍 Search database (Party, Voucher, Acc, Bill Type)..." class="search-input" onkeydown="if(event.key===\'Enter\')applyPreviewFilters()" style="width:100%;padding:6px 30px 6px 12px;font-size:0.82rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-card);color:var(--text-primary);" />' +
                    '<span id="preview-search-clear" onclick="clearPreviewSearch()" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--text-muted);font-size:12px;display:none;">✕</span>' +
                '</div>' +
                '<button class="btn btn-secondary btn-sm" id="preview-filter-toggle-btn" onclick="togglePreviewFilterDrawer()" style="display:flex;align-items:center;gap:6px;font-weight:600;">' +
                    '🎛 Filters <span id="preview-filter-badge" style="display:none;background:var(--accent-color,#3b82f6);color:#fff;font-size:0.7rem;padding:1px 6px;border-radius:10px;">0</span>' +
                '</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="applyPreviewFilters()" title="Execute search & filters against entire database" style="display:flex;align-items:center;gap:4px;font-weight:600;color:var(--accent-color,#3b82f6);">' +
                    '🔍 Apply' +
                '</button>' +
                '<button class="btn btn-secondary btn-sm" id="preview-quick-extract-btn" onclick="exportPreviewData(\'filtered_excel\')" title="Directly extract all filtered records from the entire database to Excel" style="display:none;align-items:center;gap:5px;font-weight:600;background:rgba(59,130,246,0.1);border-color:var(--accent-color,#3b82f6);color:var(--accent-color,#3b82f6);">' +
                    '📥 Extract Filtered Data' +
                '</button>' +
            '</div>' +
            '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
                '<button class="btn btn-secondary btn-sm" onclick="startPreviewEpayDownload()" title="Check E-Payment Status for selected or visible vouchers" style="display:flex;align-items:center;gap:5px;font-weight:600;">' +
                    '📋 Check E-Payment Status' +
                '</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="startPreviewVoucherDownload()" title="Download vouchers for selected records" style="display:flex;align-items:center;gap:5px;font-weight:600;">' +
                    '📥 Download Voucher' +
                '</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="toggleInspector()" title="Open Voucher Inspector (Space)" style="display:flex;align-items:center;gap:5px;">' +
                    '🔍 Inspect' +
                '</button>' +
                '<div style="position:relative;display:inline-block;">' +
                    '<button class="btn btn-secondary btn-sm export-btn" id="preview-export-btn" onclick="togglePreviewExportDropdown(event)" style="display:flex;align-items:center;gap:5px;font-weight:600;">' +
                        '📤 Export ▾' +
                    '</button>' +
                    '<div id="preview-export-dropdown" class="dropdown-menu" style="display:none;position:absolute;right:0;top:100%;margin-top:4px;z-index:1000;min-width:250px;box-shadow:0 4px 14px rgba(0,0,0,0.35);border:1px solid var(--border-color);border-radius:6px;background:var(--bg-card);padding:4px 0;">' +
                        (typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('dropdown') : '') +
                        '<button onclick="exportPreviewData(\'filtered_excel\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">📥 Export Filtered Records (Excel)</button>' +
                        '<button onclick="exportPreviewData(\'filtered_csv\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">📄 Export Filtered Records (CSV)</button>' +
                        '<button onclick="exportPreviewData(\'filtered_parquet\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">⚡ Export Filtered Records (Parquet)</button>' +
                        '<div style="border-top:1px solid var(--border-color);margin:4px 0;"></div>' +
                        '<button onclick="exportPreviewData(\'selected\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">📌 Export Selected Rows</button>' +
                        '<button onclick="exportPreviewData(\'visible\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">👁 Export Current Page</button>' +
                        '<div style="border-top:1px solid var(--border-color);margin:4px 0;"></div>' +
                        '<button onclick="exportPreviewData(\'all_excel\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">📗 Export All Database (Excel)</button>' +
                        '<button onclick="exportPreviewData(\'all_csv\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">📄 Export All Database (CSV)</button>' +
                        '<button onclick="exportPreviewData(\'all_parquet\')" style="width:100%;text-align:left;padding:8px 14px;background:none;border:none;cursor:pointer;color:var(--text-primary);font-size:0.82rem;display:flex;align-items:center;gap:6px;">⚡ Export All Database (Parquet)</button>' +
                    '</div>' +
                '</div>' +
            '</div>' +
        '</div>' +

        '<!-- Collapsible Filter Drawer -->' +
        '<div id="preview-filter-drawer" style="display:none;margin-bottom:10px;padding:14px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:8px;">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;border-bottom:1px solid var(--border-color);padding-bottom:6px;">' +
                '<h4 style="margin:0;font-size:0.88rem;color:var(--text-primary);display:flex;align-items:center;gap:6px;">' +
                    '🎛 Database Filter & Extraction Options <span style="font-size:0.75rem;color:var(--text-muted);font-weight:normal;">(Supports Multiple Values)</span>' +
                '</h4>' +
                '<button onclick="togglePreviewFilterDrawer()" style="background:none;border:none;color:var(--text-muted);cursor:pointer;font-size:16px;">✕</button>' +
            '</div>' +
            '<div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(220px, 1fr));gap:12px;margin-bottom:12px;">' +
                '<!-- Major Head Multi-Value -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Major Head(s) (Multi-Select):</label>' +
                    '<div id="preview-mh-multiselect" class="preview-multiselect-container" style="position:relative;">' +
                        '<input type="text" id="preview-filter-mh" placeholder="Select or type e.g. 2203, 2204, 4700" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                        '<div id="preview-mh-dropdown" style="display:none;position:absolute;top:100%;left:0;right:0;max-height:180px;overflow-y:auto;z-index:1100;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;padding:4px;box-shadow:0 4px 12px rgba(0,0,0,0.3);margin-top:2px;"></div>' +
                    '</div>' +
                    '<div id="preview-mh-chips" style="display:flex;flex-wrap:wrap;gap:4px;margin-top:4px;"></div>' +
                '</div>' +

                '<!-- Treasury Multi-Value -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Treasury (Multi-Select):</label>' +
                    '<input type="text" id="preview-filter-treasury" placeholder="e.g. 180, 190" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +

                '<!-- Financial Year Multi-Value -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Financial Year(s) (Multi-Select):</label>' +
                    '<div id="preview-fy-multiselect" class="preview-multiselect-container" style="position:relative;">' +
                        '<input type="text" id="preview-filter-fy" placeholder="Select or type e.g. 2021-22, 2022-23" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                        '<div id="preview-fy-dropdown" style="display:none;position:absolute;top:100%;left:0;right:0;max-height:180px;overflow-y:auto;z-index:1100;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;padding:4px;box-shadow:0 4px 12px rgba(0,0,0,0.3);margin-top:2px;"></div>' +
                    '</div>' +
                    '<div id="preview-fy-chips" style="display:flex;flex-wrap:wrap;gap:4px;margin-top:4px;"></div>' +
                '</div>' +

                '<!-- Year Multi-Value -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Year(s):</label>' +
                    '<input type="text" id="preview-filter-year" placeholder="e.g. 2021, 2022" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +

                '<!-- Month Multi-Value -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Month(s):</label>' +
                    '<input type="text" id="preview-filter-month" placeholder="e.g. 04, 05, 07" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +

                '<!-- Amount Range -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Amount Range (₹):</label>' +
                    '<div style="display:flex;gap:6px;align-items:center;">' +
                        '<input type="number" id="preview-filter-min-amt" placeholder="Min ₹" class="search-input" style="flex:1;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                        '<span style="color:var(--text-muted);font-size:0.8rem;">–</span>' +
                        '<input type="number" id="preview-filter-max-amt" placeholder="Max ₹" class="search-input" style="flex:1;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                    '</div>' +
                '</div>' +

                '<!-- Party Name / Keyword -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Party Name(s):</label>' +
                    '<input type="text" id="preview-filter-party" placeholder="e.g. Sharma, Sondhiya" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +

                '<!-- Voucher Number -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Voucher No(s):</label>' +
                    '<input type="text" id="preview-filter-voucher" placeholder="e.g. 0011, 0046" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +

                '<!-- Bill Type -->' +
                '<div>' +
                    '<label style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;color:var(--text-secondary);">Bill Type:</label>' +
                    '<input type="text" id="preview-filter-billtype" placeholder="e.g. PAY, CONTINGENT" class="search-input" style="width:100%;padding:6px 8px;font-size:0.8rem;border-radius:6px;border:1px solid var(--border-color);background:var(--bg-secondary);color:var(--text-primary);" />' +
                '</div>' +
            '</div>' +
            '<div style="display:flex;justify-content:flex-end;gap:8px;border-top:1px solid var(--border-color);padding-top:10px;">' +
                '<button class="btn btn-secondary btn-sm" onclick="clearPreviewFilters()">✕ Clear All Filters</button>' +
                '<button class="btn btn-primary btn-sm" onclick="applyPreviewFilters()" style="font-weight:600;">🔍 Apply Filters</button>' +
            '</div>' +
        '</div>' +

        '<!-- Active Filter Chips Container -->' +
        '<div id="preview-active-chips" style="display:none;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px;padding:6px 10px;background:rgba(59,130,246,0.06);border:1px solid rgba(59,130,246,0.2);border-radius:6px;">' +
            '<span style="font-size:0.75rem;font-weight:600;color:var(--accent-color,#3b82f6);">Active Filters:</span>' +
            '<div id="preview-chips-list" style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;"></div>' +
            '<button onclick="clearPreviewFilters()" style="background:none;border:none;color:var(--accent-color,#3b82f6);cursor:pointer;font-size:0.74rem;text-decoration:underline;margin-left:auto;">Clear All</button>' +
        '</div>' +

        '<!-- Data Table Container -->' +
        '<div id="preview-table" class="data-table-container" style="flex:1;position:relative;"></div>' +

        '<!-- Pagination & Rows Bar -->' +
        '<div id="preview-pagination-bar" style="display:flex;align-items:center;justify-content:space-between;padding:8px 12px;margin-top:8px;background:var(--bg-secondary);border:1px solid var(--border-color);border-radius:8px;flex-wrap:wrap;gap:10px;">' +
            '<div style="display:flex;align-items:center;gap:8px;font-size:0.8rem;color:var(--text-secondary);">' +
                '<span>Rows per page:</span>' +
                '<select id="preview-page-size" onchange="changePreviewPageSize(this.value)" style="padding:4px 8px;font-size:0.8rem;border-radius:4px;border:1px solid var(--border-color);background:var(--bg-card);color:var(--text-primary);">' +
                    '<option value="50">50</option>' +
                    '<option value="100" selected>100</option>' +
                    '<option value="250">250</option>' +
                    '<option value="500">500</option>' +
                    '<option value="1000">1000</option>' +
                '</select>' +
                '<span id="preview-rows-summary" style="margin-left:10px;font-weight:500;color:var(--text-primary);">Showing 0 of 0 records</span>' +
            '</div>' +
            '<div style="display:flex;align-items:center;gap:6px;">' +
                '<button class="btn btn-secondary btn-sm" id="preview-page-first" onclick="goToPreviewPage(1)" title="First Page">⏮</button>' +
                '<button class="btn btn-secondary btn-sm" id="preview-page-prev" onclick="goToPreviewPage(_previewState.page - 1)" title="Previous Page">◀</button>' +
                '<span style="font-size:0.8rem;color:var(--text-primary);padding:0 6px;">' +
                    'Page <input type="number" id="preview-page-input" value="1" min="1" onkeydown="if(event.key===\'Enter\')goToPreviewPage(parseInt(this.value)||1)" style="width:48px;padding:3px 6px;text-align:center;font-size:0.8rem;border-radius:4px;border:1px solid var(--border-color);background:var(--bg-card);color:var(--text-primary);" /> of <span id="preview-page-total">1</span>' +
                '</span>' +
                '<button class="btn btn-secondary btn-sm" id="preview-page-next" onclick="goToPreviewPage(_previewState.page + 1)" title="Next Page">▶</button>' +
                '<button class="btn btn-secondary btn-sm" id="preview-page-last" onclick="goToPreviewPage(_previewState.totalPages)" title="Last Page">⏭</button>' +
            '</div>' +
        '</div>';

    initPreviewDropdownListeners();
}

async function checkAndAutoLoadPreview() {
    if (_previewState.totalDbRows > 0 && _previewMasterData.rows && _previewMasterData.rows.length > 0) {
        return;
    }
    if (!window.pywebview || !pywebview.api) return;
    try {
        var dbInfo = await pywebview.api.get_database_info();
        if (dbInfo && dbInfo.row_count > 0) {
            var previewData = await pywebview.api.get_preview_data();
            var restoredRows = (previewData && (previewData.rows || previewData.preview)) || [];
            mergeResult = {
                total_rows: (previewData && previewData.total_rows) || dbInfo.row_count,
                columns: (previewData && previewData.columns) || dbInfo.columns,
                rows: restoredRows,
                preview: restoredRows,
                vlc_stats: (previewData && previewData.vlc_stats) || dbInfo.vlc_stats || null
            };
            initPreviewTable(mergeResult);
            if (typeof preFetchBillTypes === 'function') preFetchBillTypes();
        } else {
            var statsEl = document.getElementById('preview-stats');
            if (statsEl) statsEl.innerHTML = '<span style="color:var(--text-muted);">No database loaded</span>';
            var summaryEl = document.getElementById('preview-rows-summary');
            if (summaryEl) summaryEl.textContent = 'Showing 0 of 0 records';
            var tableEl = document.getElementById('preview-table');
            if (tableEl && (!_previewMasterData.rows || _previewMasterData.rows.length === 0)) {
                tableEl.innerHTML = '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:320px;text-align:center;color:var(--text-muted);padding:40px 20px;">' +
                    '<div style="font-size:3rem;margin-bottom:12px;opacity:0.8;">📂</div>' +
                    '<h3 style="font-size:1.15rem;color:var(--text-primary);margin-bottom:6px;">No Database Loaded</h3>' +
                    '<p style="max-width:440px;font-size:0.85rem;line-height:1.5;margin-bottom:18px;">No processed POL dataset found in this workspace session. Add raw Excel/CSV files in Step 1 and click <strong>Merge & Process POL Data</strong>.</p>' +
                    '<button class="btn btn-primary btn-sm" onclick="navigateAnalyser(\'files\')" style="display:inline-flex;align-items:center;gap:6px;font-weight:600;">' +
                        '← Go to Step 1 (Files)' +
                    '</button>' +
                    '</div>';
            }
        }
    } catch(e) {
        console.warn("Auto-load preview check warning:", e);
    }
}

function initPreviewTable(data) {
    if (data && data.total_rows) {
        _previewState.totalDbRows = data.total_rows;
    }
    if (data && data.vlc_stats) {
        _previewState.vlcStats = data.vlc_stats;
    }
    var previewRows = (data && (data.rows || data.preview)) || [];
    _previewMasterData = {
        columns: (data && data.columns) || [],
        rows: previewRows.slice(),
        total_rows: (data && data.total_rows) || previewRows.length
    };
    _previewFilteredRows = previewRows.slice();

    var btn = document.getElementById('skipped-btn');
    if (btn) btn.style.display = 'inline-flex';

    // Populate filter options asynchronously
    loadPreviewFilterOptions();

    // If data already contains total rows, initialize page 1
    if (previewRows.length > 0) {
        _previewState.totalFilteredRows = (data && data.total_rows) || previewRows.length;
        _previewState.page = 1;
        _previewState.totalPages = Math.ceil(_previewState.totalFilteredRows / _previewState.pageSize) || 1;
        renderDataTable('preview-table', data.columns, previewRows, {
            checkboxes: true,
            showEpayIcon: true
        });
        updatePreviewPaginationControls();
        updatePreviewStats();
    } else {
        // Query backend for page 1
        loadPreviewPage(1);
    }
}

async function loadPreviewFilterOptions() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.get_preview_filter_options) return;
    try {
        var res = await pywebview.api.get_preview_filter_options();
        if (res && res.status === 'success') {
            _previewState.options = {
                major_heads: res.major_heads || [],
                financial_years: res.financial_years || [],
                treasuries: res.treasuries || [],
                years: res.years || [],
                months: res.months || [],
                bill_types: res.bill_types || []
            };
            buildMajorHeadDropdown();
            buildFinancialYearDropdown();
        }
    } catch(e) {
        console.warn('Failed to load preview filter options:', e);
    }
}

function buildMajorHeadDropdown() {
    var dd = document.getElementById('preview-mh-dropdown');
    if (!dd || !_previewState.options.major_heads) return;
    var heads = _previewState.options.major_heads;
    var html = '<div style="display:flex;justify-content:space-between;padding:4px 8px;border-bottom:1px solid var(--border-color);font-size:0.74rem;">' +
               '<span style="cursor:pointer;color:var(--accent-color,#3b82f6);font-weight:600;" onclick="selectAllMajorHeads(true)">Select All</span>' +
               '<span style="cursor:pointer;color:var(--text-muted);" onclick="selectAllMajorHeads(false)">Clear</span>' +
               '</div>';
    heads.forEach(function(mh) {
        var checked = (_previewState.filters.major_heads || []).indexOf(mh) !== -1 ? 'checked' : '';
        html += '<label style="display:flex;align-items:center;gap:6px;padding:4px 8px;cursor:pointer;font-size:0.78rem;color:var(--text-primary);border-radius:4px;" onmouseover="this.style.background=\'rgba(255,255,255,0.06)\'" onmouseout="this.style.background=\'none\'">' +
                '<input type="checkbox" value="' + mh + '" ' + checked + ' onchange="toggleMajorHeadSelection(\'' + mh + '\', this.checked)" /> ' +
                '<span>Major Head ' + mh + '</span>' +
                '</label>';
    });
    dd.innerHTML = html;
}

function buildFinancialYearDropdown() {
    var dd = document.getElementById('preview-fy-dropdown');
    if (!dd || !_previewState.options.financial_years) return;
    var fys = _previewState.options.financial_years;
    var html = '<div style="display:flex;justify-content:space-between;padding:4px 8px;border-bottom:1px solid var(--border-color);font-size:0.74rem;">' +
               '<span style="cursor:pointer;color:var(--accent-color,#3b82f6);font-weight:600;" onclick="selectAllFinancialYears(true)">Select All</span>' +
               '<span style="cursor:pointer;color:var(--text-muted);" onclick="selectAllFinancialYears(false)">Clear</span>' +
               '</div>';
    fys.forEach(function(fy) {
        var checked = (_previewState.filters.financial_years || []).indexOf(fy) !== -1 ? 'checked' : '';
        html += '<label style="display:flex;align-items:center;gap:6px;padding:4px 8px;cursor:pointer;font-size:0.78rem;color:var(--text-primary);border-radius:4px;" onmouseover="this.style.background=\'rgba(255,255,255,0.06)\'" onmouseout="this.style.background=\'none\'">' +
                '<input type="checkbox" value="' + fy + '" ' + checked + ' onchange="toggleFinancialYearSelection(\'' + fy + '\', this.checked)" /> ' +
                '<span>FY ' + fy + '</span>' +
                '</label>';
    });
    dd.innerHTML = html;
}

function initPreviewDropdownListeners() {
    var input = document.getElementById('preview-filter-mh');
    var dd = document.getElementById('preview-mh-dropdown');
    if (input && dd) {
        input.addEventListener('focus', function() {
            dd.style.display = 'block';
        });
        input.addEventListener('input', function() {
            var q = input.value.trim().toLowerCase();
            var labels = dd.querySelectorAll('label');
            labels.forEach(function(lbl) {
                var txt = lbl.textContent.toLowerCase();
                lbl.style.display = (txt.indexOf(q) !== -1) ? 'flex' : 'none';
            });
            dd.style.display = 'block';
        });
    }

    var fyInput = document.getElementById('preview-filter-fy');
    var fyDd = document.getElementById('preview-fy-dropdown');
    if (fyInput && fyDd) {
        fyInput.addEventListener('focus', function() {
            fyDd.style.display = 'block';
        });
        fyInput.addEventListener('input', function() {
            var q = fyInput.value.trim().toLowerCase();
            var labels = fyDd.querySelectorAll('label');
            labels.forEach(function(lbl) {
                var txt = lbl.textContent.toLowerCase();
                lbl.style.display = (txt.indexOf(q) !== -1) ? 'flex' : 'none';
            });
            fyDd.style.display = 'block';
        });
    }

    document.addEventListener('click', function(e) {
        var mhContainer = document.getElementById('preview-mh-multiselect');
        if (mhContainer && !mhContainer.contains(e.target)) {
            var dropdown = document.getElementById('preview-mh-dropdown');
            if (dropdown) dropdown.style.display = 'none';
        }
        var fyContainer = document.getElementById('preview-fy-multiselect');
        if (fyContainer && !fyContainer.contains(e.target)) {
            var dropdownFy = document.getElementById('preview-fy-dropdown');
            if (dropdownFy) dropdownFy.style.display = 'none';
        }
    });
}

function toggleMajorHeadSelection(mh, isSelected) {
    var list = _previewState.filters.major_heads || [];
    if (isSelected) {
        if (list.indexOf(mh) === -1) list.push(mh);
    } else {
        list = list.filter(function(x) { return x !== mh; });
    }
    _previewState.filters.major_heads = list;
    renderMajorHeadChips();
}

function selectAllMajorHeads(select) {
    if (select) {
        _previewState.filters.major_heads = (_previewState.options.major_heads || []).slice();
    } else {
        _previewState.filters.major_heads = [];
    }
    buildMajorHeadDropdown();
    renderMajorHeadChips();
}

function renderMajorHeadChips() {
    var container = document.getElementById('preview-mh-chips');
    if (!container) return;
    var list = _previewState.filters.major_heads || [];
    if (list.length === 0) {
        container.innerHTML = '';
        return;
    }
    var html = '';
    list.forEach(function(mh) {
        html += '<span style="display:inline-flex;align-items:center;gap:4px;padding:2px 6px;background:var(--bg-secondary);border:1px solid var(--border-color);border-radius:4px;font-size:0.74rem;color:var(--text-primary);">' +
                mh + ' <span onclick="toggleMajorHeadSelection(\'' + mh + '\', false); buildMajorHeadDropdown();" style="cursor:pointer;color:var(--text-muted);font-weight:bold;">✕</span>' +
                '</span>';
    });
    container.innerHTML = html;
}

function toggleFinancialYearSelection(fy, isSelected) {
    var list = _previewState.filters.financial_years || [];
    if (isSelected) {
        if (list.indexOf(fy) === -1) list.push(fy);
    } else {
        list = list.filter(function(x) { return x !== fy; });
    }
    _previewState.filters.financial_years = list;
    renderFinancialYearChips();
}

function selectAllFinancialYears(select) {
    if (select) {
        _previewState.filters.financial_years = (_previewState.options.financial_years || []).slice();
    } else {
        _previewState.filters.financial_years = [];
    }
    buildFinancialYearDropdown();
    renderFinancialYearChips();
}

function renderFinancialYearChips() {
    var container = document.getElementById('preview-fy-chips');
    if (!container) return;
    var list = _previewState.filters.financial_years || [];
    if (list.length === 0) {
        container.innerHTML = '';
        return;
    }
    var html = '';
    list.forEach(function(fy) {
        html += '<span style="display:inline-flex;align-items:center;gap:4px;padding:2px 6px;background:var(--bg-secondary);border:1px solid var(--border-color);border-radius:4px;font-size:0.74rem;color:var(--text-primary);">' +
                'FY ' + fy + ' <span onclick="toggleFinancialYearSelection(\'' + fy + '\', false); buildFinancialYearDropdown();" style="cursor:pointer;color:var(--text-muted);font-weight:bold;">✕</span>' +
                '</span>';
    });
    container.innerHTML = html;
}

function togglePreviewFilterDrawer() {
    var drawer = document.getElementById('preview-filter-drawer');
    if (!drawer) return;
    var isOpen = drawer.style.display !== 'none';
    drawer.style.display = isOpen ? 'none' : 'block';
    _previewState.drawerOpen = !isOpen;
}

async function loadPreviewPage(page) {
    page = Math.max(1, parseInt(page) || 1);
    _previewState.page = page;
    _previewState.loading = true;

    var tableEl = document.getElementById('preview-table');
    if (tableEl && _previewFilteredRows.length === 0) {
        tableEl.innerHTML = '<div style="padding:40px;text-align:center;color:var(--text-muted);">' +
                            '<div class="spinner" style="margin:0 auto 12px auto;width:28px;height:28px;border:3px solid var(--border-color);border-top-color:var(--accent-color,#3b82f6);border-radius:50%;animation:spin 0.8s linear infinite;"></div>' +
                            'Querying database records across ' + (_previewState.totalDbRows || 0).toLocaleString() + ' rows…</div>';
    }

    try {
        if (!window.pywebview || !pywebview.api || !pywebview.api.query_preview_data) {
            return;
        }

        var res = await pywebview.api.query_preview_data(
            _previewState.filters,
            _previewState.page,
            _previewState.pageSize,
            _previewState.sortBy,
            _previewState.sortDir
        );

        if (res && res.error) {
            showToast('Query error: ' + res.error, 'error');
            return;
        }

        var rows = (res && res.rows) || [];
        var cols = (res && res.columns) || _previewMasterData.columns || [];

        _previewMasterData.columns = cols;
        _previewMasterData.rows = rows;
        _previewFilteredRows = rows.slice();

        _previewState.totalFilteredRows = (res && res.total_filtered_rows !== undefined) ? res.total_filtered_rows : rows.length;
        _previewState.totalFilteredAmount = (res && res.total_filtered_amount) || 0;
        _previewState.totalDbRows = (res && res.total_db_rows) || _previewState.totalDbRows;
        _previewState.totalPages = (res && res.total_pages) || Math.ceil(_previewState.totalFilteredRows / _previewState.pageSize) || 1;
        if (res && res.vlc_stats && !_previewState.vlcStats) {
            _previewState.vlcStats = res.vlc_stats;
        }

        if (rows.length > 0) {
            renderDataTable('preview-table', cols, rows, {
                checkboxes: true,
                showEpayIcon: true
            });
        } else {
            if (tableEl) {
                tableEl.innerHTML = '<div style="padding:32px;text-align:center;color:var(--text-muted);">' +
                                    '🔍 No records found matching the active filters.<br/>' +
                                    '<button class="btn btn-secondary btn-sm" onclick="clearPreviewFilters()" style="margin-top:10px;">Clear Filters</button>' +
                                    '</div>';
            }
        }

        updatePreviewPaginationControls();
        updatePreviewStats();
        updateActiveFilterChips();
    } catch(e) {
        showToast('Error loading preview page: ' + e, 'error');
    } finally {
        _previewState.loading = false;
    }
}

function updatePreviewStats() {
    var stats = document.getElementById('preview-stats');
    if (!stats) return;

    var filterCount = getActiveFilterRuleCount();
    var amtStr = _previewState.totalFilteredAmount ? ' · ₹' + (_previewState.totalFilteredAmount).toLocaleString('en-IN', {maximumFractionDigits: 2}) : '';

    var vlcStr = '';
    if (_previewState.vlcStats && _previewState.vlcStats.matched_rows) {
        var mRows = Number(_previewState.vlcStats.matched_rows).toLocaleString();
        var mPct = _previewState.vlcStats.match_rate_pct !== undefined ? _previewState.vlcStats.match_rate_pct : 0;
        vlcStr = ' · ' + mRows + ' Matched VLC Rows (' + mPct + '%)';
    }

    if (filterCount > 0) {
        stats.innerHTML = '<span style="color:var(--accent-color,#3b82f6);font-weight:600;">Showing ' + _previewState.totalFilteredRows.toLocaleString() + ' filtered records' + amtStr + '</span>' +
                          '<span style="color:var(--text-muted);font-size:0.8rem;"> (out of ' + _previewState.totalDbRows.toLocaleString() + ' total in database' + vlcStr + ')</span>';
    } else {
        if (_previewState.vlcStats && _previewState.vlcStats.matched_rows) {
            stats.textContent = (_previewState.totalDbRows || 0).toLocaleString() + ' POL Rows' + vlcStr + ' · ' + (_previewMasterData.columns || []).length + ' columns' + amtStr;
        } else {
            stats.textContent = (_previewState.totalDbRows || 0).toLocaleString() + ' total rows · ' + (_previewMasterData.columns || []).length + ' columns' + amtStr;
        }
    }

    var quickExtractBtn = document.getElementById('preview-quick-extract-btn');
    if (quickExtractBtn) {
        quickExtractBtn.style.display = filterCount > 0 ? 'inline-flex' : 'none';
        quickExtractBtn.textContent = '📥 Extract ' + _previewState.totalFilteredRows.toLocaleString() + ' Filtered Rows';
    }
}

function updatePreviewPaginationControls() {
    var summaryEl = document.getElementById('preview-rows-summary');
    if (summaryEl) {
        var startRow = _previewState.totalFilteredRows > 0 ? ((_previewState.page - 1) * _previewState.pageSize + 1) : 0;
        var endRow = Math.min(_previewState.page * _previewState.pageSize, _previewState.totalFilteredRows);
        summaryEl.textContent = 'Showing ' + startRow.toLocaleString() + '–' + endRow.toLocaleString() + ' of ' + _previewState.totalFilteredRows.toLocaleString() + ' records';
    }

    var pageInput = document.getElementById('preview-page-input');
    if (pageInput) {
        pageInput.value = _previewState.page;
        pageInput.max = _previewState.totalPages;
    }

    var totalPageSpan = document.getElementById('preview-page-total');
    if (totalPageSpan) {
        totalPageSpan.textContent = _previewState.totalPages.toLocaleString();
    }

    var btnFirst = document.getElementById('preview-page-first');
    var btnPrev = document.getElementById('preview-page-prev');
    var btnNext = document.getElementById('preview-page-next');
    var btnLast = document.getElementById('preview-page-last');

    if (btnFirst) btnFirst.disabled = _previewState.page <= 1;
    if (btnPrev) btnPrev.disabled = _previewState.page <= 1;
    if (btnNext) btnNext.disabled = _previewState.page >= _previewState.totalPages;
    if (btnLast) btnLast.disabled = _previewState.page >= _previewState.totalPages;
}

function goToPreviewPage(page) {
    if (page < 1) page = 1;
    if (page > _previewState.totalPages) page = _previewState.totalPages;
    if (page === _previewState.page) return;
    loadPreviewPage(page);
}

function changePreviewPageSize(size) {
    _previewState.pageSize = parseInt(size) || 100;
    _previewState.page = 1;
    loadPreviewPage(1);
}

function applyPreviewFilters() {
    var searchInput = document.getElementById('preview-table-search');
    var sq = searchInput ? searchInput.value.trim() : '';

    var clearBtn = document.getElementById('preview-search-clear');
    if (clearBtn) clearBtn.style.display = sq ? 'inline' : 'none';

    var mhInput = document.getElementById('preview-filter-mh');
    var mhTyped = mhInput ? mhInput.value.trim() : '';
    var mhList = (_previewState.filters.major_heads || []).slice();
    if (mhTyped) {
        var typedParts = mhTyped.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean);
        typedParts.forEach(function(p) {
            if (mhList.indexOf(p) === -1) mhList.push(p);
        });
    }

    var fyInput = document.getElementById('preview-filter-fy');
    var fyTyped = fyInput ? fyInput.value.trim() : '';
    var fyList = (_previewState.filters.financial_years || []).slice();
    if (fyTyped) {
        var typedFyParts = fyTyped.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean);
        typedFyParts.forEach(function(p) {
            if (fyList.indexOf(p) === -1) fyList.push(p);
        });
    }

    var trInput = document.getElementById('preview-filter-treasury');
    var yrInput = document.getElementById('preview-filter-year');
    var moInput = document.getElementById('preview-filter-month');
    var minAmtInput = document.getElementById('preview-filter-min-amt');
    var maxAmtInput = document.getElementById('preview-filter-max-amt');
    var partyInput = document.getElementById('preview-filter-party');
    var voucherInput = document.getElementById('preview-filter-voucher');
    var btInput = document.getElementById('preview-filter-billtype');

    _previewState.filters = {
        major_heads: mhList,
        financial_years: fyList,
        treasuries: trInput ? trInput.value.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean) : [],
        years: yrInput ? yrInput.value.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean) : [],
        months: moInput ? moInput.value.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean) : [],
        bill_types: btInput ? btInput.value.split(/[,;\s]+/).map(function(s){return s.trim();}).filter(Boolean) : [],
        min_amount: minAmtInput ? minAmtInput.value.trim() : '',
        max_amount: maxAmtInput ? maxAmtInput.value.trim() : '',
        party_name: partyInput ? partyInput.value.trim() : '',
        voucher_no: voucherInput ? voucherInput.value.trim() : '',
        search_query: sq
    };

    var drawer = document.getElementById('preview-filter-drawer');
    if (drawer) drawer.style.display = 'none';

    loadPreviewPage(1);
}

function clearPreviewFilters() {
    _previewState.filters = {
        major_heads: [],
        financial_years: [],
        treasuries: [],
        years: [],
        months: [],
        bill_types: [],
        min_amount: '',
        max_amount: '',
        party_name: '',
        voucher_no: '',
        search_query: ''
    };

    var ids = ['preview-table-search', 'preview-filter-mh', 'preview-filter-fy', 'preview-filter-treasury', 'preview-filter-year',
               'preview-filter-month', 'preview-filter-min-amt', 'preview-filter-max-amt', 'preview-filter-party',
               'preview-filter-voucher', 'preview-filter-billtype'];
    ids.forEach(function(id) {
        var el = document.getElementById(id);
        if (el) el.value = '';
    });

    var clearBtn = document.getElementById('preview-search-clear');
    if (clearBtn) clearBtn.style.display = 'none';

    renderMajorHeadChips();
    buildMajorHeadDropdown();
    renderFinancialYearChips();
    buildFinancialYearDropdown();

    var drawer = document.getElementById('preview-filter-drawer');
    if (drawer) drawer.style.display = 'none';

    loadPreviewPage(1);
}

function clearPreviewSearch() {
    var searchInput = document.getElementById('preview-table-search');
    if (searchInput) searchInput.value = '';
    var clearBtn = document.getElementById('preview-search-clear');
    if (clearBtn) clearBtn.style.display = 'none';
    _previewState.filters.search_query = '';
    loadPreviewPage(1);
}

function getActiveFilterRuleCount() {
    var f = _previewState.filters || {};
    var count = 0;
    if (f.major_heads && f.major_heads.length > 0) count++;
    if (f.financial_years && f.financial_years.length > 0) count++;
    if (f.treasuries && f.treasuries.length > 0) count++;
    if (f.years && f.years.length > 0) count++;
    if (f.months && f.months.length > 0) count++;
    if (f.bill_types && f.bill_types.length > 0) count++;
    if (f.min_amount) count++;
    if (f.max_amount) count++;
    if (f.party_name) count++;
    if (f.voucher_no) count++;
    if (f.search_query) count++;
    return count;
}

function updateActiveFilterChips() {
    var count = getActiveFilterRuleCount();
    var badge = document.getElementById('preview-filter-badge');
    if (badge) {
        badge.style.display = count > 0 ? 'inline-block' : 'none';
        badge.textContent = count;
    }

    var chipsBar = document.getElementById('preview-active-chips');
    var chipsList = document.getElementById('preview-chips-list');
    if (!chipsBar || !chipsList) return;

    if (count === 0) {
        chipsBar.style.display = 'none';
        chipsList.innerHTML = '';
        return;
    }

    chipsBar.style.display = 'flex';
    var f = _previewState.filters;
    var html = '';

    if (f.major_heads && f.major_heads.length > 0) {
        html += createFilterChip('Major Head', f.major_heads.join(', '), function() {
            _previewState.filters.major_heads = [];
            var el = document.getElementById('preview-filter-mh');
            if (el) el.value = '';
            renderMajorHeadChips();
            buildMajorHeadDropdown();
            loadPreviewPage(1);
        });
    }
    if (f.financial_years && f.financial_years.length > 0) {
        html += createFilterChip('Financial Year', f.financial_years.join(', '), function() {
            _previewState.filters.financial_years = [];
            var el = document.getElementById('preview-filter-fy');
            if (el) el.value = '';
            renderFinancialYearChips();
            buildFinancialYearDropdown();
            loadPreviewPage(1);
        });
    }
    if (f.treasuries && f.treasuries.length > 0) {
        html += createFilterChip('Treasury', f.treasuries.join(', '), function() {
            _previewState.filters.treasuries = [];
            var el = document.getElementById('preview-filter-treasury');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.years && f.years.length > 0) {
        html += createFilterChip('Year', f.years.join(', '), function() {
            _previewState.filters.years = [];
            var el = document.getElementById('preview-filter-year');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.months && f.months.length > 0) {
        html += createFilterChip('Month', f.months.join(', '), function() {
            _previewState.filters.months = [];
            var el = document.getElementById('preview-filter-month');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.min_amount) {
        html += createFilterChip('Min Amt', '₹' + parseFloat(f.min_amount).toLocaleString('en-IN'), function() {
            _previewState.filters.min_amount = '';
            var el = document.getElementById('preview-filter-min-amt');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.max_amount) {
        html += createFilterChip('Max Amt', '₹' + parseFloat(f.max_amount).toLocaleString('en-IN'), function() {
            _previewState.filters.max_amount = '';
            var el = document.getElementById('preview-filter-max-amt');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.party_name) {
        html += createFilterChip('Party', f.party_name, function() {
            _previewState.filters.party_name = '';
            var el = document.getElementById('preview-filter-party');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.voucher_no) {
        html += createFilterChip('Voucher No', f.voucher_no, function() {
            _previewState.filters.voucher_no = '';
            var el = document.getElementById('preview-filter-voucher');
            if (el) el.value = '';
            loadPreviewPage(1);
        });
    }
    if (f.search_query) {
        html += createFilterChip('Search', f.search_query, function() {
            clearPreviewSearch();
        });
    }

    chipsList.innerHTML = html;
}

function createFilterChip(label, value, onRemove) {
    var chipId = 'chip_' + Math.random().toString(36).substr(2, 9);
    window['_removeChip_' + chipId] = onRemove;
    return '<span style="display:inline-flex;align-items:center;gap:5px;padding:2px 8px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:12px;font-size:0.75rem;color:var(--text-primary);">' +
           '<strong style="color:var(--accent-color,#3b82f6);">' + label + ':</strong> ' + value +
           '<span onclick="window[\'_removeChip_' + chipId + '\']()" style="cursor:pointer;color:var(--text-muted);font-weight:bold;margin-left:2px;">✕</span>' +
           '</span>';
}

function filterPreviewTable(query) {
    // Kept for backward compatibility if invoked; forwards to applyPreviewFilters with debounce
    clearTimeout(window._previewSearchDebounce);
    window._previewSearchDebounce = setTimeout(function() {
        applyPreviewFilters();
    }, 400);
}

async function startPreviewEpayDownload() {
    if (!window.isDevMode) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }
    var checked = (typeof getVsCheckedRows === 'function') ? getVsCheckedRows('preview-table', _previewFilteredRows) : [];
    if (checked && checked.length > 0) {
        if (typeof loadEpayVouchersForDownload === 'function') {
            loadEpayVouchersForDownload({
                all_flagged: false,
                checkedRows: checked
            });
        }
        return;
    }

    var totalRows = _previewFilteredRows.length;
    if (totalRows === 0) {
        showToast('No preview records available for E-Payment download.', 'warning');
        return;
    }
    var msg = "No individual records are selected.\n\n" +
              "Do you want to download E-Payment Status for all " + totalRows.toLocaleString() + " visible preview records?\n\n" +
              "Click OK to proceed, or Cancel to go back and select specific records.";
    if (!(await showConfirmDialog('Download E-Payment Status', msg, 'Proceed', '#2563eb'))) {
        return;
    }
    if (typeof loadEpayVouchersForDownload === 'function') {
        loadEpayVouchersForDownload({
            all_flagged: false,
            checkedRows: _previewFilteredRows.slice()
        });
    }
}

async function startPreviewVoucherDownload() {
    if (!window.isDevMode) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }
    var checked = (typeof getVsCheckedRows === 'function') ? getVsCheckedRows('preview-table', _previewFilteredRows) : [];
    if (!checked || checked.length === 0) {
        var totalRows = _previewFilteredRows.length;
        if (totalRows === 0) {
            showToast('No preview records available to download.', 'warning');
            return;
        }
        var msg = "No individual records are selected.\n\n" +
                  "Do you want to download vouchers for all " + totalRows.toLocaleString() + " visible preview records?\n\n" +
                  "Click OK to proceed, or Cancel to select specific records.";
        if (!(await showConfirmDialog('Download Vouchers', msg, 'Proceed', '#2563eb'))) return;
        checked = _previewFilteredRows.slice();
    }
    showToast('Opening Voucher Downloader with ' + checked.length + ' records...', 'info');
    if (typeof switchTab === 'function') switchTab('voucher_downloader');
    try {
        var res = await pywebview.api.launch_voud_downloader(checked);
        if (res && res.error) {
            showToast('Failed to launch: ' + res.error, 'error');
        }
    } catch(e) {
        showToast('Error launching: ' + e, 'error');
    }
}

function togglePreviewExportDropdown(event) {
    if (event) event.stopPropagation();
    var menu = document.getElementById('preview-export-dropdown');
    if (!menu) return;
    if (menu.style.display === 'none' || !menu.style.display) {
        menu.style.top = '';
        menu.style.left = '';
        menu.style.display = 'block';
    } else {
        menu.style.display = 'none';
    }
}

document.addEventListener('click', function(e) {
    var menu = document.getElementById('preview-export-dropdown');
    if (menu && !e.target.closest('#preview-export-dropdown') && !e.target.closest('#preview-export-btn')) {
        menu.style.display = 'none';
    }
});

async function exportPreviewData(scope) {
    var menu = document.getElementById('preview-export-dropdown');
    if (menu) menu.style.display = 'none';
    var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;

    var exportPlan = null;
    if (scope === 'filtered_excel') {
        var count = _previewState.totalFilteredRows;
        exportPlan = {
            spinner: 'Extracting all ' + count.toLocaleString() + ' filtered database records to Excel…',
            args: [_previewState.filters, 'excel', _previewState.sortBy, _previewState.sortDir, null, maskFlag],
            fmt: 'excel',
            optimizeMem: true
        };
    } else if (scope === 'filtered_csv') {
        var count = _previewState.totalFilteredRows;
        exportPlan = {
            spinner: 'Extracting all ' + count.toLocaleString() + ' filtered database records to CSV…',
            args: [_previewState.filters, 'csv', _previewState.sortBy, _previewState.sortDir, null, maskFlag],
            fmt: 'csv'
        };
    } else if (scope === 'filtered_parquet') {
        var count = _previewState.totalFilteredRows;
        exportPlan = {
            spinner: 'Extracting all ' + count.toLocaleString() + ' filtered database records to Parquet…',
            args: [_previewState.filters, 'parquet', _previewState.sortBy, _previewState.sortDir, null, maskFlag],
            fmt: 'parquet'
        };
    } else if (scope === 'all_excel') {
        exportPlan = {
            spinner: 'Exporting entire merged database to Excel…',
            args: [{}, 'excel', null, 'asc', 'Merged_POL_Database', maskFlag],
            fmt: 'excel',
            optimizeMem: true
        };
    } else if (scope === 'all_csv') {
        exportPlan = {
            spinner: 'Exporting entire merged database to CSV…',
            args: [{}, 'csv', null, 'asc', 'Merged_POL_Database', maskFlag],
            fmt: 'csv'
        };
    } else if (scope === 'all_parquet') {
        exportPlan = {
            spinner: 'Exporting entire merged database to Parquet…',
            args: [{}, 'parquet', null, 'asc', 'Merged_POL_Database', maskFlag],
            fmt: 'parquet'
        };
    }

    if (exportPlan) {
        showExportSpinner(exportPlan.spinner);
        try {
            var res = await pywebview.api.export_preview_filtered.apply(pywebview.api, exportPlan.args);
            hideExportSpinner();
            if (res && res.error) {
                showToast('Export error: ' + res.error, 'error');
            } else if (res && res.status === 'success') {
                showToast(res.message || 'Export completed successfully!', 'success');
                if (res.filepath && typeof onExportComplete === 'function') {
                    onExportComplete(res.filepath, exportPlan.fmt);
                }
            }
            if (exportPlan.optimizeMem && window.pywebview && pywebview.api && pywebview.api.optimize_memory) {
                pywebview.api.optimize_memory().catch(function() {});
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
        return;
    }

    if (scope === 'selected') {
        var checked = (typeof getVsCheckedRows === 'function') ? getVsCheckedRows('preview-table', _previewFilteredRows) : [];
        if (!checked || checked.length === 0) {
            showToast('Please select at least one row by checking its checkbox.', 'warning');
            return;
        }
        showExportSpinner('Exporting ' + checked.length + ' selected preview rows…');
        try {
            var res = await pywebview.api.export_custom_rows(_previewMasterData.columns, checked, 'Preview_Selected_Records', maskFlag);
            hideExportSpinner();
            if (res && res.error) {
                showToast('Export error: ' + res.error, 'error');
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
        return;
    }

    if (scope === 'visible') {
        if (!_previewFilteredRows || _previewFilteredRows.length === 0) {
            showToast('No visible rows to export.', 'warning');
            return;
        }
        showExportSpinner('Exporting ' + _previewFilteredRows.length + ' visible rows…');
        try {
            var res = await pywebview.api.export_custom_rows(_previewMasterData.columns, _previewFilteredRows, 'Preview_Visible_Page', maskFlag);
            hideExportSpinner();
            if (res && res.error) {
                showToast('Export error: ' + res.error, 'error');
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
        return;
    }
}

function showSkippedFiles() {
    var existingModal = document.getElementById('skipped-files-modal');
    if (existingModal) existingModal.remove();

    var listHtml = '';
    if (skippedFiles && skippedFiles.length > 0) {
        listHtml = '<div style="display:flex;flex-direction:column;gap:8px;max-height:360px;overflow-y:auto;padding-right:4px;">';
        skippedFiles.forEach(function(item) {
            listHtml +=
                '<div style="background:var(--bg-primary);border:1px solid var(--border-color);border-radius:6px;padding:10px 14px;display:flex;flex-direction:column;gap:4px;">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                        '<span style="font-weight:600;color:var(--text-primary);font-size:0.88rem;">📄 ' + _escHtml(item.filename) + '</span>' +
                        (item.filepath ? '<button class="btn btn-secondary btn-sm" style="padding:2px 8px;font-size:0.75rem;" onclick="openSkippedFile(\'' + _escHtml(item.filepath.replace(/\\/g, '\\\\')) + '\')">📂 Open File</button>' : '') +
                    '</div>' +
                    '<div style="font-size:0.8rem;color:#ef4444;background:rgba(239,68,68,0.08);padding:4px 8px;border-radius:4px;word-break:break-all;">' +
                        '⚠️ ' + _escHtml(item.reason || 'Unknown reason') +
                    '</div>' +
                '</div>';
        });
        listHtml += '</div>';
    } else {
        listHtml =
            '<div style="text-align:center;padding:32px 16px;color:var(--text-muted);">' +
                '<div style="font-size:2rem;margin-bottom:8px;">✅</div>' +
                '<div style="font-weight:600;color:var(--text-primary);margin-bottom:4px;">No Files Were Skipped</div>' +
                '<div style="font-size:0.82rem;">All selected payment files were merged successfully without any errors.</div>' +
            '</div>';
    }

    var modal = document.createElement('div');
    modal.id = 'skipped-files-modal';
    modal.className = 'modal-backdrop';
    modal.style.display = 'flex';
    modal.innerHTML =
        '<div class="modal-card" style="max-width:560px;width:90%;">' +
            '<div class="modal-header">' +
                '<h3 style="margin:0;font-size:1.1rem;color:var(--text-primary);">📋 Skipped Files Log (' + (skippedFiles ? skippedFiles.length : 0) + ')</h3>' +
                '<button class="btn-icon" onclick="closeSkippedModal()">✕</button>' +
            '</div>' +
            '<div class="modal-body" style="padding:16px 20px;">' +
                listHtml +
            '</div>' +
            '<div class="modal-footer" style="padding:12px 20px;display:flex;justify-content:flex-end;">' +
                '<button class="btn btn-secondary" onclick="closeSkippedModal()">Close</button>' +
            '</div>' +
        '</div>';

    document.body.appendChild(modal);
}

function openSkippedFile(filepath) {
    if (window.pywebview && pywebview.api) {
        pywebview.api.open_file(filepath);
    }
}

function closeSkippedModal() {
    var staticModal = document.getElementById('skipped-modal');
    if (staticModal) staticModal.style.display = 'none';
    var modal = document.getElementById('skipped-files-modal');
    if (modal) modal.remove();
}
window.closeSkippedModal = closeSkippedModal;

function goToFlags() {
    navigateAnalyser('flags');
    renderPolDashboard();
}

// ══════════════════════════════════════════════════════════════
// Screen 3: Flag Sidebar & Analysis
// ══════════════════════════════════════════════════════════════
var FLAG_CATEGORIES = [
    {
        title: "Vendor & Contingent Bill",
        flags: [1, 2, 3, 4, 5, 6]
    },
    {
        title: "Salary & Establishment Bill",
        flags: [7, 8, 9, 10, 11, 12, 13, 14, 15]
    },
    {
        title: "Multi-Voucher & Duplicate Payment Audits",
        flags: [16, 17]
    },
    {
        title: "VLC & Scheme Head Analysis",
        flags: [18, 19, 20]
    },
    {
        title: "Forensic & Regulatory (GFR Rules)",
        flags: [21, 22, 23]
    },
    {
        title: "Advanced VLC Reconciliations",
        flags: [32, 33, 34]
    }
];

var customRulesList = [];

async function loadCustomRules() {
    if (window.pywebview && pywebview.api && pywebview.api.get_custom_rules) {
        try {
            var rules = await pywebview.api.get_custom_rules();
            if (Array.isArray(rules)) {
                customRulesList = rules;
                rules.forEach(function(r) {
                    if (r.id && r.name) {
                        FLAG_NAMES[r.id] = r.name;
                    }
                });
                renderFlagItemsList();
            }
        } catch (e) {
            console.error("Error loading custom rules:", e);
        }
    }
}

var flagSidebarCollapsed = false;

function toggleFlagSidebar(e) {
    if (e) {
        e.stopPropagation();
        e.preventDefault();
    }
    var sidebar = document.getElementById('flag-sidebar');
    if (!sidebar) return;
    var toggleBtn = document.getElementById('flag-sidebar-toggle');
    var icon = toggleBtn ? toggleBtn.querySelector('.flag-toggle-icon') : null;
    
    flagSidebarCollapsed = !flagSidebarCollapsed;
    
    if (flagSidebarCollapsed) {
        sidebar.classList.add('collapsed');
        if (icon) icon.textContent = '▶';
        if (toggleBtn) toggleBtn.title = 'Expand Checks Sidebar';
    } else {
        sidebar.classList.remove('collapsed');
        if (icon) icon.textContent = '◀';
        if (toggleBtn) toggleBtn.title = 'Collapse Checks Sidebar';
    }
    try {
        localStorage.setItem('flag_sidebar_collapsed', flagSidebarCollapsed ? 'true' : 'false');
    } catch(err) {}
    
    window.dispatchEvent(new Event('resize'));
}

async function runSingleCheck(flagNum, e) {
    if (e) {
        e.stopPropagation();
        e.preventDefault();
    }
    delete analysisResults[flagNum];
    if (flagNum === 99 || String(flagNum) === '99') {
        loadFlag(99);
        return;
    }
    await loadFlag(flagNum);
}

function initAnalyserFlags() {
    var sidebar = document.getElementById('flag-sidebar');
    if (!sidebar) return;
    
    try {
        flagSidebarCollapsed = localStorage.getItem('flag_sidebar_collapsed') === 'true';
    } catch(err) {
        flagSidebarCollapsed = false;
    }

    if (flagSidebarCollapsed) {
        sidebar.classList.add('collapsed');
    } else {
        sidebar.classList.remove('collapsed');
    }
    
    var toggleIconText = flagSidebarCollapsed ? '▶' : '◀';
    var toggleTitle = flagSidebarCollapsed ? 'Expand Checks Sidebar' : 'Collapse Checks Sidebar';
    var currentTName = window.currentTreasuryName || '';

    sidebar.innerHTML = 
        '<div class="flag-sidebar-header">' +
            '<div class="flag-header-content" style="display:flex; align-items:center; justify-content:space-between; width:100%;">' +
                '<span class="flag-sidebar-heading" style="font-size:0.85rem; font-weight:700; color:var(--text-primary); letter-spacing:0.3px;">Audit Checks</span>' +
                '<button id="flag-sidebar-toggle" class="flag-sidebar-toggle-btn" onclick="toggleFlagSidebar(event)" title="' + toggleTitle + '">' +
                    '<span class="flag-toggle-icon">' + toggleIconText + '</span>' +
                '</button>' +
            '</div>' +
        '</div>' +
        '<div style="padding:10px 12px; display:flex; flex-direction:column; gap:8px; border-bottom:1px solid var(--border-color); background:var(--bg-secondary);">' +
            '<button id="run-all-checks-btn" class="btn btn-primary" style="width:100%; padding:9px 12px; font-size:0.82rem; font-weight:600; justify-content:center; gap:6px; box-shadow:0 2px 6px rgba(59,130,246,0.3);" onclick="runAllChecks()" title="Run All Enabled Checks">' +
                '<span id="run-all-checks-icon">⚡</span> <span id="run-all-checks-text">Run All Checks</span>' +
            '</button>' +
            '<button id="pol-nav-dashboard-btn" class="btn btn-secondary btn-sm" style="width:100%; padding:8px 12px; font-size:0.82rem; font-weight:700; justify-content:center; gap:6px; border:1px solid rgba(37,99,235,0.3); background:rgba(37,99,235,0.06); color:#60a5fa; transition:all 0.2s;" onclick="renderPolDashboard()" title="Red Flag Dashboard">' +
                '<span>📊</span> <span class="nav-dash-text">Red Flag Dashboard</span>' +
            '</button>' +
            '<button id="pol-nav-radar-btn" class="btn btn-secondary btn-sm" style="width:100%; padding:8px 12px; font-size:0.82rem; font-weight:700; justify-content:center; gap:6px; border:1px solid rgba(239,68,68,0.35); background:rgba(239,68,68,0.08); color:#f87171; transition:all 0.2s;" onclick="loadFlag(\'radar\')" title="Cross-Check High-Risk Beneficiary Radar">' +
                '<span>🎯</span> <span class="nav-dash-text">High-Risk Radar</span>' +
            '</button>' +
            '<div id="run-all-progress-wrap" style="display:none; flex-direction:column; gap:5px; margin-top:2px;">' +
                '<div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--text-muted);">' +
                    '<span id="run-all-status" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:180px; font-weight:500;">Starting checks...</span>' +
                    '<span id="run-all-count" style="font-weight:700; color:var(--text-primary);">--</span>' +
                '</div>' +
                '<div style="height:5px; background:var(--border-color); border-radius:3px; overflow:hidden;">' +
                    '<div id="run-all-progress-bar" style="width:0%; height:100%; background:var(--accent-primary, #3b82f6); transition:width 0.3s ease;"></div>' +
                '</div>' +
            '</div>' +
        '</div>' +
        '<div class="flag-search-container">' +
            '<label for="flag-search" class="sr-only">Search audit red flags</label>' +
'<input type="text" id="flag-search" class="flag-search-input" aria-label="Search audit red flags" placeholder="Search flags..." oninput="filterFlags()">' +
        '</div>' +
        '<div class="flag-categories-list" id="flag-categories-list"></div>' +
        '<div class="flag-sidebar-footer" id="flag-sidebar-footer">' +
            '<div class="flag-footer-top" style="padding:6px 10px; border-top:1px solid var(--border-color); background:var(--bg-secondary);">' +
                '<button id="flag-sidebar-back-btn" class="btn btn-secondary" style="width:100%; justify-content:center; padding:7px 10px; font-size:0.8rem;" onclick="navigateAnalyser(\'preview\')" title="Back to Preview">' +
                    '← <span id="back-to-preview-text">Back to Preview</span>' +
                '</button>' +
            '</div>' +
            '<div class="sidebar-footer" style="padding:8px 10px; border-top:1px solid var(--border-color); background:var(--bg-secondary);">' +
                '<div class="footer-info">' +
                    '<div id="flag-sidebar-username" class="username-display">' + ((window.appSettings && window.appSettings.username) || 'Auditor') + '</div>' +
                    '<span class="version">v3.5.2 Pro<span class="dev-only"> (Dev)</span></span>' +
                '</div>' +
                '<div class="sidebar-status-wrapper">' +
                    '<div id="flag-sidebar-treasury-pill" role="button" tabindex="0" class="workspace-status-pill flag-sidebar-pill" onclick="openTreasuryModal()" title="Active Treasury: ' + (currentTName || 'Select') + ' (Click to Switch)" style="cursor:pointer; width:100%; justify-content:center; text-align:center;">' +
                        '🏛️ <span class="flag-treasury-name">' + (currentTName || 'Ready') + '</span>' +
                    '</div>' +
                '</div>' +
            '</div>' +
        '</div>';
        
    renderFlagItemsList();
    loadCustomRules();
}

function isAuditCheckEnabled(flagNum) {
    var fn = String(flagNum);
    var defaultDisabled = ['21', '22'];
    if (!appSettings || !appSettings.enabled_checks) {
        if (defaultDisabled.indexOf(fn) !== -1) return false;
        return true;
    }
    var val = appSettings.enabled_checks[fn];
    if (val === undefined) {
        if (defaultDisabled.indexOf(fn) !== -1) return false;
        return true;
    }
    return val !== false;
}

function renderFlagItemsList() {
    var container = document.getElementById('flag-categories-list');
    if (!container) return;
    
    var html = '';
    FLAG_CATEGORIES.forEach(function(cat, catIdx) {
        // Filter flags to only those that are enabled
        var enabledFlags = (cat.flags || []).filter(function(num) {
            return isAuditCheckEnabled(num);
        });
        
        // Hide category completely if no enabled checks are present
        if (enabledFlags.length === 0) return;

        html += '<div class="flag-category" id="flag-cat-' + catIdx + '">';
        if (cat.title) {
            html += '<div class="flag-category-title">' + _escHtml(cat.title) + '</div>';
        }
        html += '<div class="flag-category-items">';
        
        enabledFlags.forEach(function(num) {
            var cached = analysisResults[num];
            var countHtml = '';
            var flaggedActiveCls = '';
            var count = 0;
            if (cached) {
                if (cached.error) {
                    countHtml = '<span class="flag-count-badge" style="background:#ef4444;color:#fff;font-weight:bold;" title="' + _escHtml(cached.error) + '">⚠️</span>';
                } else {
                    count = (cached.total_flagged_rows !== undefined ? cached.total_flagged_rows : (cached.flagged ? cached.flagged.length : 0));
                    countHtml = '<span class="flag-count-badge">' + count.toLocaleString() + '</span>';
                    if (count > 0) {
                        flaggedActiveCls = ' flagged-active';
                    }
                }
            } else {
                countHtml = '<span class="flag-count-badge">—</span>';
            }
            
            var activeCls = (String(currentFlag) === String(num)) ? ' active' : '';

            var rawTitle = FLAG_NAMES[num] || ('Check ' + num);
            var checkTitle = rawTitle.replace(/^\d+\.\s*/, '');
            var cleanTitle = String(checkTitle).replace(/^\d+[\.\:\-\s]+/, '').trim();
            cleanTitle = cleanTitle.replace(/^Flag\s*\d+[\.\:\-\s]*/i, '').trim();
            cleanTitle = cleanTitle.replace(/^Check\s*\d+[\.\:\-\s]*/i, '').trim();
            if (!cleanTitle) cleanTitle = 'Check ' + num;

            var tooltipText = 'Check ' + num + ': ' + cleanTitle + ' (Click to view/run)';
            var collapsedDot = '';
            if (cached && cached.error) {
                collapsedDot = '<span class="flag-collapsed-count-dot" style="background:#ef4444;" title="Error in check"></span>';
            } else if (cached && count > 0) {
                collapsedDot = '<span class="flag-collapsed-count-dot" title="' + count.toLocaleString() + ' cases"></span>';
            }

            html += '<div class="flag-item' + activeCls + flaggedActiveCls + '" id="flag-item-' + num + '" role="button" tabindex="0" onclick="loadFlag(\'' + num + '\')" title="' + _escHtml(tooltipText) + '">' +
                        '<!-- Expanded View -->' +
                        '<div class="flag-item-full">' +
                            '<span class="flag-item-num-prefix">' + num + '.</span>' +
                            '<span class="flag-item-text">' + _escHtml(cleanTitle) + '</span>' +
                        '</div>' +
                        '<div class="flag-item-actions">' +
                            countHtml +
                        '</div>' +
                        '<!-- Collapsed View -->' +
                        '<div class="flag-item-collapsed" title="' + _escHtml(tooltipText) + '">' +
                            '<span class="flag-collapsed-num">' + num + '</span>' +
                            collapsedDot +
                        '</div>' +
                    '</div>';
        });
        
        html += '</div></div>';
    });

    // Dedicated Custom Audit Rules Section
    html += '<div class="flag-category" id="flag-cat-custom">';
    html += '<div class="flag-category-title" style="display:flex; justify-content:space-between; align-items:center; padding-right:8px;">' +
                '<span>🛠️ Custom Audit Checks</span>' +
                '<button type="button" class="btn btn-primary" onclick="openCustomRuleModal()" style="font-size:11px; padding:4px 10px; min-height:26px; line-height:1; border-radius:4px; font-weight:600;" title="Create a new custom audit check">+ Add</button>' +
            '</div>';
    html += '<div class="flag-category-items">';

    if (customRulesList && customRulesList.length > 0) {
        customRulesList.forEach(function(r, cIdx) {
            var rId = r.id;
            var cached = analysisResults[rId];
            var countHtml = '';
            var flaggedActiveCls = '';
            var count = 0;
            if (cached) {
                if (cached.error) {
                    countHtml = '<span class="flag-count-badge" style="background:#ef4444;color:#fff;font-weight:bold;" title="' + _escHtml(cached.error) + '">⚠️</span>';
                } else {
                    count = (cached.total_flagged_rows !== undefined ? cached.total_flagged_rows : (cached.flagged ? cached.flagged.length : 0));
                    countHtml = '<span class="flag-count-badge">' + count.toLocaleString() + '</span>';
                    if (count > 0) {
                        flaggedActiveCls = ' flagged-active';
                    }
                }
            } else {
                countHtml = '<span class="flag-count-badge">—</span>';
            }

            var activeCls = (String(currentFlag) === String(rId)) ? ' active' : '';
            var riskBadge = '';
            if (r.risk_level === 'HIGH') {
                riskBadge = '<span style="color:#ef4444; margin-right:5px; font-size:11px;" title="High Risk">●</span>';
            } else if (r.risk_level === 'LOW') {
                riskBadge = '<span style="color:#3b82f6; margin-right:5px; font-size:11px;" title="Low Risk">●</span>';
            } else {
                riskBadge = '<span style="color:#f59e0b; margin-right:5px; font-size:11px;" title="Medium Risk">●</span>';
            }

            var rTitle = r.name || ('Check ' + (cIdx + 1));
            var customTooltip = 'Custom Check: ' + rTitle + ' (Click to view/run)';
            var collapsedCustomDot = '';
            if (cached && cached.error) {
                collapsedCustomDot = '<span class="flag-collapsed-count-dot" style="background:#ef4444;" title="Error in check"></span>';
            } else if (cached && count > 0) {
                collapsedCustomDot = '<span class="flag-collapsed-count-dot" title="' + count.toLocaleString() + ' cases"></span>';
            }

            html += '<div class="flag-item' + activeCls + flaggedActiveCls + '" id="flag-item-' + rId + '" role="button" tabindex="0" onclick="loadFlag(\'' + rId + '\')" title="' + _escHtml(customTooltip) + '">' +
                        '<!-- Expanded View -->' +
                        '<div class="flag-item-full">' +
                            riskBadge +
                            '<span class="flag-item-text" title="' + _escHtml(r.name) + '">' + _escHtml(r.name) + '</span>' +
                        '</div>' +
                        '<div class="flag-item-actions">' +
                            countHtml +
                            '<button type="button" class="btn-icon" aria-label="Edit rule" onclick="event.stopPropagation(); openCustomRuleModal(\'' + rId + '\')" title="Edit rule" style="background:none; border:none; cursor:pointer; font-size:12px;">✏️</button>' +
                        '</div>' +
                        '<!-- Collapsed View -->' +
                        '<div class="flag-item-collapsed" title="' + _escHtml(customTooltip) + '">' +
                            '<span class="flag-collapsed-num" style="font-size:0.75rem;">C' + (cIdx + 1) + '</span>' +
                            collapsedCustomDot +
                        '</div>' +
                    '</div>';
        });
    } else {
        html += '<div style="padding:10px 14px; font-size:12px; color:var(--text-muted); font-style:italic;">No custom rules yet. Click "+ Add" above to create one.</div>';
    }

    html += '</div></div>';

    container.innerHTML = html;
}

function filterFlags() {
    var query = (document.getElementById('flag-search').value || '').toLowerCase().trim();
    
    FLAG_CATEGORIES.forEach(function(cat, catIdx) {
        var catEl = document.getElementById('flag-cat-' + catIdx);
        var visibleCount = 0;
        
        cat.flags.forEach(function(num) {
            var itemEl = document.getElementById('flag-item-' + num);
            if (!itemEl) return;
            
            var text = (FLAG_NAMES[num] || '').toLowerCase();
            if (!query || text.includes(query)) {
                itemEl.style.display = 'flex';
                visibleCount++;
            } else {
                itemEl.style.display = 'none';
            }
        });
        
        if (catEl) {
            catEl.style.display = (visibleCount > 0) ? 'block' : 'none';
        }
    });

    // Filter custom rules
    var customCatEl = document.getElementById('flag-cat-custom');
    if (customCatEl && customRulesList) {
        var customVisibleCount = 0;
        customRulesList.forEach(function(r) {
            var itemEl = document.getElementById('flag-item-' + r.id);
            if (!itemEl) return;
            var text = ((r.name || '') + ' ' + (r.description || '')).toLowerCase();
            if (!query || text.includes(query)) {
                itemEl.style.display = 'flex';
                customVisibleCount++;
            } else {
                itemEl.style.display = 'none';
            }
        });
        customCatEl.style.display = (customVisibleCount > 0 || !query) ? 'block' : 'none';
    }
}

// ── Custom Rules Modal Management ─────────────────────────────────────
// ── No-Code Visual Custom Rules Builder ────────────────────────────────
var RULE_FIELDS_CONFIG = [
    { key: "Amount_Paid", label: "💰 Amount Paid (₹)", type: "number", placeholder: "e.g. 500000" },
    { key: "Party_Name", label: "👤 Beneficiary / Party Name", type: "text", placeholder: "e.g. Power, Construction, Ltd" },
    { key: "Account_Number", label: "🏦 Bank Account Number", type: "text", placeholder: "e.g. 10293847" },
    { key: "Bill_Type", label: "📄 Bill Type", type: "text", placeholder: "e.g. FVC Bill, Pay Bill, Contingent" },
    { key: "Date_of_Payment", label: "📅 Payment Date", type: "date", placeholder: "DD/MM/YYYY" },
    { key: "Voucher_Number", label: "🧾 Voucher Number", type: "text", placeholder: "e.g. 1001" },
    { key: "Major_Head", label: "🏷️ Major Head (MHCD)", type: "text", placeholder: "e.g. 2055, 2245" },
    { key: "DDO_Code", label: "🏛️ DDO Code", type: "text", placeholder: "e.g. 54321" },
    { key: "Gross_Amount", label: "💵 Gross Amount (₹)", type: "number", placeholder: "e.g. 1000000" },
    { key: "IFSC_Code", label: "🌐 Bank IFSC Code", type: "text", placeholder: "e.g. SBIN0001234" }
];

var OPERATORS_BY_TYPE = {
    number: [
        { key: "gte", label: "Is at least (>=)" },
        { key: "gt", label: "Is greater than (>)" },
        { key: "lte", label: "Is at most (<=)" },
        { key: "lt", label: "Is less than (<)" },
        { key: "eq", label: "Equals exactly (=)" },
        { key: "neq", label: "Does not equal (!=)" },
        { key: "between", label: "Is between (Min and Max)" },
        { key: "is_zero", label: "Is zero (= 0)" }
    ],
    text: [
        { key: "contains", label: "Contains text" },
        { key: "not_contains", label: "Does not contain text" },
        { key: "equals", label: "Equals exactly" },
        { key: "not_equals", label: "Does not equal" },
        { key: "starts_with", label: "Starts with" },
        { key: "ends_with", label: "Ends with" },
        { key: "is_empty", label: "Is empty / missing" },
        { key: "is_not_empty", label: "Has value / not empty" }
    ],
    date: [
        { key: "is_sunday", label: "Falls on Sunday / Weekend" },
        { key: "is_march", label: "Falls in March (Year-End Rush)" },
        { key: "after", label: "Is on or after date" },
        { key: "before", label: "Is on or before date" },
        { key: "equals", label: "Is on exact date" },
        { key: "contains", label: "Contains text (e.g. 2026)" }
    ]
};

var visualCriteriaRows = [];
var _criteriaRowCounter = 1;
var currentRuleArchetype = 'filter';
var customRuleEditorMode = 'visual';
var presetRecipesList = [];

function setCustomRuleEditorMode(mode) {
    customRuleEditorMode = mode || 'visual';
    var btnVis = document.getElementById('custom-rule-tab-btn-visual');
    var btnPy = document.getElementById('custom-rule-tab-btn-python');
    var secVis = document.getElementById('custom-rule-visual-mode-section');
    var secPy = document.getElementById('custom-rule-python-mode-section');

    if (mode === 'python') {
        if (btnVis) { btnVis.classList.remove('active'); btnVis.style.background = 'transparent'; }
        if (btnPy) { btnPy.classList.add('active'); btnPy.style.background = 'var(--bg-secondary)'; }
        if (secVis) secVis.style.display = 'none';
        if (secPy) secPy.style.display = 'block';
        currentRuleArchetype = 'python';

        var pyCodeEl = document.getElementById('custom-rule-python-code');
        if (pyCodeEl && !pyCodeEl.value.trim()) {
            insertPythonRuleTemplate('high_val');
        }
    } else {
        if (btnVis) { btnVis.classList.add('active'); btnVis.style.background = 'var(--bg-secondary)'; }
        if (btnPy) { btnPy.classList.remove('active'); btnPy.style.background = 'transparent'; }
        if (secVis) secVis.style.display = 'block';
        if (secPy) secPy.style.display = 'none';
        currentRuleArchetype = 'filter';
        onCriteriaChanged();
    }
}

function insertPythonRuleTemplate(templateKey) {
    var pyCodeEl = document.getElementById('custom-rule-python-code');
    if (!pyCodeEl) return;

    var snippets = {
        high_val: 
            "# Flag transactions exceeding 10 Lakhs\\n" +
            "def audit_check(df):\\n" +
            "    amounts = pd.to_numeric(df['Amount_Paid'], errors='coerce').fillna(0)\\n" +
            "    flagged = df[amounts >= 1000000].copy()\\n" +
            "    return flagged\\n",
        weekend:
            "# Flag transactions processed on Saturday or Sunday\\n" +
            "def audit_check(df):\\n" +
            "    d_col = 'Date_of_Payment' if 'Date_of_Payment' in df.columns else None\\n" +
            "    if not d_col:\\n" +
            "        return pd.DataFrame()\\n" +
            "    dates = pd.to_datetime(df[d_col], format='%d/%m/%Y', errors='coerce')\\n" +
            "    is_weekend = dates.dt.dayofweek.isin([5, 6])\\n" +
            "    return df[is_weekend].copy()\\n",
        tender_split:
            "# Tender Splitting Evasion Range (Rs 48,000 to Rs 49,999)\\n" +
            "def audit_check(df):\\n" +
            "    amounts = pd.to_numeric(df['Amount_Paid'], errors='coerce').fillna(0)\\n" +
            "    flagged = df[(amounts >= 48000) & (amounts <= 49999)].copy()\\n" +
            "    return flagged\\n",
        party_keyword:
            "# Search for suspicious keywords in Party Name\\n" +
            "def audit_check(df):\\n" +
            "    p_col = 'Party_Name' if 'Party_Name' in df.columns else None\\n" +
            "    if not p_col:\\n" +
            "        return pd.DataFrame()\\n" +
            "    pattern = r'(?i)(cash|bearer|self|miscellaneous|urgent)'\\n" +
            "    matches = df[p_col].astype(str).str.contains(pattern, na=False)\\n" +
            "    return df[matches].copy()\\n",
        duplicate_acc:
            "# Repetitive exact payment amounts into the same bank account\\n" +
            "def audit_check(df):\\n" +
            "    subset = ['Account_Number', 'Amount_Paid']\\n" +
            "    if not all(c in df.columns for c in subset):\\n" +
            "        return pd.DataFrame()\\n" +
            "    amounts = pd.to_numeric(df['Amount_Paid'], errors='coerce').fillna(0)\\n" +
            "    valid = df[amounts > 0].copy()\\n" +
            "    dups = valid.duplicated(subset=subset, keep=False)\\n" +
            "    return valid[dups].copy()\\n"
    };

    if (snippets[templateKey]) {
        pyCodeEl.value = snippets[templateKey].replace(/\\n/g, '\n');
    }
}

function getFieldDef(fieldKey) {
    return RULE_FIELDS_CONFIG.find(function(f) { return f.key === fieldKey; }) || RULE_FIELDS_CONFIG[0];
}

function switchCustomRuleTab(tabName) {
    var tabs = ['designer', 'recipes', 'handbook'];
    tabs.forEach(function(t) {
        var btn = document.getElementById('btn-tab-' + t);
        var pane = document.getElementById('custom-rule-tab-' + t);
        if (btn) {
            if (t === tabName) btn.classList.add('active');
            else btn.classList.remove('active');
        }
        if (pane) {
            pane.style.display = (t === tabName) ? 'block' : 'none';
        }
    });
    if (tabName === 'recipes') {
        loadAndRenderPresetRecipes();
    }
}

function selectRuleArchetype(archKey) {
    currentRuleArchetype = archKey || 'filter';

    var archs = ['filter', 'deviation', 'conflict', 'aggregation'];
    archs.forEach(function(k) {
        var card = document.getElementById('arch-card-' + k);
        if (card) {
            if (k === currentRuleArchetype) card.classList.add('active');
            else card.classList.remove('active');
        }
    });

    var devPanel = document.getElementById('archetype-panel-deviation');
    var confPanel = document.getElementById('archetype-panel-conflict');
    var aggPanel = document.getElementById('archetype-panel-aggregation');
    var critTitle = document.getElementById('criteria-header-title');

    if (devPanel) devPanel.style.display = (currentRuleArchetype === 'deviation') ? 'block' : 'none';
    if (confPanel) confPanel.style.display = (currentRuleArchetype === 'conflict') ? 'block' : 'none';
    if (aggPanel) aggPanel.style.display = (currentRuleArchetype === 'aggregation') ? 'block' : 'none';

    if (critTitle) {
        if (currentRuleArchetype === 'filter') {
            critTitle.textContent = '🎯 Filter Conditions';
        } else {
            critTitle.textContent = '🔍 Additional Filter Conditions (Optional)';
        }
    }

    onCriteriaChanged();
}

async function loadAndRenderPresetRecipes() {
    var container = document.getElementById('recipe-cards-container');
    if (!container) return;

    if (!presetRecipesList || presetRecipesList.length === 0) {
        if (window.pywebview && pywebview.api && pywebview.api.get_preset_recipes) {
            try {
                presetRecipesList = await pywebview.api.get_preset_recipes();
            } catch (e) {
                console.error("Error fetching preset recipes:", e);
            }
        }
    }

    if (!presetRecipesList || presetRecipesList.length === 0) {
        container.innerHTML = '<div style="grid-column:1/-1; text-align:center; color:var(--text-muted); padding:20px;">No recipes found.</div>';
        return;
    }

    var html = '';
    presetRecipesList.forEach(function(recipe) {
        var riskBadge = '';
        if (recipe.risk_level === 'HIGH') {
            riskBadge = '<span class="badge" style="background:#ef4444; color:#fff; font-size:10px;">🔴 HIGH</span>';
        } else if (recipe.risk_level === 'LOW') {
            riskBadge = '<span class="badge" style="background:#3b82f6; color:#fff; font-size:10px;">🔵 LOW</span>';
        } else {
            riskBadge = '<span class="badge" style="background:#f59e0b; color:#fff; font-size:10px;">🟡 MEDIUM</span>';
        }

        var typeIcon = '🎚️';
        var typeName = 'Filter';
        if (recipe.rule_type === 'deviation') { typeIcon = '👯'; typeName = 'Deviation Hunter'; }
        else if (recipe.rule_type === 'conflict') { typeIcon = '🔀'; typeName = 'Mule Account'; }
        else if (recipe.rule_type === 'aggregation') { typeIcon = '📈'; typeName = 'Burst Volume'; }

        html += 
            '<div class="recipe-card">' +
                '<div>' +
                    '<div style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:6px;">' +
                        '<span style="font-size:11px; font-weight:700; color:var(--accent-primary);">' + typeIcon + ' ' + typeName + '</span>' +
                        riskBadge +
                    '</div>' +
                    '<h4 style="margin:0 0 6px 0; font-size:13px; font-weight:700; color:var(--text-primary);">' + _escHtml(recipe.name) + '</h4>' +
                    '<p style="margin:0 0 10px 0; font-size:11.5px; color:var(--text-muted); line-height:1.4;">' + _escHtml(recipe.description || '') + '</p>' +
                '</div>' +
                '<div style="display:flex; justify-content:flex-end; border-top:1px solid var(--border-color); padding-top:8px; margin-top:6px;">' +
                    '<button type="button" class="btn btn-secondary btn-sm" onclick="loadRecipeIntoDesigner(\'' + recipe.id + '\')" style="font-size:11px; font-weight:600; padding:4px 10px; color:var(--accent-primary); border-color:var(--accent-primary); cursor:pointer;">' +
                        '⚡ Load into Designer' +
                    '</button>' +
                '</div>' +
            '</div>';
    });

    container.innerHTML = html;
}

function loadRecipeIntoDesigner(recipeId) {
    var recipe = (presetRecipesList || []).find(function(r) { return String(r.id) === String(recipeId); });
    if (!recipe) return;

    var nameEl = document.getElementById('custom-rule-name');
    var riskEl = document.getElementById('custom-rule-risk');
    var descEl = document.getElementById('custom-rule-desc');
    var idEl = document.getElementById('custom-rule-id');

    if (nameEl) nameEl.value = recipe.name || '';
    if (riskEl) riskEl.value = (recipe.risk_level || 'MEDIUM').toUpperCase();
    if (descEl) descEl.value = recipe.description || '';
    if (idEl) idEl.value = '';

    var rType = recipe.rule_type || 'filter';
    selectRuleArchetype(rType);

    var cfg = recipe.archetype_config || {};
    if (rType === 'deviation') {
        var grpEl = document.getElementById('arch-dev-group-field');
        var amtEl = document.getElementById('arch-dev-amount-field');
        var sliderEl = document.getElementById('arch-dev-pct-slider');
        var valEl = document.getElementById('arch-dev-pct-val');
        if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
        if (amtEl && cfg.amount_field) amtEl.value = cfg.amount_field;
        if (sliderEl && cfg.deviation_pct !== undefined) {
            sliderEl.value = cfg.deviation_pct;
            if (valEl) valEl.textContent = cfg.deviation_pct + '%';
        }
    } else if (rType === 'conflict') {
        var grpEl = document.getElementById('arch-conf-group-field');
        var distEl = document.getElementById('arch-conf-distinct-field');
        var minEl = document.getElementById('arch-conf-min-distinct');
        if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
        if (distEl && cfg.distinct_field) distEl.value = cfg.distinct_field;
        if (minEl && cfg.min_distinct !== undefined) minEl.value = String(cfg.min_distinct);
    } else if (rType === 'aggregation') {
        var grpEl = document.getElementById('arch-agg-group-field');
        var cntEl = document.getElementById('arch-agg-min-count');
        var sumEl = document.getElementById('arch-agg-min-sum');
        if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
        if (cntEl && cfg.min_count !== undefined) cntEl.value = cfg.min_count;
        if (sumEl && cfg.min_sum !== undefined) sumEl.value = cfg.min_sum;
    }

    if (recipe.criteria && Array.isArray(recipe.criteria) && recipe.criteria.length > 0) {
        visualCriteriaRows = JSON.parse(JSON.stringify(recipe.criteria));
    } else {
        visualCriteriaRows = [];
    }
    renderVisualCriteriaRows();

    switchCustomRuleTab('designer');
    onCriteriaChanged();

    if (typeof showToast === 'function') {
        showToast('Loaded preset: ' + recipe.name, 'info');
    }

    testCustomRuleCondition();
}

function openCustomRuleModal(ruleId) {
    var modal = document.getElementById('custom-rule-modal');
    if (!modal) return;

    switchCustomRuleTab('designer');

    var titleEl = document.getElementById('custom-rule-modal-title');
    var idEl = document.getElementById('custom-rule-id');
    var nameEl = document.getElementById('custom-rule-name');
    var riskEl = document.getElementById('custom-rule-risk');
    var descEl = document.getElementById('custom-rule-desc');
    var deleteBtn = document.getElementById('custom-rule-delete-btn');
    var testStatusEl = document.getElementById('custom-rule-test-status');
    var previewBox = document.getElementById('custom-rule-preview-box');
    var matchModeEl = document.getElementById('custom-rule-match-mode');

    testStatusEl.innerHTML = '';
    previewBox.style.display = 'none';

    if (ruleId) {
        var rule = (customRulesList || []).find(function(r) { return String(r.id) === String(ruleId); });
        if (rule) {
            titleEl.textContent = '🛠️ Edit Custom Check: ' + (rule.name || rule.id);
            idEl.value = rule.id;
            nameEl.value = rule.name || '';
            riskEl.value = (rule.risk_level || 'MEDIUM').toUpperCase();
            descEl.value = rule.description || '';
            if (matchModeEl) matchModeEl.value = rule.match_mode || 'AND';
            deleteBtn.style.display = 'inline-block';

            var rType = rule.rule_type || 'filter';
            if (rType === 'python') {
                setCustomRuleEditorMode('python');
                var pyCodeEl = document.getElementById('custom-rule-python-code');
                if (pyCodeEl) pyCodeEl.value = rule.python_code || '';
            } else {
                setCustomRuleEditorMode('visual');
                selectRuleArchetype(rType);

                var cfg = rule.archetype_config || {};
                if (rType === 'deviation') {
                    var grpEl = document.getElementById('arch-dev-group-field');
                    var amtEl = document.getElementById('arch-dev-amount-field');
                    var sliderEl = document.getElementById('arch-dev-pct-slider');
                    var valEl = document.getElementById('arch-dev-pct-val');
                    if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
                    if (amtEl && cfg.amount_field) amtEl.value = cfg.amount_field;
                    if (sliderEl && cfg.deviation_pct !== undefined) {
                        sliderEl.value = cfg.deviation_pct;
                        if (valEl) valEl.textContent = cfg.deviation_pct + '%';
                    }
                } else if (rType === 'conflict') {
                    var grpEl = document.getElementById('arch-conf-group-field');
                    var distEl = document.getElementById('arch-conf-distinct-field');
                    var minEl = document.getElementById('arch-conf-min-distinct');
                    if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
                    if (distEl && cfg.distinct_field) distEl.value = cfg.distinct_field;
                    if (minEl && cfg.min_distinct !== undefined) minEl.value = String(cfg.min_distinct);
                } else if (rType === 'aggregation') {
                    var grpEl = document.getElementById('arch-agg-group-field');
                    var cntEl = document.getElementById('arch-agg-min-count');
                    var sumEl = document.getElementById('arch-agg-min-sum');
                    if (grpEl && cfg.group_field) grpEl.value = cfg.group_field;
                    if (cntEl && cfg.min_count !== undefined) cntEl.value = cfg.min_count;
                    if (sumEl && cfg.min_sum !== undefined) sumEl.value = cfg.min_sum;
                }

                if (rule.criteria && Array.isArray(rule.criteria) && rule.criteria.length > 0) {
                    visualCriteriaRows = JSON.parse(JSON.stringify(rule.criteria));
                } else if (rule.condition && rType === 'filter') {
                    visualCriteriaRows = tryParseRawSqlToCriteria(rule.condition);
                } else {
                    visualCriteriaRows = [];
                }
            }
        }
    } else {
        titleEl.textContent = '🛠️ Custom Rule Maker & Precision Audit Engine';
        idEl.value = '';
        nameEl.value = '';
        riskEl.value = 'MEDIUM';
        descEl.value = '';
        if (matchModeEl) matchModeEl.value = 'AND';
        deleteBtn.style.display = 'none';

        setCustomRuleEditorMode('visual');
        selectRuleArchetype('filter');

        _criteriaRowCounter = 1;
        visualCriteriaRows = [
            { id: 1, field: "Amount_Paid", operator: "gte", val1: "500000", val2: "" }
        ];
    }

    renderVisualCriteriaRows();
    onCriteriaChanged();
    modal.style.display = 'flex';
}

function tryParseRawSqlToCriteria(condStr) {
    var raw = (condStr || '').trim();
    if (!raw) {
        return [{ id: 1, field: "Amount_Paid", operator: "gte", val1: "1000000", val2: "" }];
    }
    if (raw.includes('dayofweek') && (raw.includes('(0, 7)') || raw.includes('7'))) {
        return [{ id: 1, field: "Date_of_Payment", operator: "is_sunday", val1: "", val2: "" }];
    }
    var mGte = raw.match(/Amount_Paid\s*>=\s*([0-9.]+)/i);
    if (mGte) {
        return [{ id: 1, field: "Amount_Paid", operator: "gte", val1: mGte[1], val2: "" }];
    }
    var mGt = raw.match(/Amount_Paid\s*>\s*([0-9.]+)/i);
    if (mGt) {
        return [{ id: 1, field: "Amount_Paid", operator: "gt", val1: mGt[1], val2: "" }];
    }
    return [{ id: 1, field: "Amount_Paid", operator: "gte", val1: "1000000", val2: "" }];
}

function addVisualCriteriaRow() {
    _criteriaRowCounter++;
    visualCriteriaRows.push({
        id: _criteriaRowCounter,
        field: "Party_Name",
        operator: "contains",
        val1: "",
        val2: ""
    });
    renderVisualCriteriaRows();
    onCriteriaChanged();
}

function removeVisualCriteriaRow(rowId) {
    if (visualCriteriaRows.length <= 1) {
        if (currentRuleArchetype === 'filter') {
            visualCriteriaRows[0].val1 = '';
            visualCriteriaRows[0].val2 = '';
        } else {
            visualCriteriaRows = [];
        }
        renderVisualCriteriaRows();
        onCriteriaChanged();
        return;
    }
    visualCriteriaRows = visualCriteriaRows.filter(function(r) { return r.id !== rowId; });
    renderVisualCriteriaRows();
    onCriteriaChanged();
}

function onCriteriaFieldChange(rowId, newFieldKey) {
    var r = visualCriteriaRows.find(function(item) { return item.id === rowId; });
    if (!r) return;
    r.field = newFieldKey;
    var fDef = getFieldDef(newFieldKey);
    var ops = OPERATORS_BY_TYPE[fDef.type] || OPERATORS_BY_TYPE.text;
    r.operator = ops[0].key;
    r.val1 = '';
    r.val2 = '';
    renderVisualCriteriaRows();
    onCriteriaChanged();
}

function onCriteriaOperatorChange(rowId, newOpKey) {
    var r = visualCriteriaRows.find(function(item) { return item.id === rowId; });
    if (!r) return;
    r.operator = newOpKey;
    renderVisualCriteriaRows();
    onCriteriaChanged();
}

function onCriteriaValChange(rowId, valIndex, val) {
    var r = visualCriteriaRows.find(function(item) { return item.id === rowId; });
    if (!r) return;
    if (valIndex === 1) r.val1 = val;
    if (valIndex === 2) r.val2 = val;
    onCriteriaChanged();
}

function renderVisualCriteriaRows() {
    var container = document.getElementById('custom-rule-criteria-container');
    if (!container) return;

    if (visualCriteriaRows.length === 0) {
        container.innerHTML = '<div style="padding:10px 12px; font-size:11.5px; color:var(--text-muted); font-style:italic; background:var(--bg-card); border-radius:6px; border:1px dashed var(--border-color); text-align:center;">No additional filter conditions configured (all records of this archetype will be included).</div>';
        return;
    }

    var html = '';
    visualCriteriaRows.forEach(function(r, idx) {
        var fDef = getFieldDef(r.field);
        var ops = OPERATORS_BY_TYPE[fDef.type] || OPERATORS_BY_TYPE.text;

        var fieldOptionsHtml = '';
        RULE_FIELDS_CONFIG.forEach(function(f) {
            var sel = (f.key === r.field) ? ' selected' : '';
            fieldOptionsHtml += '<option value="' + f.key + '"' + sel + '>' + f.label + '</option>';
        });

        var opOptionsHtml = '';
        ops.forEach(function(op) {
            var sel = (op.key === r.operator) ? ' selected' : '';
            opOptionsHtml += '<option value="' + op.key + '"' + sel + '>' + op.label + '</option>';
        });

        var isBetween = (r.operator === 'between');
        var isNoArg = ['is_sunday', 'is_march', 'is_empty', 'is_not_empty', 'is_zero'].indexOf(r.operator) !== -1;

        var valInputHtml = '';
        if (isNoArg) {
            valInputHtml = '<div style="flex:1; display:flex; align-items:center; color:var(--text-muted); font-size:11px; font-style:italic; padding:0 8px;">(No value required)</div>';
        } else if (isBetween) {
            valInputHtml =
                '<div style="flex:1; display:flex; gap:6px; align-items:center;">' +
                    '<input type="text" class="form-control" style="flex:1; font-size:12px;" placeholder="Min value" value="' + _escHtml(r.val1 || '') + '" oninput="onCriteriaValChange(' + r.id + ', 1, this.value)">' +
                    '<span style="font-size:11px; color:var(--text-muted);">to</span>' +
                    '<input type="text" class="form-control" style="flex:1; font-size:12px;" placeholder="Max value" value="' + _escHtml(r.val2 || '') + '" oninput="onCriteriaValChange(' + r.id + ', 2, this.value)">' +
                '</div>';
        } else {
            valInputHtml =
                '<div style="flex:1;">' +
                    '<input type="text" class="form-control" style="width:100%; font-size:12px;" placeholder="' + (fDef.placeholder || 'Enter value') + '" value="' + _escHtml(r.val1 || '') + '" oninput="onCriteriaValChange(' + r.id + ', 1, this.value)">' +
                '</div>';
        }

        var prefixLabel = (idx === 0) ? 'Where:' : '<span style="color:var(--accent); font-weight:700;">' + (document.getElementById('custom-rule-match-mode') ? document.getElementById('custom-rule-match-mode').value : 'AND') + '</span>';

        html +=
            '<div class="visual-criteria-row" style="display:flex; gap:10px; align-items:center; background:var(--bg-card, #1c1f26); border:1px solid var(--border-color); border-radius:8px; padding:10px 12px; box-shadow:0 2px 6px rgba(0,0,0,0.15);">' +
                '<div style="width:52px; font-size:12px; font-weight:600; color:var(--text-secondary); text-align:right;">' + prefixLabel + '</div>' +
                '<div style="width:200px;">' +
                    '<select class="form-control" style="width:100%; font-size:12px; font-weight:600;" onchange="onCriteriaFieldChange(' + r.id + ', this.value)">' +
                        fieldOptionsHtml +
                    '</select>' +
                '</div>' +
                '<div style="width:190px;">' +
                    '<select class="form-control" style="width:100%; font-size:12px;" onchange="onCriteriaOperatorChange(' + r.id + ', this.value)">' +
                        opOptionsHtml +
                    '</select>' +
                '</div>' +
                valInputHtml +
                '<button type="button" class="btn btn-secondary btn-sm" onclick="removeVisualCriteriaRow(' + r.id + ')" title="Remove this condition" style="padding:4px 8px; color:#f87171; border-color:rgba(239,68,68,0.3); cursor:pointer;">' +
                    '🗑️' +
                '</button>' +
            '</div>';
    });

    container.innerHTML = html;
}

function compileVisualCriteriaToSQL() {
    var matchModeEl = document.getElementById('custom-rule-match-mode');
    var matchMode = matchModeEl ? matchModeEl.value : 'AND';

    var sqlParts = [];
    var summaryParts = [];

    visualCriteriaRows.forEach(function(r) {
        var fDef = getFieldDef(r.field);
        var fName = '"' + r.field + '"';
        var op = r.operator;
        var v1 = (r.val1 || '').trim();
        var v2 = (r.val2 || '').trim();

        var sql = '';
        var sumText = '';

        if (op === 'is_sunday') {
            sql = 'dayofweek(COALESCE(TRY_STRPTIME(' + fName + ', \'%d/%m/%Y\'), TRY_STRPTIME(' + fName + ', \'%d-%m-%Y\'), TRY_CAST(' + fName + ' AS DATE))) IN (0, 7)';
            sumText = fDef.label + ' falls on Sunday/Weekend';
        } else if (op === 'is_march') {
            sql = 'month(COALESCE(TRY_STRPTIME(' + fName + ', \'%d/%m/%Y\'), TRY_STRPTIME(' + fName + ', \'%d-%m-%Y\'), TRY_CAST(' + fName + ' AS DATE))) = 3';
            sumText = fDef.label + ' falls in March';
        } else if (op === 'is_empty') {
            sql = '(' + fName + ' IS NULL OR TRIM(CAST(' + fName + ' AS VARCHAR)) = \'\')';
            sumText = fDef.label + ' is missing / empty';
        } else if (op === 'is_not_empty') {
            sql = '(' + fName + ' IS NOT NULL AND TRIM(CAST(' + fName + ' AS VARCHAR)) != \'\')';
            sumText = fDef.label + ' has a valid value';
        } else if (op === 'is_zero') {
            sql = '(' + fName + ' = 0 OR ' + fName + ' IS NULL)';
            sumText = fDef.label + ' = 0';
        } else if (op === 'between') {
            var n1 = parseFloat(v1);
            var n2 = parseFloat(v2);
            if (!isNaN(n1) && !isNaN(n2)) {
                sql = '(' + fName + ' >= ' + n1 + ' AND ' + fName + ' <= ' + n2 + ')';
                sumText = fDef.label + ' between ₹' + n1.toLocaleString('en-IN') + ' and ₹' + n2.toLocaleString('en-IN');
            }
        } else if (v1) {
            var escVal = v1.replace(/'/g, "''");
            var numVal = parseFloat(v1.replace(/,/g, ''));

            if (op === 'gte' && !isNaN(numVal)) {
                sql = fName + ' >= ' + numVal;
                sumText = fDef.label + ' >= ₹' + numVal.toLocaleString('en-IN');
            } else if (op === 'lte' && !isNaN(numVal)) {
                sql = fName + ' <= ' + numVal;
                sumText = fDef.label + ' <= ₹' + numVal.toLocaleString('en-IN');
            } else if (op === 'gt' && !isNaN(numVal)) {
                sql = fName + ' > ' + numVal;
                sumText = fDef.label + ' > ₹' + numVal.toLocaleString('en-IN');
            } else if (op === 'lt' && !isNaN(numVal)) {
                sql = fName + ' < ' + numVal;
                sumText = fDef.label + ' < ₹' + numVal.toLocaleString('en-IN');
            } else if (op === 'equals') {
                if (fDef.type === 'number' && !isNaN(numVal)) {
                    sql = fName + ' = ' + numVal;
                    sumText = fDef.label + ' = ' + numVal;
                } else {
                    sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) = \'' + escVal.toUpperCase() + '\'';
                    sumText = fDef.label + ' equals "' + v1 + '"';
                }
            } else if (op === 'not_equals') {
                if (fDef.type === 'number' && !isNaN(numVal)) {
                    sql = fName + ' != ' + numVal;
                    sumText = fDef.label + ' != ' + numVal;
                } else {
                    sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) != \'' + escVal.toUpperCase() + '\'';
                    sumText = fDef.label + ' does not equal "' + v1 + '"';
                }
            } else if (op === 'contains') {
                sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) LIKE \'%' + escVal.toUpperCase() + '%\'';
                sumText = fDef.label + ' contains "' + v1 + '"';
            } else if (op === 'not_contains') {
                sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) NOT LIKE \'%' + escVal.toUpperCase() + '%\'';
                sumText = fDef.label + ' does not contain "' + v1 + '"';
            } else if (op === 'starts_with') {
                sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) LIKE \'' + escVal.toUpperCase() + '%\'';
                sumText = fDef.label + ' starts with "' + v1 + '"';
            } else if (op === 'ends_with') {
                sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) LIKE \'%' + escVal.toUpperCase() + '\'';
                sumText = fDef.label + ' ends with "' + v1 + '"';
            } else if (op === 'after') {
                sql = 'COALESCE(TRY_STRPTIME(' + fName + ', \'%d/%m/%Y\'), TRY_STRPTIME(' + fName + ', \'%d-%m-%Y\'), TRY_CAST(' + fName + ' AS DATE)) >= TRY_STRPTIME(\'' + escVal + '\', \'%d/%m/%Y\')';
                sumText = fDef.label + ' on or after ' + v1;
            } else if (op === 'before') {
                sql = 'COALESCE(TRY_STRPTIME(' + fName + ', \'%d/%m/%Y\'), TRY_STRPTIME(' + fName + ', \'%d-%m-%Y\'), TRY_CAST(' + fName + ' AS DATE)) <= TRY_STRPTIME(\'' + escVal + '\', \'%d/%m/%Y\')';
                sumText = fDef.label + ' on or before ' + v1;
            } else {
                sql = 'UPPER(CAST(' + fName + ' AS VARCHAR)) LIKE \'%' + escVal.toUpperCase() + '%\'';
                sumText = fDef.label + ' matches "' + v1 + '"';
            }
        }

        if (sql) {
            sqlParts.push(sql);
            summaryParts.push(sumText);
        }
    });

    var finalSql = sqlParts.length > 1 ? ('(' + sqlParts.join(') ' + matchMode + ' (') + ')') : (sqlParts[0] || '');
    var finalSummary = summaryParts.length > 0 ? summaryParts.join(' ' + matchMode + ' ') : '';

    return { sql: finalSql, summary: finalSummary };
}

function compileRulePayload() {
    var idEl = document.getElementById('custom-rule-id');
    var nameEl = document.getElementById('custom-rule-name');
    var riskEl = document.getElementById('custom-rule-risk');
    var descEl = document.getElementById('custom-rule-desc');
    var matchModeEl = document.getElementById('custom-rule-match-mode');

    var name = (nameEl ? nameEl.value : '').trim();
    var risk = riskEl ? riskEl.value : 'MEDIUM';
    var desc = descEl ? descEl.value.trim() : '';
    var ruleId = idEl ? idEl.value.trim() : '';
    var matchMode = matchModeEl ? matchModeEl.value : 'AND';

    if (customRuleEditorMode === 'python' || currentRuleArchetype === 'python') {
        var pyCodeEl = document.getElementById('custom-rule-python-code');
        var pyCode = pyCodeEl ? pyCodeEl.value : '';
        var pyPayload = {
            name: name,
            risk_level: risk,
            description: desc,
            rule_type: 'python',
            python_code: pyCode,
            enabled: true
        };
        if (ruleId) pyPayload.id = ruleId;
        return pyPayload;
    }

    var compiledCriteria = compileVisualCriteriaToSQL();
    var condition = compiledCriteria.sql;
    if (condition === '1=1') condition = '';

    var archConfig = {};
    if (currentRuleArchetype === 'deviation') {
        var grpEl = document.getElementById('arch-dev-group-field');
        var amtEl = document.getElementById('arch-dev-amount-field');
        var sliderEl = document.getElementById('arch-dev-pct-slider');
        archConfig = {
            group_field: grpEl ? grpEl.value : 'Account_Number',
            amount_field: amtEl ? amtEl.value : 'Amount_Paid',
            deviation_pct: sliderEl ? parseFloat(sliderEl.value) : 1.0
        };
    } else if (currentRuleArchetype === 'conflict') {
        var grpEl = document.getElementById('arch-conf-group-field');
        var distEl = document.getElementById('arch-conf-distinct-field');
        var minEl = document.getElementById('arch-conf-min-distinct');
        archConfig = {
            group_field: grpEl ? grpEl.value : 'Account_Number',
            distinct_field: distEl ? distEl.value : 'Party_Name',
            min_distinct: minEl ? parseInt(minEl.value) : 2
        };
    } else if (currentRuleArchetype === 'aggregation') {
        var grpEl = document.getElementById('arch-agg-group-field');
        var cntEl = document.getElementById('arch-agg-min-count');
        var sumEl = document.getElementById('arch-agg-min-sum');
        archConfig = {
            group_field: grpEl ? grpEl.value : 'Account_Number',
            amount_field: 'Amount_Paid',
            min_count: cntEl ? parseInt(cntEl.value) : 2,
            min_sum: sumEl ? parseFloat(sumEl.value) : 0
        };
    }

    var payload = {
        name: name,
        risk_level: risk,
        description: desc,
        rule_type: currentRuleArchetype,
        archetype_config: archConfig,
        condition: condition,
        criteria: visualCriteriaRows,
        match_mode: matchMode,
        enabled: true
    };
    if (ruleId) {
        payload.id = ruleId;
    }
    return payload;
}

function onCriteriaChanged() {
    var compiled = compileVisualCriteriaToSQL();
    var condEl = document.getElementById('custom-rule-condition');
    var sumEl = document.getElementById('custom-rule-active-summary');

    var baseSum = '';
    if (currentRuleArchetype === 'deviation') {
        var sliderEl = document.getElementById('arch-dev-pct-slider');
        var dev = sliderEl ? sliderEl.value : '1.0';
        baseSum = '👯 Near-Duplicates within ' + dev + '% deviation';
    } else if (currentRuleArchetype === 'conflict') {
        var minEl = document.getElementById('arch-conf-min-distinct');
        var minD = minEl ? minEl.value : '2';
        baseSum = '🔀 Conduit / Mule: ≥ ' + minD + ' distinct names per account';
    } else if (currentRuleArchetype === 'aggregation') {
        var cntEl = document.getElementById('arch-agg-min-count');
        var cnt = cntEl ? cntEl.value : '2';
        baseSum = '📈 Burst: ≥ ' + cnt + ' transactions per account';
    } else {
        baseSum = compiled.summary ? compiled.summary : 'No conditions defined';
    }

    if (currentRuleArchetype !== 'filter' && compiled.summary) {
        baseSum += ' (Filtered by: ' + compiled.summary + ')';
    }

    if (condEl) {
        condEl.value = compiled.sql;
    }
    if (sumEl) {
        sumEl.textContent = 'Preview: ' + baseSum;
    }
}

function closeCustomRuleModal() {
    var modal = document.getElementById('custom-rule-modal');
    if (modal) modal.style.display = 'none';
}

async function testCustomRuleCondition() {
    var payload = compileRulePayload();
    var statusEl = document.getElementById('custom-rule-test-status');
    var previewBox = document.getElementById('custom-rule-preview-box');
    var summaryEl = document.getElementById('custom-rule-preview-summary');
    var tableEl = document.getElementById('custom-rule-preview-table');

    if (payload.rule_type === 'python') {
        if (!payload.python_code || !payload.python_code.trim()) {
            statusEl.innerHTML = '<span style="color:var(--danger, #ef4444)">⚠ Please write or insert a Python script for this rule.</span>';
            return;
        }
    } else if (payload.rule_type === 'filter' && (!payload.condition || payload.condition === '1=1')) {
        statusEl.innerHTML = '<span style="color:var(--danger, #ef4444)">⚠ Please configure at least one condition for filter archetype.</span>';
        return;
    }

    statusEl.innerHTML = '<span style="color:var(--text-secondary, #aaa)">⏳ Simulating audit check against dataset...</span>';
    previewBox.style.display = 'none';

    try {
        if (!window.pywebview || !pywebview.api || !pywebview.api.test_custom_rule) {
            statusEl.innerHTML = '<span style="color:var(--danger, #ef4444)">Backend API unavailable</span>';
            return;
        }

        var res = await pywebview.api.test_custom_rule(payload);
        if (res.error) {
            statusEl.innerHTML = '<span style="color:var(--danger, #ef4444)">❌ Syntax / Evaluation Error: ' + _escHtml(res.error) + '</span>';
            return;
        }

        var count = res.total_count || 0;
        var amount = res.total_amount || 0;
        statusEl.innerHTML = '<span style="color:var(--success, #10b981)">✔ Valid! Found <b>' + count.toLocaleString() + '</b> matching rows (₹ ' + amount.toLocaleString('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2}) + ')</span>';

        if (res.sample_rows && res.sample_rows.length > 0) {
            summaryEl.textContent = 'Sample Preview of Matching Records (' + res.sample_rows.length + ' rows):';
            var cols = res.columns || Object.keys(res.sample_rows[0]);
            var tHtml = '<table style="width:100%; border-collapse:collapse; border:1px solid var(--border-color, #444);">';
            tHtml += '<tr style="background:var(--bg-secondary, #222); text-align:left;">';
            cols.forEach(function(c) {
                tHtml += '<th style="padding:5px 8px; border:1px solid var(--border-color, #444); font-size:11px;">' + _escHtml(c) + '</th>';
            });
            tHtml += '</tr>';
            res.sample_rows.forEach(function(row) {
                tHtml += '<tr>';
                cols.forEach(function(c) {
                    var val = row[c] !== undefined && row[c] !== null ? row[c] : '';
                    tHtml += '<td style="padding:4px 8px; border:1px solid var(--border-color, #444); white-space:nowrap; font-size:11px;">' + _escHtml(String(val)) + '</td>';
                });
                tHtml += '</tr>';
            });
            tHtml += '</table>';
            tableEl.innerHTML = tHtml;
            previewBox.style.display = 'block';
        } else {
            summaryEl.textContent = 'Zero matching records found in dataset for this criteria.';
            tableEl.innerHTML = '';
            previewBox.style.display = 'block';
        }
    } catch(err) {
        statusEl.innerHTML = '<span style="color:var(--danger, #ef4444)">❌ Execution Error: ' + _escHtml(String(err)) + '</span>';
    }
}

async function saveCustomRuleFromModal() {
    var payload = compileRulePayload();
    var nameEl = document.getElementById('custom-rule-name');

    if (!payload.name) {
        showToast('Please enter a Check Name / Rule Title.', 'warning');
        if (nameEl) nameEl.focus();
        return;
    }

    if (payload.rule_type === 'python') {
        if (!payload.python_code || !payload.python_code.trim()) {
            showToast('Please write or insert a Python script for this check.', 'warning');
            return;
        }
    } else if (payload.rule_type === 'filter' && (!payload.condition || payload.condition === '1=1')) {
        showToast('Please configure at least one condition criteria.', 'warning');
        return;
    }

    try {
        var res = await pywebview.api.save_custom_rule(payload);
        if (res.error) {
            showToast('Failed to save custom rule: ' + res.error, 'error');
            return;
        }

        var savedRule = res.rule || payload;
        FLAG_NAMES[savedRule.id] = savedRule.name;
        delete analysisResults[savedRule.id];

        closeCustomRuleModal();
        await loadCustomRules();
        if (typeof showToast === 'function') {
            showToast('Custom check saved successfully', 'success');
        }

        loadFlag(savedRule.id);
    } catch(e) {
        showToast('Error saving custom rule: ' + e, 'error');
    }
}

async function deleteActiveCustomRule() {
    var idEl = document.getElementById('custom-rule-id');
    var ruleId = idEl ? idEl.value.trim() : '';
    if (!ruleId) return;

    if (!(await showConfirmDialog('Delete Custom Check', 'Are you sure you want to delete this custom check?', 'Delete', '#dc2626'))) {
        return;
    }

    try {
        var res = await pywebview.api.delete_custom_rule(ruleId);
        if (res && res.error) {
            showToast('Error deleting custom rule: ' + res.error, 'error');
            return;
        }

        delete FLAG_NAMES[ruleId];
        delete analysisResults[ruleId];

        closeCustomRuleModal();
        await loadCustomRules();
        if (typeof showToast === 'function') {
            showToast('Custom check deleted', 'info');
        }

        if (String(currentFlag) === String(ruleId)) {
            loadFlag(1);
        }
    } catch(e) {
        showToast('Error deleting custom rule: ' + e, 'error');
    }
}

var isShowingPolDashboard = false;

function setActiveFlag(flagNum) {
    document.querySelectorAll('#flag-sidebar .flag-item').forEach(function(el) {
        el.classList.remove('active');
    });
    var el = document.getElementById('flag-item-' + flagNum);
    if (el) el.classList.add('active');

    var dBtn = document.getElementById('pol-nav-dashboard-btn');
    if (dBtn) {
        if (flagNum === 99 || String(flagNum) === '99') {
            dBtn.style.borderColor = '#2563eb';
            dBtn.style.background = 'rgba(37,99,235,0.18)';
        } else {
            dBtn.style.borderColor = 'rgba(37,99,235,0.3)';
            dBtn.style.background = 'rgba(37,99,235,0.06)';
        }
    }

    var rBtn = document.getElementById('pol-nav-radar-btn');
    if (rBtn) {
        if (flagNum === 'radar' || flagNum === 98 || String(flagNum) === '98') {
            rBtn.style.borderColor = '#ef4444';
            rBtn.style.background = 'rgba(239,68,68,0.22)';
        } else {
            rBtn.style.borderColor = 'rgba(239,68,68,0.35)';
            rBtn.style.background = 'rgba(239,68,68,0.08)';
        }
    }
}

function loadDashboard() {
    renderPolDashboard();
}

function renderExecutiveChartsView() {
    isShowingPolDashboard = false;
    if (typeof renderDashboard === 'function') {
        renderDashboard();
    }
}

// ── Flag Card Amount Helper ──────────────────────────────────────────
function _formatFlagCardAmount(cached) {
    if (!cached) return null;
    var amt = null;
    if (cached.stats) {
        if (cached.stats.total_amount !== undefined && cached.stats.total_amount !== null) {
            amt = Number(cached.stats.total_amount);
        } else if (cached.stats.total_flagged_amount !== undefined && cached.stats.total_flagged_amount !== null) {
            amt = Number(cached.stats.total_flagged_amount);
        }
    }
    if (amt === null || isNaN(amt) || amt === 0) {
        if (cached.total_flagged_amount !== undefined && cached.total_flagged_amount !== null) {
            amt = Number(cached.total_flagged_amount);
        } else if (cached.total_amount !== undefined && cached.total_amount !== null) {
            amt = Number(cached.total_amount);
        }
    }
    if (amt === null || isNaN(amt) || amt <= 0) {
        return null;
    }

    var fullAmtStr = "₹ " + amt.toLocaleString("en-IN", { maximumFractionDigits: 0 });
    var compactStr = "";
    if (typeof formatIndianCurrency === "function") {
        compactStr = formatIndianCurrency(amt);
    } else {
        if (amt >= 10000000) {
            compactStr = "₹" + (amt / 10000000).toFixed(2) + " Cr";
        } else if (amt >= 100000) {
            compactStr = "₹" + (amt / 100000).toFixed(2) + " L";
        } else {
            compactStr = fullAmtStr;
        }
    }
    return {
        compact: compactStr,
        full: fullAmtStr,
        val: amt
    };
}

// ── Batch Export All Red Flags (ZIP) ──────────────────────────────────
async function exportAllRedFlagReportsZip() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.export_all_red_flags_zip) {
        if (typeof showToast === 'function') showToast('Batch export is only available in desktop application mode.', 'error');
        return;
    }
    showBatchExportOptionsModal();
}

function showBatchExportOptionsModal() {
    var existing = document.getElementById('batch-export-modal');
    if (existing) existing.remove();

    var modal = document.createElement('div');
    modal.id = 'batch-export-modal';
    modal.className = 'custom-modal-overlay';
    modal.style.cssText = 'position:fixed !important; inset:0 !important; top:0 !important; left:0 !important; width:100vw !important; height:100vh !important; background:rgba(0,0,0,0.75) !important; z-index:999999 !important; display:flex !important; align-items:center !important; justify-content:center !important; backdrop-filter:blur(4px);';
    modal.innerHTML = `
        <div class="custom-modal large-export-modal-box" style="max-width: 620px;">
            <div class="large-export-header">
                <div class="large-export-icon-badge" style="background: rgba(56, 189, 248, 0.15); color: #38bdf8;">📦</div>
                <div>
                    <h3 class="large-export-title">Batch Export Audit Reports &amp; Dossier</h3>
                    <div class="large-export-subtitle">Comprehensive Audit Dossier &bull; Executive Manifest &bull; Multi-Core Safe</div>
                </div>
            </div>

            <div class="large-export-body">
                <p class="large-export-desc">
                    Compile all triggered audit check reports and executive manifest into your chosen format. Select your preferred export mode:
                </p>

                <div class="large-export-options">
                    <div class="large-export-card" id="batch-opt-dossier">
                        <div class="large-export-card-icon">📊</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Executive Audit Dossier (.xlsx in ZIP)
                                <span class="large-export-badge-rec">Fastest &bull; ~20 Seconds</span>
                            </div>
                            <div class="large-export-card-desc">
                                Individual styled Excel workbooks per check with <strong>Summary View</strong> (100% of all flagged findings) + <strong>Detail Evidence</strong> (capped to top 25k records) + Executive Manifest. Opens in 1 second, lightweight, and uses &lt; 100 MB RAM.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="batch-opt-csv">
                        <div class="large-export-card-icon">📄</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                High-Speed Raw CSV Archive (.zip)
                                <span class="large-export-badge-db" style="background:#0284c7;color:#fff;">100% Records &bull; ~1 Min</span>
                            </div>
                            <div class="large-export-card-desc">
                                Direct SQLite streamed CSVs (Summary + Detail) for each check with <strong>zero row truncation</strong> (all 10M+ records!). Extremely low RAM (&lt; 30 MB) and CPU friendly for Intel i3.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="batch-opt-summary-only">
                        <div class="large-export-card-icon">📋</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Standalone Executive Summary Dossier (.xlsx)
                                <span class="large-export-badge-rec" style="background:rgba(34,197,94,0.15);color:#22c55e;">Single File &bull; ~1 Sec</span>
                            </div>
                            <div class="large-export-card-desc">
                                Master audit manifest table summarizing total financial exposure, case volume, risk ratings, and voucher stats across all audit checks in one clean Excel file.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="batch-opt-excel-full">
                        <div class="large-export-card-icon">📑</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Complete Excel Workbook (.xlsx in ZIP)
                                <span class="large-export-badge-db">Full Detail &bull; Split Sheets</span>
                            </div>
                            <div class="large-export-card-desc">
                                Full detail partitioned across Excel sheets (up to 1,000,000 rows per tab). Note: Large multi-million row checks may take several minutes to generate and load in Microsoft Excel.
                            </div>
                        </div>
                    </div>
                </div>

                <div style="margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border-color, #334155); display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;">
                    <label style="display: flex; align-items: center; gap: 8px; font-size: 0.85rem; color: var(--text-secondary, #cbd5e1); cursor: pointer; user-select: none;">
                        <input type="checkbox" id="batch-chk-only-flagged" checked style="accent-color: var(--accent, #38bdf8); width: 16px; height: 16px;">
                        <span>Only export checks with flagged findings</span>
                    </label>
                </div>
                ${typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('modal') : ''}
            </div>

            <div class="large-export-footer" style="margin-top: 16px;">
                <button class="btn btn-secondary" id="batch-export-cancel">Cancel</button>
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    document.getElementById('batch-export-cancel').onclick = function() {
        modal.remove();
    };

    modal.onclick = function(e) {
        if (e.target === modal) modal.remove();
    };

    document.getElementById('batch-opt-dossier').onclick = function() {
        var onlyFlagged = document.getElementById('batch-chk-only-flagged').checked;
        modal.remove();
        executeBatchZipExport('excel', 25000, onlyFlagged);
    };

    document.getElementById('batch-opt-csv').onclick = function() {
        var onlyFlagged = document.getElementById('batch-chk-only-flagged').checked;
        modal.remove();
        executeBatchZipExport('csv', 0, onlyFlagged);
    };

    var optSum = document.getElementById('batch-opt-summary-only');
    if (optSum) {
        optSum.onclick = function() {
            modal.remove();
            exportExecutiveSummaryWorkbook();
        };
    }

    document.getElementById('batch-opt-excel-full').onclick = function() {
        var onlyFlagged = document.getElementById('batch-chk-only-flagged').checked;
        modal.remove();
        executeBatchZipExport('excel_full', 0, onlyFlagged);
    };
}

async function exportExecutiveSummaryWorkbook() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.export_executive_summary) {
        if (typeof showToast === 'function') showToast('Export is only available in desktop application mode.', 'error');
        return;
    }
    try {
        if (typeof showExportSpinner === 'function') showExportSpinner('Generating Executive Audit Summary (.xlsx)…');
        var res = await pywebview.api.export_executive_summary();
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (res && res.success) {
            var filename = res.path ? res.path.split('\\').pop().split('/').pop() : 'Audit_Executive_Summary.xlsx';
            if (typeof showExportDoneDialog === 'function') {
                showExportDoneDialog(filename, res.path, 'Executive Audit Dossier Summary (' + res.count + ' checks)');
            }
            if (typeof showToast === 'function') showToast('Executive summary exported successfully!', 'success');
        } else if (res && !res.cancelled) {
            if (typeof showToast === 'function') showToast('Export notice: ' + (res.error || 'No records exported'), 'warning');
        }
    } catch (e) {
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (typeof showToast === 'function') showToast('Export error: ' + e, 'error');
    }
}
window.exportExecutiveSummaryWorkbook = exportExecutiveSummaryWorkbook;

async function executeBatchZipExport(format, detailCap, onlyFlagged, checksList) {
    var btn = document.getElementById('btn-export-all-zip');
    try {
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Preparing Export...';
        }
        var spinnerMsg = format === 'csv' ? 'Streaming High-Speed CSV Archive ZIP…' : 'Preparing Red Flag Reports ZIP archive…';
        if (typeof showExportSpinner === 'function') {
            showExportSpinner(spinnerMsg);
        }

        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_all_red_flags_zip(null, onlyFlagged, checksList || null, format, detailCap, maskFlag);
        if (res && res.cancelled) {
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '📦 Export All Reports (ZIP)';
            }
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
            return;
        }
        if (res && res.error) {
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '📦 Export All Reports (ZIP)';
            }
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
            if (typeof showToast === 'function') showToast('Batch export error: ' + res.error, 'error');
            return;
        }

        if (typeof showToast === 'function') {
            showToast('Generating batch red-flag reports ZIP archive in background...', 'info');
        }
    } catch (e) {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '📦 Export All Reports (ZIP)';
        }
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (typeof showToast === 'function') showToast('Error starting batch export: ' + e, 'error');
    }
}

function onExportAllProgress(data) {
    var btn = document.getElementById('btn-export-all-zip');
    if (btn && data) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Exporting (' + data.current + '/' + data.total + ')...';
    }
    if (typeof showExportSpinner === 'function' && data) {
        var cur = data.current || 1;
        var tot = data.total || 1;
        var pct = data.percent !== undefined ? data.percent : Math.round((cur / tot) * 100);
        var flagLabel = data.flag ? (' · ' + data.flag) : '';
        showExportSpinner('Exporting Red Flags ZIP (' + cur + '/' + tot + ' · ' + pct + '%)' + flagLabel + '…');
    }
}

function onExportAllComplete(data) {
    if (typeof hideExportSpinner === 'function') {
        hideExportSpinner();
    }
    var btn = document.getElementById('btn-export-all-zip');
    if (btn) {
        btn.disabled = false;
        btn.innerHTML = '📦 Export All Reports (ZIP)';
    }

    var filepath = (data && data.path) ? data.path : '';
    var filename = filepath.split('\\').pop().split('/').pop() || 'Audit_Red_Flags_Export.zip';
    var count = (data && data.files_count !== undefined) ? data.files_count : 0;
    var totalCases = (data && data.total_cases) ? Number(data.total_cases) : 0;
    var totalAmt = (data && data.total_amount) ? Number(data.total_amount) : 0;

    var amtFmt = totalAmt > 0 ? (typeof formatIndianCurrency === 'function' ? formatIndianCurrency(totalAmt) : ('₹ ' + totalAmt.toLocaleString('en-IN'))) : '';
    var format = (data && data.format) ? data.format : 'excel';
    var formatLabel = format === 'csv' ? 'CSV Archive' : 'Excel Dossier';
    var descLabel = 'Red Flags ZIP (' + count + ' reports in ' + formatLabel + ', ' + totalCases.toLocaleString('en-IN') + ' cases' + (amtFmt ? ', ' + amtFmt : '') + ')';

    if (typeof showExportDoneDialog === 'function') {
        showExportDoneDialog(filename, filepath, descLabel);
    }
    if (typeof showToast === 'function') {
        showToast('All red-flag audit reports exported successfully in ' + formatLabel + '!', 'success');
    }
}

function onExportAllError(errMsg) {
    if (typeof hideExportSpinner === 'function') {
        hideExportSpinner();
    }
    var btn = document.getElementById('btn-export-all-zip');
    if (btn) {
        btn.disabled = false;
        btn.innerHTML = '📦 Export All Reports (ZIP)';
    }
    if (typeof showToast === 'function') {
        showToast('Batch export error: ' + errMsg, 'error');
    }
}

async function renderPolDashboard() {
    isShowingPolDashboard = true;
    currentFlag = 99;
    if (typeof closeInspector === 'function') closeInspector();

    setActiveFlag(99);

    if (window.pywebview && pywebview.api && pywebview.api.save_session_state) {
        pywebview.api.save_session_state({ "last_active_flag": 99 });
    }

    var content = document.getElementById('flag-content');
    if (!content) return;

    content.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-secondary);">⏳ Loading Red Flag Dashboard metrics...</div>';

    try {
        var dashData = null;
        if (window.pywebview && pywebview.api && pywebview.api.get_dashboard_data) {
            dashData = await pywebview.api.get_dashboard_data();
        }
        if (!dashData) dashData = {};

        var kpis = dashData.kpis || {};
        var rawTotalAmount = (kpis.total_amount !== undefined && kpis.total_amount !== null) ? Number(kpis.total_amount) : 0;
        var totalAmountFmt = kpis.total_amount_formatted || (rawTotalAmount ? ('₹' + rawTotalAmount.toLocaleString('en-IN')) : '—');
        var totalTransFmt = (kpis.total_transactions || (mergeResult ? mergeResult.total_rows : 0) || 0).toLocaleString('en-IN');
        var uniqueAccountsFmt = (kpis.unique_accounts || 0).toLocaleString('en-IN');
        var uniqueDdosFmt = (kpis.unique_ddos || 0).toLocaleString('en-IN');

        // Compact notation for large currency values (>= 1 Cr or >= 1 Lakh)
        var compactAmt = '';
        if (rawTotalAmount >= 10000000) {
            compactAmt = '₹' + (rawTotalAmount / 10000000).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' Cr';
        } else if (rawTotalAmount >= 100000) {
            compactAmt = '₹' + (rawTotalAmount / 100000).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' L';
        }

        function _kpiFontSize(valStr) {
            if (!valStr) return '1.55rem';
            var len = String(valStr).length;
            if (len >= 22) return '1.02rem';
            if (len >= 18) return '1.14rem';
            if (len >= 15) return '1.24rem';
            if (len >= 12) return '1.38rem';
            return '1.55rem';
        }

        // Calculate Flagged anomalies
        var totalFlaggedCases = 0;
        var totalFlaggedAmt = 0;
        var checksWithFlags = 0;
        var totalChecksRun = 0;
        Object.keys(analysisResults).forEach(function(k) {
            var r = analysisResults[k];
            if (r && !r.error) {
                totalChecksRun++;
                var count = (r.total_flagged_rows !== undefined ? r.total_flagged_rows : (r.flagged ? r.flagged.length : 0));
                totalFlaggedCases += count;
                if (count > 0) checksWithFlags++;
                var aInfo = _formatFlagCardAmount(r);
                if (aInfo && aInfo.val) {
                    totalFlaggedAmt += aInfo.val;
                }
            }
        });

        var html = 
            '<div style="padding:20px 24px; overflow-y:auto; flex:1; display:flex; flex-direction:column; gap:20px;">' +
                '<!-- Header -->' +
                '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">' +
                    '<div>' +
                        '<h2 style="margin:0; font-size:1.4rem; font-weight:800; letter-spacing:-0.5px;">📊 POL Payment Audit &amp; Red Flag Dashboard</h2>' +
                        '<p style="margin:4px 0 0 0; color:var(--text-secondary); font-size:0.85rem;">High-level expenditure audit findings, payment anomaly indicators, and check summary</p>' +
                    '</div>' +
                    '<div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">' +
                        (typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('pill') : '') +
                        '<button class="btn btn-secondary btn-sm" id="btn-export-dossier" onclick="exportExecutiveSummaryWorkbook()" title="Instant 1-Click Export of the Executive Audit Dossier Summary (.xlsx)" style="border-color:rgba(56,189,248,0.5); color:#38bdf8; font-weight:600;">📑 Audit Dossier (.xlsx)</button>' +
                        '<button class="btn btn-secondary btn-sm" id="btn-export-all-zip" onclick="exportAllRedFlagReportsZip()" title="Export all flagged audit reports, executive dossier, and CSV archives at once into a zipped archive" style="border-color:rgba(148,163,184,0.4); color:var(--text-secondary); font-weight:600;">📦 Export All Reports (ZIP)</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderExecutiveChartsView()">📈 View Analytics Charts</button>' +
                        '<button class="btn btn-primary btn-sm" onclick="runAllChecks()" style="font-weight:600;">⚡ Run All Checks</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderPolDashboard()">⟳ Refresh</button>' +
                    '</div>' +
                '</div>' +

                '<!-- Top Executive KPI Cards -->' +
                '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:14px;">' +
                    '<div class="pol-dash-kpi" title="Total Disbursed: ' + totalAmountFmt + (compactAmt ? ' (' + compactAmt + ')' : '') + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">TOTAL DISBURSED</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(totalAmountFmt) + '; font-weight:800; color:var(--text-primary); letter-spacing:-0.3px;">' + totalAmountFmt + '</span>' +
                        (compactAmt ? '<span style="font-size:0.72rem; color:var(--accent); font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-top:-2px;">≈ ' + compactAmt + '</span>' : '') +
                    '</div>' +
                    '<div class="pol-dash-kpi" title="Total Transactions: ' + totalTransFmt + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">TOTAL TRANSACTIONS</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(totalTransFmt) + '; font-weight:800; color:var(--accent);">' + totalTransFmt + '</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" title="Unique Beneficiary Accounts: ' + uniqueAccountsFmt + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">UNIQUE BENEFICIARY ACCOUNTS</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(uniqueAccountsFmt) + '; font-weight:800; color:#8b5cf6;">' + uniqueAccountsFmt + '</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" title="DDO Sources Analysed: ' + uniqueDdosFmt + '">' +
                        '<span style="font-size:0.72rem; color:var(--text-muted); font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">DDO SOURCES ANALYSED</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(uniqueDdosFmt) + '; font-weight:800; color:#06b6d4;">' + uniqueDdosFmt + '</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" style="border-color:rgba(239,68,68,0.3); background:rgba(239,68,68,0.05);" title="Total Flagged Cases: ' + totalFlaggedCases.toLocaleString('en-IN') + (totalFlaggedAmt > 0 ? ' (Total Exposure: ₹ ' + totalFlaggedAmt.toLocaleString('en-IN') + ')' : '') + '">' +
                        '<span style="font-size:0.72rem; color:#ef4444; font-weight:600; letter-spacing:0.5px; text-transform:uppercase;">TOTAL FLAGGED CASES</span>' +
                        '<span class="kpi-num" style="font-size:' + _kpiFontSize(totalFlaggedCases.toLocaleString('en-IN')) + '; font-weight:800; color:#ef4444;">' + totalFlaggedCases.toLocaleString('en-IN') + '</span>' +
                        (totalFlaggedAmt > 0 ? '<span style="font-size:0.72rem; color:#ef4444; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-top:-2px;">≈ ' + (typeof formatIndianCurrency === 'function' ? formatIndianCurrency(totalFlaggedAmt) : ('₹' + (totalFlaggedAmt/10000000).toFixed(2) + ' Cr')) + '</span>' : '') +
                    '</div>' +
                '</div>';

        // Render Red Flag Categories & Cards
        FLAG_CATEGORIES.forEach(function(cat) {
            // Only show enabled flags on dashboard cards
            var flagList = (cat.flags || []).filter(function(f) {
                return f !== 99 && String(f) !== '99' && isAuditCheckEnabled(f);
            });
            if (flagList.length === 0) return;

            var catIcon = '📋';
            if (cat.title.indexOf('Vendor') !== -1) catIcon = '🏢';
            else if (cat.title.indexOf('Salary') !== -1) catIcon = '👥';
            else if (cat.title.indexOf('VLC') !== -1) catIcon = '🔗';

            html += 
                '<div style="margin-top:10px;">' +
                    '<h3 style="font-size:1.05rem; font-weight:700; margin-bottom:12px; color:var(--text-primary); display:flex; align-items:center; gap:8px;">' +
                        catIcon + ' ' + _escHtml(cat.title) +
                    '</h3>' +
                    '<div class="pol-dashboard-grid">';

            flagList.forEach(function(num) {
                var def = POL_FLAG_METADATA[num] || {
                    num: num,
                    title: FLAG_NAMES[num] || ('Check ' + num),
                    risk: 'HIGH REVIEW',
                    auditNote: 'Audit verification rule for detected payment order discrepancies.'
                };

                var cached = analysisResults[num];
                var count = cached ? (cached.total_flagged_rows !== undefined ? cached.total_flagged_rows : (cached.flagged ? cached.flagged.length : 0)) : null;
                var countStr = cached ? (count > 0 ? count.toLocaleString() + " cases" : "0 cases") : "Not Analyzed Yet";
                var countColor = cached ? (count > 0 ? "var(--warning)" : "var(--success)") : "var(--text-muted)";

                var amtInfo = _formatFlagCardAmount(cached);
                var amtHtml = '';
                if (amtInfo) {
                    amtHtml = '<div style="font-size:0.75rem; font-weight:700; color:#38bdf8; margin-top:2px;" title="Total Flagged Exposure: ' + _escHtml(amtInfo.full) + '">💰 ' + _escHtml(amtInfo.compact) + '</div>';
                }

                var risk = def.risk || "HIGH REVIEW";
                var riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(255,255,255,0.06); color:var(--text-secondary);">' + _escHtml(risk) + '</span>';
                if (risk.indexOf('HIGH') !== -1) {
                    riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(239,68,68,0.15); color:#ef4444; border:1px solid rgba(239,68,68,0.3);">HIGH REVIEW</span>';
                } else if (risk.indexOf('MEDIUM') !== -1) {
                    riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(245,158,11,0.15); color:#f59e0b; border:1px solid rgba(245,158,11,0.3);">MEDIUM / REVIEW</span>';
                } else if (risk.indexOf('LOW') !== -1) {
                    riskPill = '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(59,130,246,0.15); color:#60a5fa; border:1px solid rgba(59,130,246,0.3);">LOW / REVIEW</span>';
                }

                html += 
                    '<div class="pol-dash-card" onclick="loadFlag(\'' + num + '\')">' +
                        '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
                            '<span style="font-size:0.8rem; font-weight:800; color:#60a5fa; background:rgba(37,99,235,0.12); padding:2px 6px; border-radius:4px;">Check ' + num + '</span>' +
                            riskPill +
                        '</div>' +
                        '<div style="font-weight:700; font-size:0.95rem; color:var(--text-primary); line-height:1.3;">' + _escHtml(def.title) + '</div>' +
                        '<div style="font-size:0.78rem; color:var(--text-secondary); line-height:1.4; flex:1;">' + _escHtml(def.auditNote) + '</div>' +
                        '<div style="display:flex; justify-content:space-between; align-items:flex-end; border-top:1px solid var(--border-color); padding-top:8px; margin-top:6px;">' +
                            '<div>' +
                                '<span style="font-size:0.82rem; font-weight:700; color:' + countColor + ';">' + countStr + '</span>' +
                                amtHtml +
                            '</div>' +
                            '<span style="font-size:0.8rem; color:var(--accent); font-weight:600; white-space:nowrap; margin-bottom:2px;">Inspect Check →</span>' +
                        '</div>' +
                    '</div>';
            });

            html += '</div></div>';
        });

        // Dedicated Custom Audit Rules Section
        if (customRulesList && customRulesList.length > 0) {
            html += 
                '<div style="margin-top:10px;">' +
                    '<h3 style="font-size:1.05rem; font-weight:700; margin-bottom:12px; color:var(--text-primary); display:flex; align-items:center; gap:8px;">' +
                        '🛠️ Custom Audit Checks' +
                    '</h3>' +
                    '<div class="pol-dashboard-grid">';

            customRulesList.forEach(function(r) {
                var rId = r.id;
                var cached = analysisResults[rId];
                var count = cached ? (cached.total_flagged_rows !== undefined ? cached.total_flagged_rows : (cached.flagged ? cached.flagged.length : 0)) : null;
                var countStr = cached ? (count > 0 ? count.toLocaleString() + " cases" : "0 cases") : "Not Analyzed Yet";
                var countColor = cached ? (count > 0 ? "var(--warning)" : "var(--success)") : "var(--text-muted)";

                var amtInfo = _formatFlagCardAmount(cached);
                var amtHtml = '';
                if (amtInfo) {
                    amtHtml = '<div style="font-size:0.75rem; font-weight:700; color:#38bdf8; margin-top:2px;" title="Total Flagged Exposure: ' + _escHtml(amtInfo.full) + '">💰 ' + _escHtml(amtInfo.compact) + '</div>';
                }

                html += 
                    '<div class="pol-dash-card" onclick="loadFlag(\'' + rId + '\')">' +
                        '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
                            '<span style="font-size:0.8rem; font-weight:800; color:#c084fc; background:rgba(168,85,247,0.12); padding:2px 6px; border-radius:4px;">Custom Check</span>' +
                            '<span style="font-size:0.7rem; padding:2px 6px; border-radius:4px; font-weight:700; background:rgba(168,85,247,0.15); color:#c084fc; border:1px solid rgba(168,85,247,0.3);">CUSTOM / REVIEW</span>' +
                        '</div>' +
                        '<div style="font-weight:700; font-size:0.95rem; color:var(--text-primary); line-height:1.3;">' + _escHtml(r.name || rId) + '</div>' +
                        '<div style="font-size:0.78rem; color:var(--text-secondary); line-height:1.4; flex:1;">' + _escHtml(r.description || 'User-defined custom SQL audit check rule.') + '</div>' +
                        '<div style="display:flex; justify-content:space-between; align-items:flex-end; border-top:1px solid var(--border-color); padding-top:8px; margin-top:6px;">' +
                            '<div>' +
                                '<span style="font-size:0.82rem; font-weight:700; color:' + countColor + ';">' + countStr + '</span>' +
                                amtHtml +
                            '</div>' +
                            '<span style="font-size:0.8rem; color:var(--accent); font-weight:600; white-space:nowrap; margin-bottom:2px;">Inspect Check →</span>' +
                        '</div>' +
                    '</div>';
            });

            html += '</div></div>';
        }

        html += '</div>';
        content.innerHTML = html;

    } catch(e) {
        content.innerHTML = '<div class="status-bar text-danger">Failed to load POL Red Flag Dashboard: ' + _escHtml(String(e)) + '</div>';
    }
}

// ── Cross-Check High-Risk Beneficiary Profiler & Radar ───────────────────
var _radarCurrentPage = 1;
var _radarRiskFilter = 'all';
var _radarSearchQuery = '';
var _radarMinChecks = 4;
var _radarPageSize = 50;
var _radarSortBy = 'checks';
var _radarSearchDebounceTimer = null;
var _pendingFlagFilterQuery = null;

async function renderHighRiskEntityRadar(page, riskTier, search, minChecks, sortBy) {
    isShowingPolDashboard = false;
    currentFlag = 'radar';
    if (typeof closeInspector === 'function') closeInspector();
    setActiveFlag('radar');

    if (window.pywebview && pywebview.api && pywebview.api.save_session_state) {
        pywebview.api.save_session_state({ "last_active_flag": "radar" });
    }

    if (page !== undefined && page !== null) _radarCurrentPage = page;
    if (riskTier !== undefined && riskTier !== null) _radarRiskFilter = riskTier;
    if (search !== undefined && search !== null) _radarSearchQuery = search;
    if (minChecks !== undefined && minChecks !== null) _radarMinChecks = parseInt(minChecks, 10);
    if (sortBy !== undefined && sortBy !== null) _radarSortBy = sortBy;

    var content = document.getElementById('flag-content');
    if (!content) return;

    content.innerHTML = 
        '<div style="padding:60px 20px; text-align:center; color:var(--text-secondary); display:flex; flex-direction:column; align-items:center; gap:12px;">' +
            '<div style="font-size:2.4rem;">🎯</div>' +
            '<div style="font-size:1.1rem; font-weight:700; color:var(--text-primary);">Cross-Correlating 26+ Audit Checks...</div>' +
            '<div style="font-size:0.85rem; max-width:440px; color:var(--text-muted);">Pinpointing multi-flagged entity bank accounts, aggregate financial exposure, and systemic risk patterns.</div>' +
        '</div>';

    try {
        var res = null;
        if (window.pywebview && pywebview.api && pywebview.api.get_high_risk_beneficiary_radar) {
            res = await pywebview.api.get_high_risk_beneficiary_radar(_radarMinChecks, _radarCurrentPage, _radarPageSize || 50, _radarSearchQuery, _radarRiskFilter, _radarSortBy);
        }

        if (!res || res.error) {
            var errMsg = (res && res.error) ? res.error : 'Unable to query high-risk beneficiary radar. Ensure payments.db is present and checks have been run.';
            content.innerHTML = 
                '<div style="padding:40px; text-align:center; color:var(--text-secondary); display:flex; flex-direction:column; align-items:center; gap:14px;">' +
                    '<div style="font-size:2.5rem; opacity:0.6;">⚠️</div>' +
                    '<div style="font-size:1.1rem; font-weight:700; color:#ef4444;">Radar Query Failed</div>' +
                    '<div style="font-size:0.88rem; max-width:480px; color:var(--text-muted);">' + _escHtml(errMsg) + '</div>' +
                    '<div style="display:flex; gap:10px; margin-top:8px;">' +
                        '<button class="btn btn-primary btn-sm" onclick="runAllChecks()">⚡ Run All Checks</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderPolDashboard()">📊 View Dashboard</button>' +
                    '</div>' +
                '</div>';
            return;
        }

        var kpis = res.kpis || {};
        var rows = res.rows || [];
        var totalRows = res.total_rows || 0;
        var currentPage = res.page || 1;
        var pageSize = _radarPageSize || 50;
        var totalPages = Math.max(1, Math.ceil(totalRows / pageSize));

        var critCount = (kpis.critical_entities || 0).toLocaleString('en-IN');
        var highCount = (kpis.high_risk_entities || 0).toLocaleString('en-IN');
        var multiCount = (kpis.total_multi_flagged || 0).toLocaleString('en-IN');
        var exposureFmt = kpis.total_exposure_formatted || '₹0.00';

        var html = 
            '<div style="height:100%; display:flex; flex-direction:column; overflow:hidden; padding:14px 20px 8px 20px; gap:10px;">' +
                '<!-- Header -->' +
                '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; flex-shrink:0;">' +
                    '<div>' +
                        '<div style="display:flex; align-items:center; gap:8px;">' +
                            '<h2 style="margin:0; font-size:1.25rem; font-weight:800; letter-spacing:-0.5px; color:var(--text-primary); display:flex; align-items:center; gap:8px;">🎯 High-Risk Beneficiary Profiler &amp; Radar</h2>' +
                            '<span style="background:rgba(239,68,68,0.15); color:#f87171; border:1px solid rgba(239,68,68,0.3); font-size:0.68rem; font-weight:700; padding:2px 8px; border-radius:12px; text-transform:uppercase;">Forensic Cross-Audit</span>' +
                        '</div>' +
                        '<p style="margin:2px 0 0 0; color:var(--text-secondary); font-size:0.8rem;">Cross-correlated radar highlighting bank accounts flagged across multiple distinct audit rules.</p>' +
                    '</div>' +
                    '<div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">' +
                        (typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('pill') : '') +
                        '<button class="btn btn-secondary btn-sm" onclick="exportHighRiskRadarWorkbook()" title="Export all high-risk multi-flagged beneficiaries to formatted Excel (.xlsx)" style="border-color:rgba(16,185,129,0.5); color:#34d399; font-weight:600; font-size:0.78rem;">📥 Export Radar (.xlsx)</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="openOmniSearch()" title="Open Global Omni-Search (Ctrl+K)" style="border-color:rgba(59,130,246,0.5); color:#60a5fa; font-weight:600; font-size:0.78rem;">🔍 Omni-Search</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderPolDashboard()" style="font-size:0.78rem;">📊 Red Flag Dashboard</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="renderHighRiskEntityRadar()" style="font-size:0.78rem;">⟳ Refresh</button>' +
                    '</div>' +
                '</div>' +

                '<!-- Top Executive KPI Cards -->' +
                '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:10px; flex-shrink:0;">' +
                    '<div class="pol-dash-kpi" style="border-color:rgba(239,68,68,0.4); background:rgba(239,68,68,0.06); padding:8px 12px;">' +
                        '<span style="font-size:0.68rem; color:#ef4444; font-weight:700; letter-spacing:0.5px; text-transform:uppercase;">CRITICAL RISK (≥6 CHECKS)</span>' +
                        '<span class="kpi-num" style="font-size:1.45rem; font-weight:800; color:#f87171;">' + critCount + '</span>' +
                        '<span style="font-size:0.68rem; color:var(--text-muted); margin-top:-2px;">Highest forensic scrutiny required</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" style="border-color:rgba(245,158,11,0.4); background:rgba(245,158,11,0.06); padding:8px 12px;">' +
                        '<span style="font-size:0.68rem; color:#f59e0b; font-weight:700; letter-spacing:0.5px; text-transform:uppercase;">HIGH RISK (4-5 CHECKS)</span>' +
                        '<span class="kpi-num" style="font-size:1.45rem; font-weight:800; color:#fbbf24;">' + highCount + '</span>' +
                        '<span style="font-size:0.68rem; color:var(--text-muted); margin-top:-2px;">Multiple red flags triggered</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" style="border-color:rgba(59,130,246,0.3); background:rgba(59,130,246,0.05); padding:8px 12px;">' +
                        '<span style="font-size:0.68rem; color:#3b82f6; font-weight:700; letter-spacing:0.5px; text-transform:uppercase;">TOTAL FLAGGED ENTITIES</span>' +
                        '<span class="kpi-num" style="font-size:1.45rem; font-weight:800; color:#60a5fa;">' + multiCount + '</span>' +
                        '<span style="font-size:0.68rem; color:var(--text-muted); margin-top:-2px;">Threshold: ≥ ' + _radarMinChecks + ' checks</span>' +
                    '</div>' +
                    '<div class="pol-dash-kpi" style="border-color:rgba(16,185,129,0.3); background:rgba(16,185,129,0.05); padding:8px 12px;">' +
                        '<span style="font-size:0.68rem; color:#10b981; font-weight:700; letter-spacing:0.5px; text-transform:uppercase;">COMBINED FLAGGED EXPOSURE</span>' +
                        '<span class="kpi-num" style="font-size:1.25rem; font-weight:800; color:#34d399; word-break:break-all;">' + exposureFmt + '</span>' +
                        '<span style="font-size:0.68rem; color:var(--text-muted); margin-top:-2px;">Total value across flagged cases</span>' +
                    '</div>' +
                '</div>' +

                '<!-- Filter and Search Toolbar -->' +
                '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; padding:8px 12px; background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:8px; flex-shrink:0;">' +
                    '<!-- Left: Risk Tier Pills -->' +
                    '<div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap;">' +
                        '<span style="font-size:0.78rem; font-weight:600; color:var(--text-muted);">Risk Filter:</span>' +
                        '<button class="btn btn-sm ' + (_radarRiskFilter === 'all' ? 'btn-primary' : 'btn-secondary') + '" onclick="renderHighRiskEntityRadar(1, \'all\')" style="font-size:0.75rem; padding:3px 8px;">All (' + multiCount + ')</button>' +
                        '<button class="btn btn-sm ' + (_radarRiskFilter === 'critical' ? 'btn-primary' : 'btn-secondary') + '" onclick="renderHighRiskEntityRadar(1, \'critical\')" style="' + (_radarRiskFilter === 'critical' ? 'background:#dc2626; border-color:#dc2626;' : 'border-color:rgba(239,68,68,0.4); color:#f87171;') + ' font-size:0.75rem; padding:3px 8px;">🚨 Critical (' + critCount + ')</button>' +
                        '<button class="btn btn-sm ' + (_radarRiskFilter === 'high' ? 'btn-primary' : 'btn-secondary') + '" onclick="renderHighRiskEntityRadar(1, \'high\')" style="' + (_radarRiskFilter === 'high' ? 'background:#d97706; border-color:#d97706;' : 'border-color:rgba(245,158,11,0.4); color:#fbbf24;') + ' font-size:0.75rem; padding:3px 8px;">⚠️ High Risk (' + highCount + ')</button>' +
                    '</div>' +

                    '<!-- Right: Min Checks, Page Size, Sort By & Search Input -->' +
                    '<div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">' +
                        '<div style="display:flex; align-items:center; gap:5px;">' +
                            '<label style="font-size:0.75rem; font-weight:600; color:var(--text-muted);">Min Checks:</label>' +
                            '<select id="radar-min-checks-select" onchange="renderHighRiskEntityRadar(1, null, null, this.value)" style="padding:3px 7px; border-radius:5px; background:var(--bg-card); color:var(--text-primary); border:1px solid var(--border-color); font-size:0.76rem;">' +
                                '<option value="4"' + (_radarMinChecks === 4 ? ' selected' : '') + '>≥ 4 Checks (Default)</option>' +
                                '<option value="5"' + (_radarMinChecks === 5 ? ' selected' : '') + '>≥ 5 Checks</option>' +
                                '<option value="6"' + (_radarMinChecks === 6 ? ' selected' : '') + '>≥ 6 Checks</option>' +
                                '<option value="8"' + (_radarMinChecks === 8 ? ' selected' : '') + '>≥ 8 Checks</option>' +
                                '<option value="10"' + (_radarMinChecks === 10 ? ' selected' : '') + '>≥ 10 Checks</option>' +
                                '<option value="2"' + (_radarMinChecks === 2 ? ' selected' : '') + '>≥ 2 Checks</option>' +
                                '<option value="1"' + (_radarMinChecks === 1 ? ' selected' : '') + '>≥ 1 Check</option>' +
                            '</select>' +
                        '</div>' +
                        '<div style="display:flex; align-items:center; gap:5px;">' +
                            '<label style="font-size:0.75rem; font-weight:600; color:var(--text-muted);">Page Size:</label>' +
                            '<select id="radar-page-size-select" onchange="_radarPageSize = parseInt(this.value, 10); renderHighRiskEntityRadar(1);" style="padding:3px 7px; border-radius:5px; background:var(--bg-card); color:var(--text-primary); border:1px solid var(--border-color); font-size:0.76rem;">' +
                                '<option value="50"' + (_radarPageSize === 50 ? ' selected' : '') + '>50 / page</option>' +
                                '<option value="100"' + (_radarPageSize === 100 ? ' selected' : '') + '>100 / page</option>' +
                                '<option value="250"' + (_radarPageSize === 250 ? ' selected' : '') + '>250 / page</option>' +
                                '<option value="500"' + (_radarPageSize === 500 ? ' selected' : '') + '>500 / page</option>' +
                                '<option value="10000"' + (_radarPageSize === 10000 ? ' selected' : '') + '>Load All</option>' +
                            '</select>' +
                        '</div>' +
                        '<div style="display:flex; align-items:center; gap:5px;">' +
                            '<label style="font-size:0.75rem; font-weight:600; color:var(--text-muted);">Sort:</label>' +
                            '<select id="radar-sort-by-select" onchange="renderHighRiskEntityRadar(1, null, null, null, this.value)" style="padding:3px 7px; border-radius:5px; background:var(--bg-card); color:var(--text-primary); border:1px solid var(--border-color); font-size:0.76rem;">' +
                                '<option value="checks"' + (_radarSortBy === 'checks' ? ' selected' : '') + '>Most Checks</option>' +
                                '<option value="amount"' + (_radarSortBy === 'amount' ? ' selected' : '') + '>Highest Exposure (₹)</option>' +
                                '<option value="party"' + (_radarSortBy === 'party' ? ' selected' : '') + '>Beneficiary Name</option>' +
                            '</select>' +
                        '</div>' +
                        '<div style="position:relative; width:210px;">' +
                            '<input type="text" id="radar-search-input" placeholder="Search Account or Party..." value="' + _escHtml(_radarSearchQuery) + '"' +
                                ' style="width:100%; padding:4px 26px 4px 8px; border-radius:5px; background:var(--bg-card); color:var(--text-primary); border:1px solid var(--border-color); font-size:0.78rem;"' +
                                ' onkeydown="if(event.key === \'Enter\') renderHighRiskEntityRadar(1, null, this.value)"' +
                                ' oninput="clearTimeout(_radarSearchDebounceTimer); _radarSearchDebounceTimer = setTimeout(() => renderHighRiskEntityRadar(1, null, document.getElementById(\'radar-search-input\').value), 450);">' +
                            (_radarSearchQuery ? '<button onclick="renderHighRiskEntityRadar(1, null, \'\')" style="position:absolute; right:6px; top:50%; transform:translateY(-50%); background:none; border:none; color:var(--text-muted); cursor:pointer; font-size:0.8rem;">✕</button>' : '') +
                        '</div>' +
                    '</div>' +
                '</div>' +

                '<!-- Results Scrollable Table Wrapper -->' +
                '<div style="flex:1; min-height:0; overflow-y:auto; overflow-x:auto; border:1px solid var(--border-color); border-radius:8px; background:var(--bg-card); box-shadow:0 2px 8px rgba(0,0,0,0.15);">' +
                    '<table style="width:100%; border-collapse:collapse; text-align:left; font-size:0.82rem;">' +
                        '<thead style="position:sticky; top:0; z-index:10; background:var(--bg-secondary); border-bottom:2px solid var(--border-color); box-shadow:0 1px 3px rgba(0,0,0,0.2);">' +
                            '<tr style="color:var(--text-muted); font-size:0.74rem; text-transform:uppercase; letter-spacing:0.5px;">' +
                                '<th style="padding:9px 12px; width:50px; cursor:pointer; user-select:none;" onclick="renderHighRiskEntityRadar(1, null, null, null, \'checks\')" title="Sort by Most Checks Triggered"># Rank' + (_radarSortBy === 'checks' ? ' ▼' : '') + '</th>' +
                                '<th style="padding:9px 12px; width:90px;">Risk Tier</th>' +
                                '<th style="padding:9px 12px;">Bank Account Number</th>' +
                                '<th style="padding:9px 12px; cursor:pointer; user-select:none;" onclick="renderHighRiskEntityRadar(1, null, null, null, \'party\')" title="Sort by Beneficiary Name">Party / Beneficiary Name' + (_radarSortBy === 'party' ? ' ▼' : '') + '</th>' +
                                '<th style="padding:9px 12px; cursor:pointer; user-select:none;" onclick="renderHighRiskEntityRadar(1, null, null, null, \'checks\')" title="Sort by Most Checks Triggered">Triggered Audit Checks' + (_radarSortBy === 'checks' ? ' ▼' : '') + '</th>' +
                                '<th style="padding:9px 12px; text-align:right; cursor:pointer; user-select:none;" onclick="renderHighRiskEntityRadar(1, null, null, null, \'amount\')" title="Sort by Highest Flagged Exposure">Flagged Exposure (₹)' + (_radarSortBy === 'amount' ? ' ▼' : '') + '</th>' +
                                '<th style="padding:9px 12px;">Primary DDO</th>' +
                                '<th style="padding:9px 12px; text-align:center; width:170px;">Forensic Actions</th>' +
                            '</tr>' +
                        '</thead>' +
                        '<tbody>';

        if (rows.length === 0) {
            html += 
                '<tr>' +
                    '<td colspan="8" style="padding:40px 20px; text-align:center; color:var(--text-muted);">' +
                        '<div style="font-size:1.8rem; margin-bottom:8px;">🔍</div>' +
                        '<div style="font-weight:600; font-size:0.95rem; color:var(--text-primary);">No High-Risk Entities Match Filter Criteria</div>' +
                        '<div style="font-size:0.82rem; margin-top:4px;">Try loosening the search keyword or selecting &quot;All&quot; risk tiers.</div>' +
                    '</td>' +
                '</tr>';
        } else {
            rows.forEach(function(r) {
                var isCrit = (r.risk_tier === 'CRITICAL');
                var isHigh = (r.risk_tier === 'HIGH');
                var tierBadge = isCrit ?
                    '<span style="background:rgba(239,68,68,0.18); color:#f87171; border:1px solid rgba(239,68,68,0.4); font-size:0.68rem; font-weight:800; padding:2px 7px; border-radius:10px;">🚨 CRITICAL</span>' :
                    (isHigh ?
                        '<span style="background:rgba(245,158,11,0.18); color:#fbbf24; border:1px solid rgba(245,158,11,0.4); font-size:0.68rem; font-weight:800; padding:2px 7px; border-radius:10px;">⚠️ HIGH</span>' :
                        '<span style="background:rgba(59,130,246,0.18); color:#60a5fa; border:1px solid rgba(59,130,246,0.4); font-size:0.68rem; font-weight:800; padding:2px 7px; border-radius:10px;">ELEVATED</span>');

                var rawAcc = String(r.account || '').replace(/'/g, "\\'");
                var firstFlag = (r.flags && r.flags.length > 0) ? r.flags[0] : '1';
                var flagsHtml = (r.flags || []).map(function(fId) {
                    var fName = FLAG_NAMES[fId] || ('Check ' + fId);
                    return '<span onclick="loadFlag(\'' + fId + '\', \'' + rawAcc + '\')"' +
                        ' title="' + _escHtml(fName) + ' — Click to view Check ' + fId + ' filtered for account ' + rawAcc + '"' +
                        ' style="cursor:pointer; display:inline-flex; align-items:center; font-size:0.68rem; font-weight:700; padding:2px 6px; border-radius:4px; background:rgba(239,68,68,0.12); color:#fca5a5; border:1px solid rgba(239,68,68,0.28); transition:all 0.15s; user-select:none; white-space:nowrap;"' +
                        ' onmouseover="this.style.background=\'rgba(239,68,68,0.32)\'; this.style.color=\'#ffffff\'; this.style.borderColor=\'rgba(239,68,68,0.6)\';"' +
                        ' onmouseout="this.style.background=\'rgba(239,68,68,0.12)\'; this.style.color=\'#fca5a5\'; this.style.borderColor=\'rgba(239,68,68,0.28)\';">' +
                        'Check ' + fId +
                    '</span>';
                }).join('');

                var accStr = _escHtml(r.account || '');
                var partyStr = _escHtml(r.party_name || 'Unknown / Cash');
                var baseDdo = r.ddo_name || (r.ddo_codes && r.ddo_codes[0]) || '—';
                var ddoTitle = _escHtml(baseDdo + (r.ddo_count > 1 ? (' (+' + (r.ddo_count - 1) + ' more DDOs: ' + (r.ddo_codes || []).join(', ') + ')') : ''));
                var ddoDisplay = _escHtml(baseDdo);
                if (r.ddo_count > 1) {
                    ddoDisplay += ' <span style="font-size:0.72rem; color:var(--text-muted); font-weight:600;">(+' + (r.ddo_count - 1) + ' more)</span>';
                }

                html += 
                    '<tr style="border-bottom:1px solid rgba(255,255,255,0.05); transition:background 0.15s;" onmouseover="this.style.background=\'rgba(255,255,255,0.03)\'" onmouseout="this.style.background=\'transparent\'">' +
                        '<td style="padding:8px 12px; font-weight:700; color:var(--text-muted);">' + r.rank + '</td>' +
                        '<td style="padding:8px 12px;">' + tierBadge + '</td>' +
                        '<td style="padding:8px 12px; font-family:monospace; font-size:0.84rem; font-weight:600; color:#38bdf8;">' +
                            accStr +
                            ' <button onclick="navigator.clipboard.writeText(\'' + rawAcc + '\'); if(typeof showToast === \'function\') showToast(\'Account copied!\', \'info\');" title="Copy account number" style="background:none; border:none; cursor:pointer; font-size:0.75rem; color:var(--text-muted); padding:0 2px;">📋</button>' +
                        '</td>' +
                        '<td style="padding:8px 12px; font-weight:600; color:var(--text-primary); max-width:190px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="' + partyStr + '">' + partyStr + '</td>' +
                        '<td style="padding:6px 12px; max-width:270px;">' +
                            '<div style="font-size:0.7rem; font-weight:700; color:' + (isCrit ? '#f87171' : (isHigh ? '#fbbf24' : '#60a5fa')) + '; margin-bottom:3px; display:flex; align-items:center; gap:6px;">' +
                                '<span>' + (r.check_count || (r.flags || []).length) + ' Checks</span>' +
                                '<span style="font-size:0.62rem; color:var(--text-muted); font-weight:normal;">(click badge to open check)</span>' +
                            '</div>' +
                            '<div style="display:flex; flex-wrap:wrap; gap:3px; max-height:64px; overflow-y:auto; padding-right:2px;">' +
                                flagsHtml +
                            '</div>' +
                        '</td>' +
                        '<td style="padding:8px 12px; text-align:right; font-weight:700; color:#34d399; font-family:monospace; font-size:0.84rem;">' + _escHtml(r.total_amount_formatted || '₹0.00') + '</td>' +
                        '<td style="padding:8px 12px; color:var(--text-secondary); max-width:170px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="' + ddoTitle + '">' + ddoDisplay + '</td>' +
                        '<td style="padding:8px 12px; text-align:center;">' +
                            '<div style="display:inline-flex; gap:5px; align-items:center;">' +
                                '<button class="btn btn-primary btn-sm" onclick="loadFlag(\'' + firstFlag + '\', \'' + rawAcc + '\')" title="Open Check ' + firstFlag + ' pre-filtered for this account" style="padding:3px 7px; font-size:0.72rem; font-weight:600; white-space:nowrap;">' +
                                    '🔍 View Checks' +
                                '</button>' +
                                '<button class="btn btn-secondary btn-sm" onclick="openOmniSearchWithQuery(\'' + rawAcc + '\', \'account\')" title="Open 360° forensic Dossier in Omni-Search" style="padding:3px 6px; font-size:0.72rem; border-color:rgba(59,130,246,0.4); color:#60a5fa; font-weight:600;">' +
                                    'Dossier' +
                                '</button>' +
                            '</div>' +
                        '</td>' +
                    '</tr>';
            });
        }

        html += 
                        '</tbody>' +
                    '</table>' +
                '</div>' +

                '<!-- Pagination -->' +
                '<div style="display:flex; justify-content:space-between; align-items:center; padding:4px 2px; font-size:0.78rem; color:var(--text-muted); flex-shrink:0;">' +
                    '<div>Showing ' + (rows.length > 0 ? ((currentPage - 1) * pageSize + 1) : 0) + ' to ' + Math.min(currentPage * pageSize, totalRows) + ' of ' + totalRows.toLocaleString('en-IN') + ' High-Risk Entities</div>' +
                    '<div style="display:flex; gap:6px; align-items:center;">' +
                        '<button class="btn btn-secondary btn-sm" ' + (currentPage <= 1 ? 'disabled style="opacity:0.4; cursor:not-allowed;"' : '') + ' onclick="renderHighRiskEntityRadar(' + (currentPage - 1) + ')">← Previous</button>' +
                        '<span style="font-weight:600; color:var(--text-primary); padding:0 4px;">Page ' + currentPage + ' of ' + totalPages + '</span>' +
                        '<button class="btn btn-secondary btn-sm" ' + (currentPage >= totalPages ? 'disabled style="opacity:0.4; cursor:not-allowed;"' : '') + ' onclick="renderHighRiskEntityRadar(' + (currentPage + 1) + ')">Next →</button>' +
                        (_radarPageSize < 10000 ? '<button class="btn btn-secondary btn-sm" onclick="_radarPageSize = 10000; renderHighRiskEntityRadar(1);" style="margin-left:6px; color:#38bdf8;">Load All</button>' : '') +
                    '</div>' +
                '</div>' +
            '</div>';

        content.innerHTML = html;

    } catch(err) {
        console.error("Radar render error:", err);
        content.innerHTML = '<div class="status-bar text-danger">Failed to render High-Risk Beneficiary Radar: ' + _escHtml(String(err)) + '</div>';
    }
}

async function exportHighRiskRadarWorkbook() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.export_high_risk_radar) {
        if (typeof showToast === 'function') showToast('Export is only available in desktop application mode.', 'error');
        return;
    }
    try {
        if (typeof showExportSpinner === 'function') showExportSpinner('Generating High-Risk Beneficiary Radar (.xlsx)...');
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_high_risk_radar(_radarMinChecks || 2, _radarSortBy || 'checks', maskFlag);
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (res && (res.status === 'success' || res.success)) {
            var fPath = res.filepath || res.path || '';
            var filename = fPath ? fPath.split('\\').pop().split('/').pop() : 'High_Risk_Beneficiary_Radar.xlsx';
            if (typeof showExportDoneDialog === 'function') {
                showExportDoneDialog(filename, fPath, 'High-Risk Beneficiary Radar (' + (res.total_rows || 0) + ' entities)');
            }
            if (typeof showToast === 'function') showToast('High-Risk Radar exported successfully!', 'success');
        } else if (res && res.error) {
            if (typeof showToast === 'function') showToast('Export failed: ' + res.error, 'error');
        }
    } catch(e) {
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (typeof showToast === 'function') showToast('Export failed: ' + String(e), 'error');
    }
}

async function loadFlag(flagNum, filterQuery) {
    _pendingFlagFilterQuery = filterQuery || null;

    if (flagNum === 99 || String(flagNum) === '99') {
        setActiveFlag(99);
        currentFlag = 99;
        if (window.pywebview && pywebview.api) {
            pywebview.api.save_session_state({ "last_active_flag": 99 });
        }
        renderPolDashboard();
        return;
    }

    if (flagNum === 'radar' || flagNum === 98 || String(flagNum) === '98') {
        setActiveFlag('radar');
        currentFlag = 'radar';
        if (window.pywebview && pywebview.api) {
            pywebview.api.save_session_state({ "last_active_flag": "radar" });
        }
        renderHighRiskEntityRadar();
        return;
    }

    isShowingPolDashboard = false;
    var dBtn = document.getElementById('pol-nav-dashboard-btn');
    if (dBtn) {
        dBtn.style.borderColor = 'rgba(37,99,235,0.3)';
        dBtn.style.background = 'rgba(37,99,235,0.06)';
    }
    var rBtn = document.getElementById('pol-nav-radar-btn');
    if (rBtn) {
        rBtn.style.borderColor = 'rgba(239,68,68,0.35)';
        rBtn.style.background = 'rgba(239,68,68,0.08)';
    }

    if (flagNum === 5) {
        if (analysisResults[flagNum]) {
            setActiveFlag(flagNum);
            currentFlag = flagNum;
            renderFlagPanel(analysisResults[flagNum], filterQuery);
            return;
        }

        await openBillTypesModal();
        return;
    }

    setActiveFlag(flagNum);
    currentFlag = flagNum;
    
    if (window.pywebview && pywebview.api && typeof pywebview.api.save_session_state === 'function') {
        pywebview.api.save_session_state({ "last_active_flag": flagNum });
    }

    if (analysisResults[flagNum]) {
        renderFlagPanel(analysisResults[flagNum], filterQuery);
        return;
    }

    if (!analysisResults[flagNum] && (!mergeResult || !mergeResult.total_rows || mergeResult.total_rows <= 0)) {
        var content = document.getElementById('flag-content');
        if (content) {
            content.innerHTML = 
                '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--text-secondary);gap:14px;padding:40px;text-align:center;">' +
                    '<div style="font-size:2.5rem;opacity:0.6;">📁</div>' +
                    '<div style="font-size:1.1rem;font-weight:600;color:var(--text-primary);">No Database Loaded</div>' +
                    '<div style="font-size:0.88rem;max-width:440px;line-height:1.5;">Treasury <strong>' + (window.currentTreasuryName || 'selected') + '</strong> does not have merged payment data yet.<br>Please select payment files in <strong>Step 1 (Files)</strong> and click <strong>Merge &amp; Process</strong> to run audit checks.</div>' +
                    '<button class="btn btn-primary btn-sm" onclick="navigateAnalyser(\'files\')" style="margin-top:8px;">← Go to Step 1: Files</button>' +
                '</div>';
        }
        return;
    }

    var content = document.getElementById('flag-content');
    if (!content) return;

    var checkTitle = FLAG_NAMES[flagNum] || ('Flag ' + flagNum);
    content.innerHTML = 
        '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--text-secondary);gap:12px;">' +
            '<div class="spinner" style="width:36px;height:36px;"></div>' +
            '<div style="font-size:0.95rem;font-weight:500;">Running ' + checkTitle + ' Analysis...</div>' +
        '</div>';

    if (window._flagAnalysisWatchdog) clearTimeout(window._flagAnalysisWatchdog);
    window._flagAnalysisWatchdog = setTimeout(function() {
        if (String(currentFlag) === String(flagNum) && !analysisResults[flagNum]) {
            var c = document.getElementById('flag-content');
            if (c) {
                var isBatch = (typeof isRunningAllChecks !== 'undefined' && isRunningAllChecks);
                if (isBatch) {
                    c.innerHTML = 
                        '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--text-secondary);gap:14px;padding:40px;text-align:center;">' +
                            '<div class="spinner" style="width:36px;height:36px;"></div>' +
                            '<div style="font-size:1.1rem;font-weight:600;color:var(--text-primary);">' + checkTitle + ' is processing / queued in Batch Run</div>' +
                            '<div style="font-size:0.88rem;max-width:440px;line-height:1.5;">Batch audit is processing checks in the background. Results will render automatically as soon as this check completes.</div>' +
                        '</div>';
                } else {
                    c.innerHTML = 
                        '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--text-secondary);gap:14px;padding:40px;text-align:center;">' +
                            '<div style="font-size:2.5rem;">⏱️</div>' +
                            '<div style="font-size:1.1rem;font-weight:600;color:var(--text-primary);">' + checkTitle + ' is taking longer than expected</div>' +
                            '<div style="font-size:0.88rem;max-width:440px;line-height:1.5;">The operation is still executing in the background. You can retry or inspect Settings.</div>' +
                            '<button class="btn btn-primary btn-sm" onclick="loadFlag(\'' + flagNum + '\')" style="margin-top:8px;">🔄 Retry Check</button>' +
                        '</div>';
                }
            }
        }
    }, 180000);

    try {
        var runRes = await pywebview.api.run_flag_analysis(flagNum);
        for (var _retry = 0; _retry < 8 && runRes && runRes.status === 'already_running'; _retry++) {
            await new Promise(function(resolve) { setTimeout(resolve, 350); });
            if (String(currentFlag) !== String(flagNum) || analysisResults[flagNum]) break;
            runRes = await pywebview.api.run_flag_analysis(flagNum);
        }
        if (runRes && runRes.error) {
            if (window._flagAnalysisWatchdog) clearTimeout(window._flagAnalysisWatchdog);
            content.innerHTML = '<div class="status-bar text-danger">❌ Error running analysis: ' + _escHtml(String(runRes.error)) + '</div>';
        }
    } catch(e) {
        if (window._flagAnalysisWatchdog) clearTimeout(window._flagAnalysisWatchdog);
        content.innerHTML = '<div class="status-bar text-danger">❌ Error running analysis: ' + _escHtml(String(e)) + '</div>';
    }
}

function onAnalysisProgress(data) {
    // Optionally handle progress
}

function updateSingleFlagBadge(flagNum) {
    var itemEl = document.getElementById('flag-item-' + flagNum);
    var container = document.getElementById('flag-categories-list');
    if (!itemEl || !container || !container.children.length) {
        renderFlagItemsList();
        return;
    }
    var cached = analysisResults[flagNum];
    if (!cached) return;

    var badgeEl = itemEl.querySelector('.flag-count-badge');
    var collapsedContainer = itemEl.querySelector('.flag-item-collapsed');
    var dotEl = itemEl.querySelector('.flag-collapsed-count-dot');

    if (cached.error) {
        if (badgeEl) {
            badgeEl.style.background = '#ef4444';
            badgeEl.style.color = '#fff';
            badgeEl.title = cached.error;
            badgeEl.textContent = '⚠️';
        }
        if (collapsedContainer) {
            if (!dotEl) {
                dotEl = document.createElement('span');
                dotEl.className = 'flag-collapsed-count-dot';
                collapsedContainer.appendChild(dotEl);
            }
            dotEl.style.background = '#ef4444';
            dotEl.title = 'Error in check';
        }
    } else {
        var count = (cached.total_flagged_rows !== undefined ? cached.total_flagged_rows : (cached.flagged ? cached.flagged.length : 0));
        if (badgeEl) {
            badgeEl.textContent = count.toLocaleString();
        }
        if (count > 0) {
            itemEl.classList.add('flagged-active');
            if (collapsedContainer) {
                if (!dotEl) {
                    dotEl = document.createElement('span');
                    dotEl.className = 'flag-collapsed-count-dot';
                    collapsedContainer.appendChild(dotEl);
                }
                dotEl.style.background = '';
                dotEl.title = count.toLocaleString() + ' cases';
            }
        } else {
            itemEl.classList.remove('flagged-active');
            if (dotEl) dotEl.remove();
        }
    }
}

function onAnalysisComplete(data) {
    if (window._flagAnalysisWatchdog) clearTimeout(window._flagAnalysisWatchdog);
    analysisResults[data.flag_num] = data;
    updateSingleFlagBadge(data.flag_num);
    if (String(currentFlag) === String(data.flag_num)) {
        renderFlagPanel(data, _pendingFlagFilterQuery);
        _pendingFlagFilterQuery = null;
    }
    try {
        window.dispatchEvent(new CustomEvent('flagAnalysisDone_' + data.flag_num, { detail: data }));
    } catch(e) {}
}

function onAnalysisError(data) {
    if (window._flagAnalysisWatchdog) clearTimeout(window._flagAnalysisWatchdog);
    if (data && data.flag_num !== undefined) {
        analysisResults[data.flag_num] = {
            flag_num: data.flag_num,
            error: data.message || 'Unknown error',
            total_flagged_rows: 0,
            flagged: []
        };
        updateSingleFlagBadge(data.flag_num);
    }
    var content = document.getElementById('flag-content');
    if (content && String(currentFlag) === String(data.flag_num)) {
        content.innerHTML = '<div class="status-bar text-danger">❌ Analysis Error: ' + _escHtml(data.message || 'Unknown error') + '</div>';
    }
    try {
        window.dispatchEvent(new CustomEvent('flagAnalysisDone_' + data.flag_num, { detail: data }));
    } catch(e) {}
}

var isRunningAllChecks = false;

async function runAllChecks() {
    if (isRunningAllChecks) {
        if (typeof showToast === 'function') showToast('Batch analysis already in progress...', 'warning');
        return;
    }

    var flagsToRun = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 32, 33, 34];
    if (Array.isArray(customRulesList)) {
        customRulesList.forEach(function(r) {
            if (r.id && flagsToRun.indexOf(r.id) === -1) {
                flagsToRun.push(r.id);
            }
        });
    }

    // Filter out checks disabled by the user in Settings
    flagsToRun = flagsToRun.filter(function(fNum) {
        return (typeof isAuditCheckEnabled === 'function') ? isAuditCheckEnabled(fNum) : true;
    });

    var total = flagsToRun.length;
    if (total === 0) {
        if (typeof showToast === 'function') {
            showToast('All checks are currently disabled in Settings. Please enable checks before running analysis.', 'warning');
        }
        return;
    }

    isRunningAllChecks = true;
    var progressWrap = document.getElementById('run-all-progress-wrap');
    var progressBar  = document.getElementById('run-all-progress-bar');
    var statusText   = document.getElementById('run-all-status');
    var countText    = document.getElementById('run-all-count');
    var btn          = document.getElementById('run-all-checks-btn');
    var icon         = document.getElementById('run-all-checks-icon');
    var label        = document.getElementById('run-all-checks-text');

    if (progressWrap) progressWrap.style.display = 'flex';
    if (btn) btn.disabled = true;
    if (icon) icon.textContent = '⏳';
    if (label) label.textContent = 'Running All Checks...';
    if (countText) countText.textContent = '0/' + total;
    if (progressBar) progressBar.style.width = '0%';
    if (statusText) statusText.textContent = 'Initializing checks...';

    var completedCount = 0;
    var currentIndex = 0;
    // Strict sequential queue (1 check at a time) to guarantee SQLite single-writer safety.
    // Each individual check internally leverages multi-core DuckDB threads.
    var maxConcurrency = 1;

    async function executeCheck(fNum, checkOrderIdx) {
        var rawTitle = FLAG_NAMES[fNum] || ('Check ' + fNum);
        var cleanTitle = String(rawTitle).replace(/^\d+[\.\:\-\s]+/, '').trim();
        cleanTitle = cleanTitle.replace(/^Flag\s*\d+[\.\:\-\s]*/i, '').trim();
        cleanTitle = cleanTitle.replace(/^Check\s*\d+[\.\:\-\s]*/i, '').trim();
        var displayName = fNum + '. ' + cleanTitle;

        if (statusText) {
            statusText.textContent = displayName;
            statusText.title = displayName;
        }
        if (countText) countText.textContent = (checkOrderIdx + 1) + '/' + total;
        if (progressBar) progressBar.style.width = Math.round((checkOrderIdx / total) * 100) + '%';

        try {
            await new Promise(function(resolve) {
                var timeout = setTimeout(function() {
                    console.warn("Watchdog timeout triggered for check " + fNum);
                    resolve();
                }, 600000);

                var cleanup = function() {
                    clearTimeout(timeout);
                    window.removeEventListener('flagAnalysisDone_' + fNum, onDone);
                };

                var onDone = function() {
                    cleanup();
                    resolve();
                };

                window.addEventListener('flagAnalysisDone_' + fNum, onDone, { once: true });

                if (window.pywebview && pywebview.api && pywebview.api.run_flag_analysis) {
                    pywebview.api.run_flag_analysis(fNum).catch(function(err) {
                        console.error("Error launching check " + fNum, err);
                        cleanup();
                        resolve();
                    });
                } else {
                    cleanup();
                    resolve();
                }
            });
        } catch(e) {
            console.error("Error running flag " + fNum, e);
        }

        completedCount++;
        if (progressBar) progressBar.style.width = Math.round((completedCount / total) * 100) + '%';
        if (countText) countText.textContent = completedCount + '/' + total;
    }

    async function worker() {
        while (currentIndex < total) {
            var idx = currentIndex++;
            await executeCheck(flagsToRun[idx], idx);
        }
    }

    // Execute sequentially
    await worker();

    if (statusText) statusText.textContent = 'All Checks Completed!';
    if (countText) countText.textContent = total + '/' + total;
    if (progressBar) progressBar.style.width = '100%';
    if (btn) btn.disabled = false;
    if (icon) icon.textContent = '⚡';
    if (label) label.textContent = 'Run All Checks';
    isRunningAllChecks = false;

    setTimeout(function() {
        if (progressWrap && !isRunningAllChecks) {
            progressWrap.style.display = 'none';
        }
    }, 4000);

    if (window.pywebview && pywebview.api && pywebview.api.optimize_memory) {
        pywebview.api.optimize_memory().catch(function() {});
    }

    if (typeof showToast === 'function') {
        showToast('All checks finished! Click any item to inspect results.', 'success');
    }

    if (isShowingPolDashboard) {
        renderPolDashboard();
    }
}

async function openBillTypesModal() {
    var bts = cachedBillTypes;
    if (!bts || bts.length === 0) {
        if (window.pywebview && pywebview.api) {
            try {
                bts = await pywebview.api.get_available_bill_types();
                if (bts && !bts.error) {
                    cachedBillTypes = bts;
                }
            } catch(e) {
                console.error("Error fetching bill types:", e);
            }
        }
    }

    if (bts && bts.length > 0) {
        populateModal(bts);
        var modal = document.getElementById('bill-types-modal');
        if (modal) modal.style.display = 'flex';
    } else {
        // Fallback standard options if dataset has not populated
        populateModal(["Pay Bill", "FVC Bill", "TA Bill", "Medical", "Grant", "Scholarship", "DPF/GPF"]);
        var modal = document.getElementById('bill-types-modal');
        if (modal) modal.style.display = 'flex';
    }
}

function populateModal(bts) {
    var sel1 = document.getElementById('modal-bill-type-1');
    var sel2 = document.getElementById('modal-bill-type-2');
    if (!sel1 || !sel2) return;

    sel1.innerHTML = '';
    sel2.innerHTML = '';

    bts.forEach(function(bt) {
        var opt1 = document.createElement('option');
        opt1.value = bt;
        opt1.textContent = bt;
        sel1.appendChild(opt1);

        var opt2 = document.createElement('option');
        opt2.value = bt;
        opt2.textContent = bt;
        sel2.appendChild(opt2);
    });

    var pMatch = bts.find(function(b) { return b.toLowerCase().includes('pay'); });
    var fMatch = bts.find(function(b) { return b.toLowerCase().includes('fvc'); });

    if (pMatch) sel1.value = pMatch;
    if (fMatch) sel2.value = fMatch;
    else if (bts.length > 1) sel2.value = bts[1];
}

function closeBillTypesModal() {
    var modal = document.getElementById('bill-types-modal');
    if (modal) modal.style.display = 'none';
}

async function confirmBillTypesModal() {
    var sel1 = document.getElementById('modal-bill-type-1');
    var sel2 = document.getElementById('modal-bill-type-2');
    var bt1 = sel1 ? sel1.value : 'Pay Bill';
    var bt2 = sel2 ? sel2.value : 'FVC Bill';

    closeBillTypesModal();

    setActiveFlag(5);
    currentFlag = 5;

    var content = document.getElementById('flag-content');
    if (!content) return;

    content.innerHTML = 
        '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--text-secondary);gap:12px;">' +
            '<div class="spinner" style="width:36px;height:36px;"></div>' +
            '<div style="font-size:0.95rem;font-weight:500;">Running Flag 5 Analysis (' + _escHtml(bt1) + ' vs ' + _escHtml(bt2) + ')...</div>' +
        '</div>';

    try {
        var params = { "bill_type_1": bt1, "bill_type_2": bt2 };
        await pywebview.api.run_flag_analysis(5, params);
    } catch(e) {
        showToast('Analysis error: ' + e, 'error');
    }
}

function closeVlcFlagSettings() {
    var modal = document.getElementById('vlc-flag-settings-modal');
    if (modal) modal.style.display = 'none';
}

async function saveVlcFlagSettings() {
    var modal = document.getElementById('vlc-flag-settings-modal');
    var targetFlag = (typeof activeVlcSettingsFlag !== 'undefined' && activeVlcSettingsFlag) ? activeVlcSettingsFlag : (typeof currentFlag !== 'undefined' && currentFlag ? currentFlag : 32);
    var inputs = modal ? modal.querySelectorAll('[data-setting-key], input[id], select[id]') : [];
    var payload = {};
    inputs.forEach(function(inp) {
        var key = inp.getAttribute('data-setting-key') || inp.name || inp.id;
        if (key) {
            payload[key] = inp.type === 'checkbox' ? !!inp.checked : inp.value;
        }
    });
    try {
        if (window.pywebview && pywebview.api && pywebview.api.save_flag_settings) {
            await pywebview.api.save_flag_settings(targetFlag, payload);
        }
        if (typeof showToast === 'function') showToast('Check ' + targetFlag + ' settings saved.', 'success');
    } catch(e) {
        if (typeof showToast === 'function') showToast('Failed saving settings: ' + e, 'error');
    }
    closeVlcFlagSettings();
}

async function exportVlcFlagData(fmt) {
    var menu = document.getElementById('vlc-export-menu');
    if (menu) menu.style.display = 'none';
    if (typeof exportData === 'function') {
        return exportData(fmt || 'excel');
    }
}
