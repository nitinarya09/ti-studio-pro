/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Shared UI Components
   Toast notifications, progress overlay, table renderer, utils
   ═══════════════════════════════════════════════════════════════ */

// ── Toast Notifications ──────────────────────────────────────
function showToast(message, type) {
    if (typeof message === 'object' && message !== null) {
        type = message.type || 'info';
        message = message.message || '';
    }
    type = type || 'info';
    const container = document.getElementById('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = 'toast toast-' + type;
    toast.textContent = message;
    // Errors interrupt politely; informational toasts are announced without interruption.
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.setAttribute('aria-live', type === 'error' ? 'assertive' : 'polite');
    toast.title = 'Click to dismiss';
    toast.style.cursor = 'pointer';
    container.appendChild(toast);

    let dismissTimer = null;
    const dismiss = () => {
        if (!toast.isConnected) return;
        clearTimeout(dismissTimer);
        toast.classList.add('toast-fadeout');
        setTimeout(() => toast.remove(), 300);
    };
    // Errors stay visible longer, and hovering pauses the countdown so the
    // message can be read without it disappearing.
    const lifetime = type === 'error' ? 7000 : 4000;
    const startTimer = () => {
        clearTimeout(dismissTimer);
        dismissTimer = setTimeout(dismiss, lifetime);
    };
    toast.addEventListener('click', dismiss);
    toast.addEventListener('mouseenter', () => clearTimeout(dismissTimer));
    toast.addEventListener('mouseleave', startTimer);
    startTimer();
}

// ── Progress Overlay & Non-Blocking Task Dock ──────────────────
var isTaskDockMinimized = false;
var activeCancelCallback = null;

function showProgress(message, opts) {
    const overlay = document.getElementById('progress-overlay');
    if (!overlay) return;

    if (typeof opts === 'function') {
        activeCancelCallback = opts;
    } else if (opts && typeof opts.onCancel === 'function') {
        activeCancelCallback = opts.onCancel;
    } else {
        activeCancelCallback = null;
    }

    const cancelBtn = document.getElementById('progress-cancel-btn');
    if (cancelBtn) {
        if (activeCancelCallback) {
            cancelBtn.style.display = 'inline-flex';
            cancelBtn.disabled = false;
            cancelBtn.innerHTML = '✕ Cancel';
        } else {
            cancelBtn.style.display = 'none';
        }
    }

    if (isTaskDockMinimized) {
        showTaskDock(message, 0);
        return;
    }

    overlay.style.display = 'flex';
    
    // Reset to pure spinner view first
    const spinner = document.getElementById('progress-spinner');
    const barContainer = document.getElementById('progress-bar-container');
    const percentEl = document.getElementById('progress-percent');
    
    if (spinner) spinner.style.display = 'block';
    if (barContainer) barContainer.style.display = 'none';
    if (percentEl) percentEl.style.display = 'none';
    
    document.getElementById('progress-message').textContent = message || 'Processing...';
    const bar = document.getElementById('progress-bar');
    if (bar) bar.style.width = '0%';

    updateTaskDock(0, message);
}

function updateProgress(percent, message) {
    if (typeof percent === 'object') { message = percent.message; percent = percent.percent; }
    var pct = Math.round(Number(percent) || 0);

    const spinner = document.getElementById('progress-spinner');
    const barContainer = document.getElementById('progress-bar-container');
    const percentEl = document.getElementById('progress-percent');
    const bar = document.getElementById('progress-bar');
    const msg = document.getElementById('progress-message');
    
    // Switch to progress bar view
    if (spinner) spinner.style.display = 'none';
    if (barContainer) barContainer.style.display = 'block';
    if (percentEl) percentEl.style.display = 'block';
    
    if (bar) bar.style.width = Math.min(100, pct) + '%';
    if (msg && message) msg.textContent = message;
    if (percentEl) percentEl.textContent = pct + '%';

    updateTaskDock(pct, message);
}

function hideProgress() {
    isTaskDockMinimized = false;
    activeCancelCallback = null;
    const overlay = document.getElementById('progress-overlay');
    if (overlay) overlay.style.display = 'none';
    const cancelBtn = document.getElementById('progress-cancel-btn');
    if (cancelBtn) {
        cancelBtn.style.display = 'none';
        cancelBtn.disabled = false;
        cancelBtn.innerHTML = '✕ Cancel';
    }
    hideTaskDock();
}

async function cancelActiveProgress() {
    const cancelBtn = document.getElementById('progress-cancel-btn');
    if (cancelBtn) {
        cancelBtn.disabled = true;
        cancelBtn.innerHTML = 'Cancelling...';
    }
    const msg = document.getElementById('progress-message');
    if (msg) {
        msg.textContent = 'Cancelling operation, please wait...';
    }
    updateTaskDock(null, 'Cancelling operation, please wait...');

    if (typeof activeCancelCallback === 'function') {
        try {
            await activeCancelCallback();
        } catch (err) {
            console.error('Cancel callback error:', err);
        }
    } else if (typeof stopRunningTasksOnEsc === 'function') {
        await stopRunningTasksOnEsc();
    }
}

function minimizeProgressToDock() {
    isTaskDockMinimized = true;
    const overlay = document.getElementById('progress-overlay');
    if (overlay) overlay.style.display = 'none';
    const dock = document.getElementById('task-status-dock');
    if (dock) dock.style.display = 'flex';
    if (typeof showToast === 'function') {
        showToast('Task minimized to bottom dock. You can continue working.', 'info');
    }
}

function showTaskDock(title, pct) {
    const dock = document.getElementById('task-status-dock');
    if (!dock) return;
    dock.style.display = 'flex';
    updateTaskDock(pct, title);
}

function updateTaskDock(pct, msg) {
    const dock = document.getElementById('task-status-dock');
    if (!dock) return;
    const titleEl = document.getElementById('dock-task-title');
    const barFill = document.getElementById('dock-task-bar-fill');
    const pctEl = document.getElementById('dock-task-percent');
    if (titleEl && msg) titleEl.textContent = msg;
    if (barFill && pct !== null && pct !== undefined) barFill.style.width = Math.min(100, pct) + '%';
    if (pctEl && pct !== null && pct !== undefined) pctEl.textContent = pct + '%';
}

function hideTaskDock() {
    const dock = document.getElementById('task-status-dock');
    if (dock) dock.style.display = 'none';
}

function cancelCurrentTask() {
    if (typeof cancelActiveProgress === 'function' && activeCancelCallback) {
        cancelActiveProgress();
    } else if (typeof stopRunningTasksOnEsc === 'function') {
        stopRunningTasksOnEsc();
    }
}

// ── Export Spinner (corner overlay, non-blocking) ─────────────
function showExportSpinner(message) {
    var el = document.getElementById('export-spinner-overlay');
    if (!el) return;
    var msg = el.querySelector('.export-spinner-msg');
    if (msg) msg.textContent = message || 'Exporting…';
    el.style.display = 'flex';
}

function hideExportSpinner() {
    var el = document.getElementById('export-spinner-overlay');
    if (el) el.style.display = 'none';
}

async function cancelCurrentExport() {
    var msg = document.querySelector('.export-spinner-msg');
    if (msg) msg.textContent = 'Cancelling export…';
    try {
        if (window.pywebview && pywebview.api && pywebview.api.cancel_export) {
            await pywebview.api.cancel_export();
        }
    } catch(e) {
        console.error("Cancel export error:", e);
    }
    setTimeout(function() {
        hideExportSpinner();
        if (typeof showToast === 'function') {
            showToast('Export cancelled by user', 'info');
        }
    }, 250);
}

// ── Export Done Dialog ────────────────────────────────────────
function showExportDoneDialog(filename, filepath, label) {
    var modal = document.getElementById('export-done-modal');
    if (!modal) return;
    var nameEl = document.getElementById('export-done-filename');
    var labelEl = document.getElementById('export-done-label');
    var promptEl = document.getElementById('export-done-prompt');
    var openBtn = document.getElementById('export-done-open-btn');
    if (nameEl) nameEl.textContent = filename;
    if (labelEl) labelEl.textContent = label || 'File';

    var isParquet = (filename && filename.toLowerCase().indexOf('.parquet') !== -1) || (label && label.toLowerCase().indexOf('parquet') !== -1);
    if (isParquet) {
        if (promptEl) promptEl.innerHTML = '<span style="color:var(--text-muted);font-size:0.82rem;">Parquet is an ultra-fast, compressed columnar format (for Power BI, Excel 365 Power Query, Python, and DuckDB). You can reveal it in folder:</span>';
        if (openBtn) openBtn.textContent = '🔍 Reveal in Folder';
    } else {
        if (promptEl) promptEl.textContent = 'Would you like to open the file now?';
        if (openBtn) openBtn.textContent = '📂 Open File';
    }

    // store path for open button
    modal.setAttribute('data-filepath', filepath);
    modal.style.display = 'flex';

    // In web mode, auto-trigger browser download to client device
    if (filepath && typeof window.triggerBrowserDownload === 'function') {
        window.triggerBrowserDownload(filepath);
    }
}

function closeExportDoneModal() {
    var modal = document.getElementById('export-done-modal');
    if (modal) modal.style.display = 'none';
}

async function openExportedFile() {
    var modal = document.getElementById('export-done-modal');
    var filepath = modal ? modal.getAttribute('data-filepath') : '';
    if (filepath) {
        try { await pywebview.api.open_file(filepath); } catch(e) {}
    }
    closeExportDoneModal();
}

async function openExportedFolder() {
    var modal = document.getElementById('export-done-modal');
    var filepath = modal ? modal.getAttribute('data-filepath') : '';
    if (filepath) {
        try {
            if (window.pywebview && pywebview.api && pywebview.api.open_folder) {
                await pywebview.api.open_folder(filepath);
            } else if (window.pywebview && pywebview.api && pywebview.api.open_file) {
                await pywebview.api.open_file(filepath);
            }
        } catch(e) {}
    }
    closeExportDoneModal();
}

// ── Indian Currency Formatting ───────────────────────────────
function formatIndianCurrency(num) {
    if (num === null || num === undefined || isNaN(num)) return '₹0';
    num = Math.abs(Number(num));
    if (num >= 10000000) return '₹' + (num / 10000000).toFixed(2) + ' Cr';
    if (num >= 100000)   return '₹' + (num / 100000).toFixed(2) + ' L';
    return '₹' + num.toLocaleString('en-IN', { maximumFractionDigits: 0 });
}


function formatIndianNumber(num) {
    if (num === null || num === undefined || isNaN(num)) return '0';
    return Number(num).toLocaleString('en-IN');
}

// ── KPI Card HTML ────────────────────────────────────────────
function createKPICard(label, value, icon) {
    icon = icon || '';
    return '<div class="kpi-card">' +
        '<div class="kpi-label">' + icon + ' ' + label + '</div>' +
        '<div class="kpi-value">' + value + '</div>' +
        '</div>';
}

// ── Virtual Scroll Data Table ────────────────────────────────
var _tableData = { columns: [], rows: [], masterRows: [], options: {}, containerId: '', globalSearch: '' };
var _sortCol   = -1;
var _sortAsc   = true;
var _sortStack = [];  // Multi-column sort: [{ colIndex: 0, colName: 'col', asc: true }]
var _vsState   = {};  // keyed by containerId
var _tableFilters = {}; // keyed by containerId -> { [colName]: filterObj }

var VS_ROW_HEIGHT = 34;   // px — default 1080p height
function getVsRowHeight() {
    return (window.innerHeight <= 820 || window.innerWidth <= 1440) ? 30 : 34;
}
var VS_BUFFER     = 75;   // extra rows above/below visible viewport for hysteresis buffer (75 rows ~ 2,550px)
var VS_THRESHOLD  = 28;   // re-render only when visible rows get within 28 rows of buffer boundary
var _inCurrencyFmt = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 2 });

function _isNameCol(col) {
    if (!col) return false;
    var c = col.toLowerCase();
    return c.includes('party') || c.includes('name') || c.includes('benef') ||
           c.includes('vendor') || c.includes('payee') || c.includes('firm');
}

function _isAccountCol(col) {
    if (!col) return false;
    var c = col.toLowerCase().replace(/[^a-z0-9]/g, '');
    return c === 'accountno' || c === 'account' || c === 'accno' || 
           c === 'bankaccount' || c === 'beneficiaryaccountno' || c === 'bankaccno';
}

// ── Excel-style AutoFit column width calculator ───────────────
function _computeColWidths(columns, rows, options) {
    var widths = {};
    var sampleSize = Math.min(rows.length, 100); // Sample exactly 100 rows like PySide6
    var sample = rows.slice(0, sampleSize);

    columns.forEach(function(col) {
        var cleanCol = col.replace("  ▲", "").replace("  ▼", "").replace("  [🔍]", "").trim();
        var cLower = cleanCol.toLowerCase();

        // Keep party name column fixed at 220px as requested
        if (cLower.indexOf('party') !== -1 || cLower.indexOf('name') !== -1 || 
            cLower.indexOf('benef') !== -1 || cLower.indexOf('vendor') !== -1 || 
            cLower.indexOf('payee') !== -1 || cLower.indexOf('firm') !== -1) {
            widths[col] = 220;
            return;
        }

        if (cLower === 'source_file' || cLower === 'raw_file' || cLower === 'source file' || cLower === 'raw file' || cLower === 'raw paybill file') {
            widths[col] = 160;
            return;
        }

        // Special folder indicator columns if any
        if (cleanCol === "📁" || cleanCol === "e") {
            widths[col] = 35;
            return;
        }

        // Fit at least the header text length
        var maxLen = cleanCol.length;
        
        // Scan data values to find the longest string
        for (var i = 0; i < sample.length; i++) {
            var val = sample[i][col];
            if (val === null || val === undefined) continue;
            
            var strVal = String(val).trim();
            // If it is a numeric amount column, format it exactly like displayed in table cell
            if (typeof val === 'number' && !isNaN(val)) {
                var cl = col.toLowerCase();
                if (cl.includes('amount') || cl.includes('paid') || cl.includes('sum')) {
                    strVal = Number(val).toLocaleString('en-IN', { maximumFractionDigits: 2 });
                }
            }
            if (strVal.length > maxLen) {
                maxLen = strVal.length;
            }
        }

        // PySide6 formula: max_len * 8 + 15
        var w = maxLen * 8 + 15;

        // Clamp widths between 80px min and 300px max
        if (w < 80) w = 80;
        if (w > 300) w = 300;
        widths[col] = w;
    });

    return widths;
}

function getColumnGroup(colName) {
    if (!colName) return null;
    var name = colName.toLowerCase().replace(/[^a-z0-9]/g, '');
    
    var paymentCols = [
        'basicpay', 'da', 'gradepay', 'gradepaypayment', 'tribalareaall', 'constitall', 'hra', 
        'medicalallowance', 'otherall', 'npa', 'citycompensatoryallowance', 'specialpay',
        'convallforphycha', 'convall', 'fixedta', 'sumptuaryall', 'medicalreimbursement',
        'pponpay', 'irjudicial', 'homeorderly', 'domestichelpallowance', 'medicalallowancesjudicial',
        'specialpayforadministrativework', 'concurrentchargesallowances', 'npsgovtcontrtd', 'grosssalary'
    ];
    
    var agDeductCols = [
        'vehiclerentrecov', 'traveladv', 'hbaadv', 'ttadv', 'hbaint', 'ltc',
        'gpf', 'dpf', 'aisgpf', 'vehicleadvancerecovery', 'gpfadvrecov',
        'computeradvrecov', 'solarcookeradvrecov', 'festadvrecov', 'medicaladvrecov',
        'grainadvrecov', 'payadvrecov', 'festivaladvanceintrest', 'dpfadvancerecovery',
        'totalagdeduction'
    ];
    
    var trsDeductCols = [
        'hrr', 'otherrecoveries', 'courtdeduction', 'relieffund', 'incometax',
        'professtax', 'fbf', 'gisallindia', 'gisallindia', 'gis', 'npsemployeecontri',
        'totaltreasurydeduction'
    ];
    
    if (paymentCols.indexOf(name) !== -1) return 'payment';
    if (agDeductCols.indexOf(name) !== -1) return 'ag';
    if (trsDeductCols.indexOf(name) !== -1) return 'trs';
    return null;
}

// ── Universal Date Formatter (DD/MM/YYYY) ─────────────────────
function formatDateDisplay(val) {
    if (val === null || val === undefined) return '';
    var s = String(val).trim();
    if (!s || s === 'None' || s === 'null' || s === 'nan' || s === 'NaT') return '';

    // 1. Matches ISO YYYY-MM-DD (e.g. 2026-09-07 or 2026-09-07 00:00:00)
    var mIso = s.match(/^(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})(?:[\sT].*)?$/);
    if (mIso) {
        var y = mIso[1];
        var m = ('0' + mIso[2]).slice(-2);
        var d = ('0' + mIso[3]).slice(-2);
        return d + '/' + m + '/' + y;
    }

    // 2. Matches DD-MM-YYYY (e.g. 07-09-2026) -> convert to DD/MM/YYYY
    var mDmY = s.match(/^(\d{1,2})-(\d{1,2})-(\d{4})(?:[\sT].*)?$/);
    if (mDmY) {
        var d = ('0' + mDmY[1]).slice(-2);
        var m = ('0' + mDmY[2]).slice(-2);
        var y = mDmY[3];
        return d + '/' + m + '/' + y;
    }

    // 3. Matches DD/MM/YYYY (e.g. 7/9/2026) -> ensure 2-digit padding
    var mSlash = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:[\sT].*)?$/);
    if (mSlash) {
        var d = ('0' + mSlash[1]).slice(-2);
        var m = ('0' + mSlash[2]).slice(-2);
        var y = mSlash[3];
        return d + '/' + m + '/' + y;
    }

    return s;
}
window.formatDateDisplay = formatDateDisplay;

function _isDateStr(val) {
    if (!val) return false;
    var s = String(val).trim();
    return /^\d{4}[-/]\d{1,2}[-/]\d{1,2}/.test(s) || /^\d{1,2}[-/]\d{1,2}[-/]\d{4}/.test(s);
}

function _parseDateToTime(val) {
    if (!val) return 0;
    var s = String(val).trim();
    var mIso = s.match(/^(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})/);
    if (mIso) {
        return new Date(parseInt(mIso[1], 10), parseInt(mIso[2], 10) - 1, parseInt(mIso[3], 10)).getTime();
    }
    var mDmY = s.match(/^(\d{1,2})[-\/](\d{1,2})[-\/](\d{4})/);
    if (mDmY) {
        return new Date(parseInt(mDmY[3], 10), parseInt(mDmY[2], 10) - 1, parseInt(mDmY[1], 10)).getTime();
    }
    var t = Date.parse(s);
    return isNaN(t) ? 0 : t;
}

// ── Public entry point ────────────────────────────────────────
function renderDataTable(containerId, columns, rows, options) {
    options = options || {};
    
    // Assign unique row IDs once when rendering data table
    rows.forEach(function(row, idx) {
        if (row._row_id === undefined) {
            row._row_id = 'rid_' + idx;
        }
    });

    if (!_tableFilters[containerId] || !options.preserveFilters) {
        _tableFilters[containerId] = {};
    }
    
    _tableData = {
        columns: columns,
        masterRows: rows.slice(),
        rows: rows.slice(),
        options: options,
        containerId: containerId,
        globalSearch: ''
    };
    _sortCol = -1;
    _sortAsc = true;
    _sortStack = [];
    _initVirtualTable(containerId, columns, rows, options);
}

// ── Pre-compile column metadata once to eliminate per-cell loops/regexes during scroll ──
function _compileColMeta(columns, accountColIndex, stickyLeftAcc) {
    return columns.map(function(col, cIdx) {
        var isAcc = (cIdx === accountColIndex);
        var group = getColumnGroup(col);
        var groupStyle = '';
        if (group === 'payment') groupStyle = 'background: rgba(16, 185, 129, 0.02) !important;';
        else if (group === 'ag') groupStyle = 'background: rgba(245, 158, 11, 0.02) !important;';
        else if (group === 'trs') groupStyle = 'background: rgba(239, 68, 68, 0.02) !important;';

        var stickyStyle = isAcc ? ('left:' + stickyLeftAcc + 'px;') : '';
        var combinedStyle = [stickyStyle, groupStyle].filter(Boolean).join(' ');
        var styleStr = combinedStyle ? (' style="' + combinedStyle + '"') : '';
        var stickyClass = isAcc ? ' vs-sticky-col-acc' : '';

        var colLower = col.toLowerCase();
        var isDate = colLower.includes('date') || colLower === 'earliest_date' || colLower === 'latest_date' || colLower === 'from_date' || colLower === 'to_date' || colLower === 'voucher_date';
        var isDev = colLower.includes('deviation') || colLower.includes('pct') || colLower.includes('percent') || colLower.includes('share');
        var isDiff = colLower === 'net_difference' || colLower === 'difference';
        var isAmt = colLower.includes('amount') || colLower.includes('paid') || colLower.includes('sum') || colLower.includes('salary') || colLower.includes('gross') || colLower.includes('deduction') || colLower.includes('variance');
        var isRisk = colLower.includes('risk') || colLower.includes('severity');
        var isStatus = colLower.includes('status') || colLower.includes('verification') || colLower.includes('result') || colLower.includes('verify') || colLower.includes('match');
        var isBillType = colLower.includes('bill type') || colLower.includes('bill_type') || colLower.includes('billtype');
        var isRawFile = colLower === 'source_file' || colLower === 'raw_file' || colLower === 'source file' || colLower === 'raw file' || colLower === 'raw paybill file';

        return {
            name: col,
            cIdx: cIdx,
            isAcc: isAcc,
            stickyClass: stickyClass,
            styleStr: styleStr,
            isDate: isDate,
            isDev: isDev,
            isDiff: isDiff,
            isAmt: isAmt,
            isRisk: isRisk,
            isStatus: isStatus,
            isBillType: isBillType,
            isRawFile: isRawFile
        };
    });
}

function _normalizeGroupKeyParts(gv, options, row) {
    var dispVal = row._group_display;
    var gKey = row._group_key;
    if (gKey) {
        return { gKey: gKey, dispVal: dispVal || gv };
    }
    var cleanGv = String(gv).trim().replace(/[\s\-]+/g, '').replace(/\.0+$/, '');
    if (!cleanGv) cleanGv = String(gv);
    gKey = cleanGv;
    if (options && options.groupUniqueCol && row[options.groupUniqueCol] !== undefined) {
        var uniqueVal = row[options.groupUniqueCol];
        var rawStr = String(uniqueVal === null || uniqueVal === undefined ? '' : uniqueVal).trim();
        var numAmt = parseFloat(rawStr.replace(/,/g, '').replace(/₹/g, '').trim());
        var amtKey = !isNaN(numAmt)
            ? (Math.abs(numAmt - Math.round(numAmt)) < 1e-6 ? String(Math.round(numAmt)) : numAmt.toFixed(2))
            : rawStr;
        gKey = cleanGv + "_" + amtKey;
        if (!dispVal && rawStr !== "") {
            var fmtAmt = !isNaN(numAmt)
                ? ('₹' + (numAmt % 1 === 0 ? numAmt.toLocaleString('en-IN') : numAmt.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})))
                : String(uniqueVal);
            dispVal = gv + ' | ' + fmtAmt;
        }
    }
    return { gKey: gKey, dispVal: dispVal || gv };
}

// ── Virtual table initialiser ─────────────────────────────────
function _initVirtualTable(containerId, columns, rows, options, prevCheckStates) {
    var container = document.getElementById(containerId);
    if (!container) return;

    var colSpan  = columns.length + (options.checkboxes ? 2 : 1) + (options.showEpayIcon ? 1 : 0);
    var groupCol = options.groupByCol || null;
    
    // 1. Pre-process rows into flat virtual items list
    var items = [];
    var groupChildren = {}; // groupValue -> array of original row indices

    if (groupCol) {
        rows.forEach(function(row, idx) {
            var gv = row[groupCol];
            if (gv === undefined || gv === null || gv === "") gv = "Unknown Group";
            
            var gkInfo = _normalizeGroupKeyParts(gv, options, row);
            var gKey = gkInfo.gKey;
            var dispVal = gkInfo.dispVal;
            
            if (!groupChildren[gKey]) {
                groupChildren[gKey] = [];
                // Add Group Header Row item
                items.push({
                    isGroupHeader: true,
                    groupValue: gKey,
                    rawAccount: gv,
                    displayValue: dispVal
                });
            }
            groupChildren[gKey].push(idx);
            
            // Add Data Row item
            items.push({
                isGroupHeader: false,
                data: row,
                originalIndex: idx
            });
        });
    } else {
        rows.forEach(function(row, idx) {
            items.push({
                isGroupHeader: false,
                data: row,
                originalIndex: idx
            });
        });
    }

    if (!options.defaultColumns && columns && columns.length > 0) {
        options.defaultColumns = columns.slice();
    }

    var savedOrder = _getCustomColOrder(containerId);
    if (savedOrder && Array.isArray(savedOrder) && savedOrder.length > 0) {
        var orderedCols = [];
        savedOrder.forEach(function(sc) {
            if (columns.indexOf(sc) !== -1 && orderedCols.indexOf(sc) === -1) {
                orderedCols.push(sc);
            }
        });
        columns.forEach(function(c) {
            if (orderedCols.indexOf(c) === -1) {
                orderedCols.push(c);
            }
        });
        if (orderedCols.length > 0) {
            columns = orderedCols;
        }
    }

    var colWidths = _computeColWidths(columns, rows, options);

    // Build colgroup shared by header and body tables
    var cg = '<colgroup>';
    if (options.checkboxes) cg += '<col style="width:36px;min-width:36px">';
    cg += '<col style="width:44px;min-width:44px">';
    if (options.showEpayIcon) cg += '<col style="width:36px;min-width:36px">';
    columns.forEach(function(col) {
        var w = colWidths[col] + 'px';
        cg += '<col style="width:' + w + ';min-width:' + w + '">';
    });
    cg += '</colgroup>';

    // Identify Account No column for sticky pinning if present at position 0
    var accountColIndex = (columns.length > 0 && _isAccountCol(columns[0])) ? 0 : -1;

    var stickyLeftCb = 0;
    var stickyLeftSr = options.checkboxes ? 36 : 0;
    var stickyLeftEpay = stickyLeftSr + 44;
    var stickyLeftAcc = stickyLeftSr + 44 + (options.showEpayIcon ? 36 : 0);

    var colMeta = _compileColMeta(columns, accountColIndex, stickyLeftAcc);

    // Build the container HTML with a single table
    // vs-scroll-area is the main scroll container
    container.innerHTML =
        '<div class="vs-scroll-area" id="' + containerId + '-scroll" style="flex:1; min-height:0; overflow:auto; position:relative;">' +
            '<table class="data-table" id="' + containerId + '-table" style="table-layout:fixed; width:max-content; min-width:100%; border-collapse:collapse; margin:0;">' +
                cg +
                '<thead>' +
                    '<tr class="vs-sticky-header">' +
                        (options.checkboxes ? '<th class="vs-sticky-col-cb" style="left:' + stickyLeftCb + 'px;"><input type="checkbox" id="' + containerId + '-select-all-cb" onchange="toggleAllCheckboxes(this.checked, \'' + containerId + '\')"></th>' : '') +
                        '<th class="vs-sticky-col-sr" style="left:' + stickyLeftSr + 'px;">Sr</th>' +
                        (options.showEpayIcon ? '<th class="vs-sticky-col-sr" style="text-align:center; left:' + stickyLeftEpay + 'px;" title="Voucher Download Status">Vch</th>' : '') +
                        columns.map(function(col, i) {
                            var sortClass = (_sortCol === i) ? (_sortAsc ? ' sort-asc' : ' sort-desc') : '';
                            var sortBadge = '';
                            if (_sortStack.length > 1) {
                                for (var s = 0; s < _sortStack.length; s++) {
                                    if (_sortStack[s].colIndex === i) {
                                        sortBadge = ' <span class="sort-priority-badge">' + (s + 1) + '</span>';
                                        break;
                                    }
                                }
                            }
                            var filterBadge = '';
                            if (_tableFilters[containerId] && _tableFilters[containerId][col]) {
                                sortClass += ' has-col-filter';
                                var fDesc = _describeColFilter(_tableFilters[containerId][col]);
                                filterBadge = ' <span class="col-filter-badge" title="' + _escHtml(fDesc) + '" onclick="openColHeaderMenu(event, \'' + containerId + '\', ' + i + '); event.stopPropagation();">🔍</span>';
                            }
                            var stickyClass = '';
                            var stickyStyle = '';
                            if (i === accountColIndex) {
                                stickyClass = ' vs-sticky-col-acc';
                                stickyStyle = 'left:' + stickyLeftAcc + 'px;';
                            }
                            var groupStyle = (col === groupCol) ? 'color:var(--accent);font-weight:700;' : '';
                            var totalStyle = [stickyStyle, groupStyle].filter(Boolean).join(' ');
                            var styleAttr = totalStyle ? ' style="' + totalStyle + '"' : '';
                            var headerTitle = (col.toLowerCase() === 'source_file' || col.toLowerCase() === 'raw_file' || col.toLowerCase() === 'source file' || col.toLowerCase() === 'raw file') ? 'Raw File' : col;
                            return '<th class="' + sortClass + stickyClass + '"' + styleAttr +
                                   ' draggable="true"' +
                                   ' ondragstart="_onColHeaderDragStart(event, \'' + containerId + '\', ' + i + ')"' +
                                   ' ondragover="_onColHeaderDragOver(event, \'' + containerId + '\', ' + i + ')"' +
                                   ' ondragleave="_onColHeaderDragLeave(event)"' +
                                   ' ondragend="_onColHeaderDragEnd(event)"' +
                                   ' ondrop="_onColHeaderDrop(event, \'' + containerId + '\', ' + i + ')"' +
                                   ' onclick="sortTableCol(' + i + ', event)"' +
                                   ' oncontextmenu="openColHeaderMenu(event, \'' + containerId + '\', ' + i + '); return false;"' +
                                   ' title="Click to sort, Drag to reorder, Right-click for options">' +
                                   '<span class="th-content" style="display:inline-flex; align-items:center; gap:4px; pointer-events:none;">' +
                                   _escHtml(headerTitle) + sortBadge + filterBadge +
                                   '</span></th>';
                        }).join('') +
                    '</tr>' +
                '</thead>' +
                '<tbody id="' + containerId + '-tbody">' +
                    // Filled by _vsRender
                '</tbody>' +
            '</table>' +
        '</div>';

    // Register scroll event on the scroll area
    var scrollEl = document.getElementById(containerId + '-scroll');
    if (scrollEl) {
        var scrollDebounceTimer = null;
        scrollEl.addEventListener('scroll', function() {
            if (!scrollEl.classList.contains('vs-scrolling')) {
                scrollEl.classList.add('vs-scrolling');
            }
            if (scrollDebounceTimer) clearTimeout(scrollDebounceTimer);
            scrollDebounceTimer = setTimeout(function() {
                scrollEl.classList.remove('vs-scrolling');
            }, 90);

            _vsScheduleRender(containerId);
            var state = _vsState[containerId];
            if (state && state.onReachEnd && !state.isLoadingMore) {
                var total = state.totalRows || 0;
                if (total > state.rows.length) {
                    if (scrollEl.scrollTop + scrollEl.clientHeight >= scrollEl.scrollHeight - 350) {
                        state.isLoadingMore = true;
                        state.onReachEnd();
                    }
                }
            }
        }, { passive: true });
    }

    // Determine all valid columns genuinely available in the current dataset
    var availableKeys = {};
    if (rows && rows.length > 0) {
        var sampleLimit = Math.min(rows.length, 10);
        for (var si = 0; si < sampleLimit; si++) {
            var sample = rows[si];
            if (sample) {
                for (var k in sample) {
                    if (sample.hasOwnProperty(k) && k && k.charAt(0) !== '_') {
                        availableKeys[k] = true;
                    }
                }
            }
        }
    }
    (columns || []).forEach(function(c) {
        if (c && c.charAt(0) !== '_') availableKeys[c] = true;
    });
    if (options && Array.isArray(options.allColumns)) {
        options.allColumns.forEach(function(c) {
            if (c && c.charAt(0) !== '_') availableKeys[c] = true;
        });
    }

    var prevAllColumns = (_vsState[containerId] && _vsState[containerId].allColumns) ? _vsState[containerId].allColumns : null;
    var validAllColumns = [];
    if (prevAllColumns && Array.isArray(prevAllColumns)) {
        prevAllColumns.forEach(function(c) {
            if (availableKeys[c] && validAllColumns.indexOf(c) === -1) {
                validAllColumns.push(c);
            }
        });
    }
    (columns || []).forEach(function(c) {
        if (availableKeys[c] && validAllColumns.indexOf(c) === -1) {
            validAllColumns.push(c);
        }
    });
    for (var ak in availableKeys) {
        if (validAllColumns.indexOf(ak) === -1) {
            validAllColumns.push(ak);
        }
    }

    _vsState[containerId] = {
        columns: columns,
        colMeta: colMeta,
        allColumns: validAllColumns,
        rows: rows,
        items: items,
        groupChildren: groupChildren,
        groupCheckedCache: {},
        options: options,
        totalRows: (options && options.totalRows !== undefined) ? options.totalRows : rows.length,
        onReachEnd: (options && options.onReachEnd) ? options.onReachEnd : null,
        isLoadingMore: false,
        colSpan: colSpan,
        groupCol: groupCol,
        accountColIndex: accountColIndex,
        stickyLeftCb: stickyLeftCb,
        stickyLeftSr: stickyLeftSr,
        stickyLeftEpay: stickyLeftEpay,
        stickyLeftAcc: stickyLeftAcc,
        startIdx: -1,
        endIdx: -1,
        renderedStart: -1,
        renderedEnd: -1,
        checkStates: (options && options.checkStates !== undefined) ? Object.assign({}, options.checkStates) : (prevCheckStates || {}),
        rafId: null
    };

    if (options.checkboxes) {
        rows.forEach(function(row, rIdx) {
            if (row._row_id === undefined) {
                row._row_id = 'rid_' + rIdx;
            }
            if (_vsState[containerId].checkStates[row._row_id] === undefined) {
                _vsState[containerId].checkStates[row._row_id] = false;
            }
        });
    }

    _vsRender(containerId);
    if (options.checkboxes) {
        _updateSelectionDock(containerId);
    }
}

// ── Append streaming rows to virtual scroll table ──────────────
function appendDataTableRows(containerId, newRows, newTotalRows) {
    var state = _vsState[containerId];
    if (!state || !newRows || newRows.length === 0) return;

    state.isLoadingMore = false;
    if (newTotalRows !== undefined && newTotalRows !== null) {
        state.totalRows = newTotalRows;
    }

    var allWereChecked = isAllVsRowsChecked(containerId);
    var startIdx = state.rows.length;
    var groupCol = state.groupCol;
    var options = state.options;

    newRows.forEach(function(row, rIdx) {
        var origIdx = startIdx + rIdx;
        if (row._row_id === undefined) {
            row._row_id = 'rid_' + origIdx;
        }
        if (state.checkStates[row._row_id] === undefined) {
            state.checkStates[row._row_id] = allWereChecked;
        }
        state.rows.push(row);

        if (groupCol) {
            var gv = row[groupCol];
            if (gv === undefined || gv === null || gv === "") gv = "Unknown Group";
            var gkInfo = _normalizeGroupKeyParts(gv, options, row);
            var gKey = gkInfo.gKey;
            var dispVal = gkInfo.dispVal;

            if (!state.groupChildren[gKey]) {
                state.groupChildren[gKey] = [];
                state.items.push({
                    isGroupHeader: true,
                    groupValue: gKey,
                    rawAccount: gv,
                    displayValue: dispVal
                });
            }
            state.groupChildren[gKey].push(origIdx);
            state.items.push({
                isGroupHeader: false,
                data: row,
                originalIndex: origIdx
            });
        } else {
            state.items.push({
                isGroupHeader: false,
                data: row,
                originalIndex: origIdx
            });
        }
    });

    if (_tableData && _tableData.containerId === containerId) {
        if (!_tableData.masterRows) {
            _tableData.masterRows = state.rows.slice();
        } else {
            newRows.forEach(function(r) { _tableData.masterRows.push(r); });
        }
        _tableData.rows = state.rows;
    }

    state.startIdx = -1;
    state.endIdx = -1;
    state.renderedStart = -1;
    state.renderedEnd = -1;
    state.groupCheckedCache = {};
    _vsRender(containerId);
    if (options.checkboxes) {
        _updateSelectionDock(containerId);
    }
}

function setDataTableLoadingMore(containerId, isLoading) {
    var state = _vsState[containerId];
    if (state) state.isLoadingMore = !!isLoading;
}

// ── rAF throttle ──────────────────────────────────────────────
function _vsScheduleRender(containerId) {
    var state = _vsState[containerId];
    if (!state || state.rafId) return;
    state.rafId = requestAnimationFrame(function() {
        state.rafId = null;
        _vsRender(containerId);
    });
}

// ── Core render with buffer hysteresis windowing & pre-compiled cell rendering ──
function _vsRender(containerId) {
    var state = _vsState[containerId];
    if (!state) return;

    var scrollEl = document.getElementById(containerId + '-scroll');
    if (!scrollEl) return;

    var items = state.items;
    var total = items.length;
    if (total === 0) {
        state.renderedStart = -1;
        state.renderedEnd = -1;
        state.startIdx = -1;
        state.endIdx = -1;
        var tbody = document.getElementById(containerId + '-tbody');
        if (tbody) {
            tbody.innerHTML = '<tr><td colspan="' + (state.colSpan || 12) + '" style="text-align:center; padding:36px 16px; color:var(--text-muted); font-size:13px;"><div style="display:flex; flex-direction:column; align-items:center; gap:8px;"><span style="font-size:24px; opacity:0.6;">🔍</span><span>No matching records found for this filter</span></div></td></tr>';
        }
        return;
    }

    var scrollTop  = scrollEl.scrollTop;
    var viewHeight = scrollEl.clientHeight || 400;

    var rowHeight  = (typeof getVsRowHeight === 'function') ? getVsRowHeight() : VS_ROW_HEIGHT;
    var firstVisible = Math.floor(scrollTop / rowHeight);
    var lastVisible  = Math.ceil((scrollTop + viewHeight) / rowHeight);

    // Buffer Hysteresis Windowing:
    // If the visible viewport is safely inside our rendered window, do NOT touch the DOM!
    // The native browser compositor handles continuous scrolling at 60-120 FPS.
    var isSafeTop = (state.renderedStart === 0) ? (firstVisible >= 0) : (firstVisible >= state.renderedStart + VS_THRESHOLD);
    var isSafeBot = (state.renderedEnd === total - 1) ? (lastVisible <= total - 1) : (lastVisible <= state.renderedEnd - VS_THRESHOLD);

    if (state.renderedStart !== undefined && state.renderedStart >= 0 && isSafeTop && isSafeBot) {
        return;
    }

    var startIdx = Math.max(0, firstVisible - VS_BUFFER);
    var endIdx   = Math.min(total - 1, lastVisible + VS_BUFFER);

    state.renderedStart = startIdx;
    state.renderedEnd   = endIdx;
    state.startIdx      = startIdx;
    state.endIdx        = endIdx;

    // Calculate spacer heights
    var spacerTopHeight = startIdx * rowHeight;
    var spacerBotHeight = (total - endIdx - 1) * rowHeight;

    var options       = state.options;
    var columns       = state.columns;
    var colMeta       = state.colMeta || _compileColMeta(columns, state.accountColIndex, state.stickyLeftAcc);
    var hasCheckboxes = !!options.checkboxes;
    var checkStates   = state.checkStates || {};
    var groupCheckedCache = state.groupCheckedCache || (state.groupCheckedCache = {});

    var html = '';
    
    // 1. Top Spacer Row (no border, zero font/line-height to eliminate subpixel shift)
    if (spacerTopHeight > 0) {
        html += '<tr class="vs-spacer" style="height:' + spacerTopHeight + 'px; border:none;"><td colspan="' + state.colSpan + '" style="height:' + spacerTopHeight + 'px; padding:0; border:none; background:transparent; line-height:0; font-size:0;"><div style="height:' + spacerTopHeight + 'px; min-height:' + spacerTopHeight + 'px; overflow:hidden;"></div></td></tr>';
    }

    // 2. Visible Rows
    for (var idx = startIdx; idx <= endIdx; idx++) {
        var item = items[idx];
        
        if (item.isGroupHeader) {
            // Group Header Row
            var gv_str = String(item.groupValue);
            var grpCache = groupCheckedCache[gv_str];
            var allChecked, anyChecked;
            if (grpCache !== undefined) {
                allChecked = grpCache.all;
                anyChecked = grpCache.any;
            } else {
                var children = state.groupChildren[gv_str] || [];
                allChecked = true;
                anyChecked = false;
                for (var cIdx = 0; cIdx < children.length; cIdx++) {
                    var childRow = state.rows[children[cIdx]];
                    var chk = childRow && checkStates[childRow._row_id] === true;
                    if (chk) {
                        anyChecked = true;
                    } else {
                        allChecked = false;
                    }
                    if (anyChecked && !allChecked) break;
                }
                grpCache = { all: allChecked, any: anyChecked };
                groupCheckedCache[gv_str] = grpCache;
            }
            
            var chkd = allChecked ? 'checked' : '';
            var indeterminate = anyChecked && !allChecked ? 'data-indeterminate="true"' : '';
            
            var groupVal = String(item.groupValue !== undefined ? item.groupValue : '');
            var dispVal = String(item.displayValue !== undefined ? item.displayValue : groupVal);
            var cleanLabel = dispVal;
            if (cleanLabel && !cleanLabel.toLowerCase().startsWith('account') && !cleanLabel.toLowerCase().startsWith('group')) {
                cleanLabel = 'Account: ' + cleanLabel;
            }
            var entriesCount = (state.groupChildren[gv_str] || []).length;
            var entriesSuffix = entriesCount === 1 ? (options.isSummary ? '1 distinct entry' : '1 record') : (entriesCount + (options.isSummary ? ' distinct entries' : ' records'));

            html += '<tr class="group-header" style="height:' + VS_ROW_HEIGHT + 'px; background: rgba(59, 130, 246, 0.12); cursor:pointer; border-top: 1px solid rgba(59, 130, 246, 0.25); border-bottom: 1px solid rgba(59, 130, 246, 0.15);" onclick="_vsOnGroupHeaderClick(event, \'' + containerId + '\', ' + idx + ')">';
            if (hasCheckboxes) {
                html += '<td class="vs-sticky-col-cb" style="left:' + state.stickyLeftCb + 'px;"><input type="checkbox" ' + chkd + ' ' + indeterminate + ' onchange="_vsCheckChange(\'' + containerId + '\',' + idx + ',this.checked)"></td>';
            }
            html += '<td colspan="' + (state.colSpan - (hasCheckboxes ? 1 : 0)) + '" style="font-weight:600; color:var(--accent); text-align:left; user-select:none;">';
            html += '<div style="display:inline-flex; align-items:center; gap:8px;">';
            html += '<span class="group-folder-btn" title="Click to open voucher folder for this account" onclick="event.stopPropagation(); _vsOpenAccountFolder(\'' + _escHtml(item.rawAccount || groupVal).replace(/'/g, "\\'") + '\')" style="cursor:pointer; display:inline-flex; align-items:center; gap:6px; padding:2px 8px; border-radius:4px; transition:all 0.15s ease;" onmouseover="this.style.background=\'rgba(59,130,246,0.22)\'; this.style.transform=\'scale(1.02)\'" onmouseout="this.style.background=\'transparent\'; this.style.transform=\'none\'">';
            html += '📁 <span style="text-decoration:underline dotted; text-underline-offset:3px; font-weight:700;">' + _escHtml(cleanLabel) + '</span>';
            html += '</span>';
            html += '<span style="font-size:11px; font-weight:600; color:var(--text-secondary); background:rgba(255,255,255,0.08); padding:1px 8px; border-radius:10px; border:1px solid rgba(255,255,255,0.06);">' + entriesSuffix + '</span>';
            html += '<span style="font-size:11px; font-weight:normal; color:var(--text-muted); opacity:0.85;">(Click row to select group)</span>';
            html += '</div>';
            html += '</td>';
            html += '</tr>';
        } else {
            // Normal Data Row
            var row = item.data;
            var originalIndex = item.originalIndex;
            
            var isSelected = (state.selectedRowIndex === originalIndex);
            var selectedCls = isSelected ? ' selected-table-row' : '';
            var rowClass = '';
            var cTag = (row['Color Tag'] || row['COLOR TAG'] || row['color_tag'] || '').toString().toLowerCase();
            var epayStatus = (row['E-Pay Status'] || row['E-PAY STATUS'] || row['epay_status'] || '').toString().toLowerCase();
            var riskLevel = (row['Risk_Level'] || row['Risk Level'] || row['Risk'] || '').toString().toLowerCase();
            var bType = (row['Bill_Type'] || row['BILL_TYPE'] || row['bill_type'] || row['Payment_Mode'] || '').toString().toLowerCase();

            var billCls = '';
            if (bType) {
                if (bType.includes('fvc') || bType.includes('contingent') || bType.includes('f.v.c') || bType.includes('fvc bill')) {
                    billCls = ' row-bill-fvc';
                } else if (bType.includes('pay bill') || bType === 'pay' || bType.includes('salary') || bType.includes('वेतन') || bType.includes('arrear')) {
                    billCls = ' row-bill-pay';
                } else if (bType.includes('ta ') || bType.includes('ta_') || bType === 'ta' || bType.includes('travel') || bType.includes('t.a')) {
                    billCls = ' row-bill-ta';
                } else if (bType.includes('medical') || bType.includes('med ')) {
                    billCls = ' row-bill-medical';
                } else if (bType.includes('gpf') || bType.includes('dpf')) {
                    billCls = ' row-bill-gpf';
                } else if (bType.includes('pension') || bType.includes('gratuity') || bType.includes('cvp') || bType.includes('dcrg')) {
                    billCls = ' row-bill-pension';
                } else if (bType.includes('scholarship') || bType.includes('grant') || bType.includes('stipend')) {
                    billCls = ' row-bill-grant';
                } else if (bType.includes('refund') || bType.includes('gst')) {
                    billCls = ' row-bill-refund';
                } else if (bType.includes('adv') || bType.includes('advance') || bType.includes('advnc')) {
                    billCls = ' row-bill-advance';
                } else if (bType.includes('mptc')) {
                    billCls = ' row-bill-mptc';
                } else if (bType.includes('1-st') || bType.includes('1st') || bType.includes('first')) {
                    billCls = ' row-bill-first';
                } else if (bType.includes('work')) {
                    billCls = ' row-bill-work';
                } else if (bType.includes('lapse')) {
                    billCls = ' row-bill-lapse';
                }
            }
            
            if (cTag) {
                // E-Payment Analysis Color Tag is authoritative — never override cleared_safe
                // with Risk_Level or substrings like 'fail'/'reject' from "Failed - Cleared Safe".
                if (cTag === 'verified_red' || cTag === 'red' || cTag === 'danger') {
                    rowClass = ' class="row-verified_red' + billCls + selectedCls + '"';
                } else if (cTag === 'cleared_safe' || cTag === 'green' || cTag === 'safe' || cTag === 'cleared') {
                    rowClass = ' class="row-cleared_safe' + billCls + selectedCls + '"';
                } else if (cTag === 'pending' || cTag === 'warning' || cTag === 'amber' || cTag === 'no_record') {
                    rowClass = ' class="row-pending' + billCls + selectedCls + '"';
                } else {
                    rowClass = ' class="row-' + cTag + billCls + selectedCls + '"';
                }
            } else if (epayStatus) {
                // Fallback when only E-Pay Status text is present: color red ONLY for confirmed double payment success.
                if (epayStatus.indexOf('double payment') !== -1 || epayStatus.indexOf('potential fraud') !== -1) {
                    rowClass = ' class="row-verified_red' + billCls + selectedCls + '"';
                } else if (epayStatus.indexOf('cleared safe') !== -1 || epayStatus.indexOf('single payment cleared') !== -1 || epayStatus.indexOf('cleared') !== -1) {
                    rowClass = ' class="row-cleared_safe' + billCls + selectedCls + '"';
                } else if (epayStatus.indexOf('pending') !== -1 || epayStatus.indexOf('no record') !== -1 || epayStatus.indexOf('mismatch') !== -1) {
                    rowClass = ' class="row-pending' + billCls + selectedCls + '"';
                } else {
                    rowClass = ' class="' + (billCls + selectedCls).trim() + '"';
                }
            } else if (riskLevel === 'high' || riskLevel === 'critical') {
                rowClass = ' class="row-verified_red' + billCls + selectedCls + '"';
            } else {
                rowClass = ' class="' + (billCls + selectedCls).trim() + '"';
            }

            html += '<tr data-idx="' + idx + '" data-orig-idx="' + originalIndex + '"' + rowClass + ' style="height:' + rowHeight + 'px" onclick="_vsRowClick(\'' + containerId + '\',' + originalIndex + ',event)" ondblclick="_vsRowDblClick(\'' + containerId + '\',' + originalIndex + ',event)">';

            if (hasCheckboxes) {
                var chkd = checkStates[row._row_id] === true ? 'checked' : '';
                html += '<td class="vs-sticky-col-cb" style="left:' + state.stickyLeftCb + 'px;"><input type="checkbox" ' + chkd + ' onchange="_vsCheckChange(\'' + containerId + '\',' + idx + ',this.checked)"></td>';
            }
            html += '<td class="vs-sticky-col-sr" style="color:var(--text-muted); left:' + state.stickyLeftSr + 'px;">' + (originalIndex + 1) + '</td>';
            if (options.showEpayIcon) {
                html += '<td class="vs-sticky-col-sr" style="text-align:center; padding: 4px 0; overflow: visible; left:' + state.stickyLeftEpay + 'px;">';
                html += '<span class="epay-folder-btn" title="Open Voucher & E-Pay Folder" onclick="event.stopPropagation(); _vsOpenEpayFolder(\'' + containerId + '\',' + originalIndex + ')">';
                html += '📁';
                html += '<span class="epay-folder-badge">E</span>';
                html += '</span>';
                html += '</td>';
            }

            for (var c = 0; c < colMeta.length; c++) {
                var meta = colMeta[c];
                var col = meta.name;
                var val = row[col];
                var cellHtml = '';
                if (val === null || val === undefined) {
                    val = '';
                    cellHtml = '';
                } else if (typeof val === 'number' && !isNaN(val)) {
                    if (meta.isDev) {
                        var devNum = Number(val);
                        var devStr = devNum.toFixed(2) + '%';
                        if (devNum === 0) {
                            cellHtml = '<span style="color:#10b981; font-weight:600;">0.00%</span>';
                        } else if (devNum >= 75) {
                            cellHtml = '<span style="color:#f87171; font-weight:700;">' + devStr + '</span>';
                        } else if (devNum >= 50) {
                            cellHtml = '<span style="color:#fb923c; font-weight:700;">' + devStr + '</span>';
                        } else {
                            cellHtml = '<span style="color:#fbbf24; font-weight:600;">' + devStr + '</span>';
                        }
                    } else if (meta.isDiff) {
                        if (val > 0) {
                            cellHtml = '<span style="color:#f59e0b; font-weight:700;">+' + _inCurrencyFmt.format(val) + '</span>';
                        } else if (val < 0) {
                            cellHtml = '<span style="color:#60a5fa; font-weight:700;">-' + _inCurrencyFmt.format(Math.abs(val)) + '</span>';
                        } else {
                            cellHtml = '<span style="color:#10b981; font-weight:600;">0.00</span>';
                        }
                    } else if (meta.isAmt) {
                        cellHtml = _escHtml(_inCurrencyFmt.format(val));
                    } else if (meta.isDate) {
                        var fDate = formatDateDisplay(val);
                        cellHtml = _escHtml(fDate);
                        val = fDate;
                    } else {
                        val = val.toString();
                        cellHtml = _escHtml(val);
                    }
                } else {
                    var strVal = String(val).trim();
                    if (meta.isDev) {
                        var parsedNum = parseFloat(strVal.replace('%', '').trim());
                        if (!isNaN(parsedNum)) {
                            var devStr = parsedNum.toFixed(2) + '%';
                            if (parsedNum === 0) {
                                cellHtml = '<span style="color:#10b981; font-weight:600;">0.00%</span>';
                            } else if (parsedNum >= 75) {
                                cellHtml = '<span style="color:#f87171; font-weight:700;">' + devStr + '</span>';
                            } else if (parsedNum >= 50) {
                                cellHtml = '<span style="color:#fb923c; font-weight:700;">' + devStr + '</span>';
                            } else {
                                cellHtml = '<span style="color:#fbbf24; font-weight:600;">' + devStr + '</span>';
                            }
                        } else {
                            cellHtml = _escHtml(strVal);
                        }
                    } else if (meta.isRisk) {
                        var valLower = strVal.toLowerCase();
                        if (valLower.includes('high') || valLower.includes('critical')) {
                            cellHtml = '<span class="badge badge-high-risk">' + _escHtml(strVal) + '</span>';
                        } else if (valLower.includes('warn')) {
                            cellHtml = '<span class="badge badge-warning">' + _escHtml(strVal) + '</span>';
                        } else if (valLower.includes('review')) {
                            cellHtml = '<span class="badge badge-review">' + _escHtml(strVal) + '</span>';
                        } else if (valLower.includes('info')) {
                            cellHtml = '<span class="badge badge-info">' + _escHtml(strVal) + '</span>';
                        } else {
                            cellHtml = '<span class="badge badge-primary">' + _escHtml(strVal) + '</span>';
                        }
                    } else if (meta.isStatus) {
                        var valLower = strVal.toLowerCase();
                        if (valLower.includes('red') || valLower.includes('fraud') || valLower.includes('suspicious') || valLower.includes('error') || valLower.includes('no match') || valLower.includes('double') || valLower.includes('duplicate') || valLower.includes('no record') || valLower.includes('no data') || valLower.includes('mismatch')) {
                            cellHtml = '<span class="badge badge-danger">' + _escHtml(strVal) + '</span>';
                        } else if (valLower.includes('clear') || valLower.includes('success') || valLower.includes('safe') || valLower.includes('match') || valLower.includes('yes') || valLower.includes('ok')) {
                            cellHtml = '<span class="badge badge-success">' + _escHtml(strVal) + '</span>';
                        } else if (valLower.includes('pend') || valLower.includes('warn') || valLower.includes('nps') || valLower.includes('blank') || valLower.includes('null')) {
                            cellHtml = '<span class="badge badge-warning">' + _escHtml(strVal) + '</span>';
                        } else {
                            cellHtml = '<span class="badge badge-primary">' + _escHtml(strVal) + '</span>';
                        }
                    } else if (meta.isBillType) {
                        cellHtml = getBillTypeBadge(strVal);
                    } else if (meta.isDate || _isDateStr(strVal)) {
                        var fDate = formatDateDisplay(strVal);
                        cellHtml = _escHtml(fDate);
                        val = fDate;
                    } else if (meta.isRawFile) {
                        if (strVal && strVal !== 'N/A' && strVal !== 'None' && strVal !== '') {
                            var baseName = strVal.split('\\').pop().split('/').pop();
                            var jsEsc = strVal.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
                            var mVal = row['Month'] || row['month'] || row['MONTH'] || row['VLC_MONTH'] || row['vlc_month'] || '';
                            var yVal = row['Year'] || row['year'] || row['YEAR'] || row['VLC_YEAR'] || row['vlc_year'] || '';
                            var dVal = row['Date_Of_Payment'] || row['Date'] || row['date'] || row['DATE_OF_PAYMENT'] || row['date_of_payment'] || '';
                            var efVal = row['Efile_Number'] || row['EFILE_NUMBER'] || row['efile_number'] || '';
                            var trVal = row['Treasury'] || row['treasury'] || row['TRY'] || row['TRY_CODE'] || (typeof currentTreasury !== 'undefined' ? currentTreasury : '') || '';
                            var ddoVal = row['VLC_DDO_CD'] || row['vlc_ddo_cd'] || row['DDO_Code'] || row['ddo_code'] || row['DDO_CD'] || row['ddo_cd'] || row['DDO'] || '';
                            var ctxJson = JSON.stringify({month: mVal, year: yVal, date: dVal, efile: efVal, treasury: trVal, ddo: ddoVal}).replace(/"/g, '&quot;');
                            cellHtml = '<button class="btn btn-secondary btn-sm" style="padding:2px 8px; font-size:0.75rem; white-space:nowrap; display:inline-flex; align-items:center; gap:4px; border-color:rgba(59,130,246,0.35); color:#60a5fa; cursor:pointer;" onclick="event.stopPropagation(); window.openPayrollSourceFile(\'' + jsEsc + '\', ' + ctxJson + ')" title="' + _escHtml(strVal) + '"><span>📄</span> <span style="max-width:130px; overflow:hidden; text-overflow:ellipsis; display:inline-block; vertical-align:bottom;">' + _escHtml(baseName) + '</span></button>';
                        } else {
                            cellHtml = '<span class="text-muted" style="font-size:0.75rem;">—</span>';
                        }
                    } else {
                        cellHtml = _escHtml(strVal);
                    }
                }
                html += '<td class="' + meta.stickyClass + '"' + meta.styleStr + ' title="' + _escHtml(String(val)) + '">' + cellHtml + '</td>';
            }

            html += '</tr>';
        }
    }

    // 3. Bottom Spacer Row (no border, zero font/line-height to eliminate subpixel shift)
    if (spacerBotHeight > 0) {
        html += '<tr class="vs-spacer" style="height:' + spacerBotHeight + 'px; border:none;"><td colspan="' + state.colSpan + '" style="height:' + spacerBotHeight + 'px; padding:0; border:none; background:transparent; line-height:0; font-size:0;"><div style="height:' + spacerBotHeight + 'px; min-height:' + spacerBotHeight + 'px; overflow:hidden;"></div></td></tr>';
    }

    var tbody = document.getElementById(containerId + '-tbody');
    if (tbody) {
        tbody.innerHTML = html;
        
        // Apply indeterminate state properties to group checkboxes
        tbody.querySelectorAll('input[type="checkbox"][data-indeterminate="true"]').forEach(function(cb) {
            cb.indeterminate = true;
        });
    }
}

// ── Checkbox state changer ────────────────────────────────────
function _vsCheckChange(containerId, idx, checked) {
    var state = _vsState[containerId];
    if (!state) return;
    
    idx = parseInt(idx, 10);
    var item = state.items[idx];
    if (!item) return;
    
    if (item.isGroupHeader) {
        // Toggle all children under this group
        var gv_str = String(item.groupValue);
        var children = state.groupChildren[gv_str] || [];
        children.forEach(function(childIdx) {
            var childRow = state.rows[childIdx];
            if (childRow) {
                if (childRow._row_id === undefined) childRow._row_id = 'rid_' + childIdx;
                state.checkStates[childRow._row_id] = checked;
            }
        });
        if (state.groupCheckedCache) {
            state.groupCheckedCache[gv_str] = { all: checked, any: checked };
        }
    } else if (item.data) {
        // Toggle single row
        if (item.data._row_id === undefined) item.data._row_id = 'rid_' + item.originalIndex;
        state.checkStates[item.data._row_id] = checked;
        state.groupCheckedCache = {};
    }
    
    // Clear index window to force the scheduled vsRender call to apply DOM updates
    state.startIdx = -1;
    state.endIdx = -1;
    state.renderedStart = -1;
    state.renderedEnd = -1;
    _vsScheduleRender(containerId);
    _updateSelectionDock(containerId);
}

function _vsOnGroupHeaderClick(event, containerId, idx) {
    if (event.target.tagName === 'INPUT' || (event.target.closest && event.target.closest('.group-folder-btn'))) {
        return;
    }
    var state = _vsState[containerId];
    if (!state) return;
    idx = parseInt(idx, 10);
    var item = state.items[idx];
    if (!item || !item.isGroupHeader) return;

    var gv_str = String(item.groupValue);
    var children = state.groupChildren[gv_str] || [];
    if (!children || children.length === 0) return;

    var allChecked = true;
    for (var i = 0; i < children.length; i++) {
        var cr = state.rows[children[i]];
        if (!cr || state.checkStates[cr._row_id] !== true) {
            allChecked = false;
            break;
        }
    }
    _vsCheckChange(containerId, idx, !allChecked);
}

// ── Column Sorting & Advanced Filtering Engine ───────────────

function _describeColFilter(flt) {
    if (!flt) return '';
    if (flt.type === 'condition') {
        var opLabels = {
            contains: 'contains',
            not_contains: 'does not contain',
            equals: '=',
            not_equals: '!=',
            starts_with: 'starts with',
            ends_with: 'ends with',
            empty: 'is blank',
            not_empty: 'is not blank',
            gt: '>',
            gte: '>=',
            lt: '<',
            lte: '<=',
            between: 'between'
        };
        var op = opLabels[flt.op] || flt.op;
        if (flt.op === 'empty' || flt.op === 'not_empty') {
            return 'Filter: ' + op;
        }
        if (flt.op === 'between') {
            return 'Filter: ' + flt.val1 + ' to ' + flt.val2;
        }
        return 'Filter: ' + op + ' "' + flt.val1 + '"';
    } else if (flt.type === 'values') {
        var cnt = flt.selectedValues ? flt.selectedValues.size : 0;
        return 'Filter: ' + cnt + ' values selected';
    }
    return 'Filter active';
}

function _detectColType(colName, rows) {
    if (!colName) return 'text';
    var lower = colName.toLowerCase();
    if (lower.includes('amount') || lower.includes('paid') || lower.includes('sum') ||
        lower.includes('salary') || lower.includes('ta_amount') || lower.includes('count') ||
        lower.includes('payments') || lower.includes('codes') || lower.includes('sr_no') ||
        lower.includes('srno') || lower === 'sr') {
        return 'numeric';
    }
    if (lower.includes('date')) return 'date';

    var numCount = 0;
    var sampled = 0;
    for (var i = 0; i < rows.length && sampled < 40; i++) {
        var v = rows[i][colName];
        if (v !== null && v !== undefined && String(v).trim() !== '') {
            sampled++;
            if (typeof v === 'number' || (!isNaN(Number(v)) && !/^[0-9]{1,4}[A-Z]/i.test(String(v)))) {
                numCount++;
            }
        }
    }
    if (sampled > 0 && numCount / sampled >= 0.8) {
        return 'numeric';
    }
    return 'text';
}

function _getColUniqueValues(colName, rows) {
    var counts = {};
    var blanks = 0;
    var isDate = colName && (colName.toLowerCase().includes('date') || colName.toLowerCase().includes('dob') || colName.toLowerCase().includes('doj'));
    for (var i = 0; i < rows.length; i++) {
        var v = rows[i][colName];
        if (v === null || v === undefined || String(v).trim() === '') {
            blanks++;
        } else {
            var s = String(v).trim();
            if (isDate) {
                s = formatDateDisplay(s);
            }
            counts[s] = (counts[s] || 0) + 1;
        }
    }
    var items = [];
    if (blanks > 0) {
        items.push({ val: '(Blank)', count: blanks });
    }
    for (var k in counts) {
        if (counts.hasOwnProperty(k)) {
            items.push({ val: k, count: counts[k] });
        }
    }
    items.sort(function(a, b) {
        if (a.val === '(Blank)') return 1;
        if (b.val === '(Blank)') return -1;
        return b.count - a.count;
    });
    return items;
}

function _updateTableCountBadge(containerId, filteredCount, totalCount) {
    if (containerId === 'flag-table-container') {
        var badge = document.getElementById('flag-record-badge');
        if (badge && typeof currentFlagData !== 'undefined' && currentFlagData) {
            var cols = _tableData ? _tableData.columns : [];
            var groupsCount = (typeof _calcGroupsCount === 'function') ?
                _calcGroupsCount(_tableData.rows, currentFlagData.flag_num, cols) : 0;
            if (filteredCount < totalCount) {
                badge.innerHTML = 'Showing: <b>' + filteredCount.toLocaleString() + '</b> / ' + totalCount.toLocaleString() + ' records' +
                    (groupsCount ? ' (<b>' + groupsCount.toLocaleString() + '</b> Groups)' : '') +
                    ' <span class="filter-active-pill">Filtered</span>';
            } else {
                var origGroups = (currentFlagData.stats && currentFlagData.stats.n_groups !== undefined && !isNaN(currentFlagData.stats.n_groups)) ?
                    Math.round(Number(currentFlagData.stats.n_groups)) : groupsCount;
                badge.innerHTML = 'Total Records: <b>' + totalCount.toLocaleString() + '</b> | Total Groups: <b>' + origGroups.toLocaleString() + '</b>';
            }
        }
    }
}

function _applyTableFiltersAndSort(containerId) {
    if (!_tableData || _tableData.containerId !== containerId) return;
    var state = _vsState[containerId];
    if (!state) return;

    var master = _tableData.masterRows || _tableData.rows || [];
    var filters = _tableFilters[containerId] || {};
    var hasFilters = Object.keys(filters).length > 0;
    var globalQuery = (_tableData.globalSearch || '').toLowerCase().trim();

    var filtered = master;

    // 1. Global table search query filter
    if (globalQuery) {
        var cols = _tableData.columns;
        var compactGlobalQuery = globalQuery.replace(/[\s\-,]/g, '');
        filtered = filtered.filter(function(row) {
            return cols.some(function(col) {
                var val = row[col];
                if (val === null || val === undefined) return false;
                var sVal = String(val).toLowerCase();
                if (sVal.indexOf(globalQuery) !== -1) return true;
                if (compactGlobalQuery && sVal.replace(/[\s\-,]/g, '').indexOf(compactGlobalQuery) !== -1) return true;
                var dtDisp = formatDateDisplay(val);
                if (dtDisp && dtDisp.toLowerCase().indexOf(globalQuery) !== -1) return true;
                return false;
            });
        });
    }

    // 2. Column-specific filters
    if (hasFilters) {
        filtered = filtered.filter(function(row) {
            for (var colName in filters) {
                if (!filters.hasOwnProperty(colName)) continue;
                var flt = filters[colName];
                if (!flt) continue;
                var rawVal = row[colName];

                if (flt.type === 'condition') {
                    var op = flt.op;
                    var sVal = (rawVal === null || rawVal === undefined) ? '' : String(rawVal).trim();
                    var sValLower = sVal.toLowerCase();
                    var targetLower = (flt.val1 || '').toLowerCase();
                    var dispVal = formatDateDisplay(sVal).toLowerCase();

                    if (op === 'empty') {
                        if (sVal !== '') return false;
                    } else if (op === 'not_empty') {
                        if (sVal === '') return false;
                    } else if (op === 'contains') {
                        if (sValLower.indexOf(targetLower) === -1 && dispVal.indexOf(targetLower) === -1) return false;
                    } else if (op === 'not_contains') {
                        if (sValLower.indexOf(targetLower) !== -1 || dispVal.indexOf(targetLower) !== -1) return false;
                    } else if (op === 'equals') {
                        var nCell = Number(rawVal);
                        var nTarget = Number(flt.val1);
                        if (!isNaN(nCell) && !isNaN(nTarget) && sVal !== '') {
                            if (nCell !== nTarget) return false;
                        } else {
                            if (sValLower !== targetLower && dispVal !== targetLower) return false;
                        }
                    } else if (op === 'not_equals') {
                        var nCell = Number(rawVal);
                        var nTarget = Number(flt.val1);
                        if (!isNaN(nCell) && !isNaN(nTarget) && sVal !== '') {
                            if (nCell === nTarget) return false;
                        } else {
                            if (sValLower === targetLower || dispVal === targetLower) return false;
                        }
                    } else if (op === 'starts_with') {
                        if (!sValLower.startsWith(targetLower) && !dispVal.startsWith(targetLower)) return false;
                    } else if (op === 'ends_with') {
                        if (!sValLower.endsWith(targetLower) && !dispVal.endsWith(targetLower)) return false;
                    } else if (op === 'gt' || op === 'gte' || op === 'lt' || op === 'lte') {
                        var nCell = Number(rawVal);
                        var nTarget = Number(flt.val1);
                        if (isNaN(nCell) || isNaN(nTarget)) {
                            if (_isDateStr(sVal) || _isDateStr(flt.val1)) {
                                var tCell = _parseDateToTime(sVal);
                                var tTarget = _parseDateToTime(flt.val1);
                                if (!isNaN(tCell) && !isNaN(tTarget)) {
                                    if (op === 'gt' && !(tCell > tTarget)) return false;
                                    if (op === 'gte' && !(tCell >= tTarget)) return false;
                                    if (op === 'lt' && !(tCell < tTarget)) return false;
                                    if (op === 'lte' && !(tCell <= tTarget)) return false;
                                } else return false;
                            } else return false;
                        } else {
                            if (op === 'gt' && !(nCell > nTarget)) return false;
                            if (op === 'gte' && !(nCell >= nTarget)) return false;
                            if (op === 'lt' && !(nCell < nTarget)) return false;
                            if (op === 'lte' && !(nCell <= nTarget)) return false;
                        }
                    } else if (op === 'between') {
                        var nCell = Number(rawVal);
                        var nMin = Number(flt.val1);
                        var nMax = Number(flt.val2);
                        if (isNaN(nCell) || isNaN(nMin) || isNaN(nMax)) {
                            if (_isDateStr(sVal) || _isDateStr(flt.val1) || _isDateStr(flt.val2)) {
                                var tCell = _parseDateToTime(sVal);
                                var tMin = _parseDateToTime(flt.val1);
                                var tMax = _parseDateToTime(flt.val2);
                                if (!isNaN(tCell) && !isNaN(tMin) && !isNaN(tMax)) {
                                    if (tCell < tMin || tCell > tMax) return false;
                                } else return false;
                            } else return false;
                        } else {
                            if (nCell < nMin || nCell > nMax) return false;
                        }
                    }
                } else if (flt.type === 'values') {
                    var sVal = (rawVal === null || rawVal === undefined) ? '(Blank)' : String(rawVal).trim();
                    if (!sVal) sVal = '(Blank)';
                    var dispVal = formatDateDisplay(sVal);
                    if (!flt.selectedValues.has(sVal) && !flt.selectedValues.has(dispVal)) return false;
                }
            }
            return true;
        });
    }

    // 3. Multi-Column Sorting
    if (_sortStack && _sortStack.length > 0) {
        filtered = filtered.slice().sort(function(a, b) {
            for (var s = 0; s < _sortStack.length; s++) {
                var entry = _sortStack[s];
                var c = entry.colName;
                var va = a[c], vb = b[c];
                if (va === null || va === undefined) va = '';
                if (vb === null || vb === undefined) vb = '';
                var cmp = 0;
                if (typeof va === 'number' && typeof vb === 'number') {
                    cmp = va - vb;
                } else {
                    var sa = String(va).trim();
                    var sb = String(vb).trim();
                    if (_isDateStr(sa) && _isDateStr(sb)) {
                        var ta = _parseDateToTime(sa);
                        var tb = _parseDateToTime(sb);
                        if (!isNaN(ta) && !isNaN(tb)) {
                            cmp = ta - tb;
                        } else {
                            cmp = sa.toLowerCase().localeCompare(sb.toLowerCase());
                        }
                    } else {
                        var la = sa.toLowerCase();
                        var lb = sb.toLowerCase();
                        if (la < lb) cmp = -1;
                        else if (la > lb) cmp = 1;
                    }
                }
                if (cmp !== 0) {
                    return entry.asc ? cmp : -cmp;
                }
            }
            return 0;
        });
    }

    var prevCheckStates = state.checkStates || {};
    _tableData.rows = filtered;
    _initVirtualTable(containerId, _tableData.columns, filtered, _tableData.options, prevCheckStates);
    var scrollEl = document.getElementById(containerId + '-scroll');
    if (scrollEl) {
        scrollEl.scrollTop = 0;
    }
    _updateTableCountBadge(containerId, filtered.length, master.length);

    if (_tableData.options && typeof _tableData.options.onFilterChange === 'function') {
        _tableData.options.onFilterChange(filtered, master);
    }
}

// ── Column sorting (Left-Click Toggle / Shift+Click Multi-Sort) ──
function sortTableCol(colIndex, event) {
    if (_isHeaderDragging) return;
    var col = _tableData.columns[colIndex];
    if (!col) return;

    var isShift = event && event.shiftKey;
    if (isShift) {
        var existingIdx = -1;
        for (var i = 0; i < _sortStack.length; i++) {
            if (_sortStack[i].colIndex === colIndex) {
                existingIdx = i;
                break;
            }
        }
        if (existingIdx !== -1) {
            if (_sortStack[existingIdx].asc) {
                _sortStack[existingIdx].asc = false;
            } else {
                _sortStack.splice(existingIdx, 1);
            }
        } else {
            _sortStack.push({ colIndex: colIndex, colName: col, asc: true });
        }
    } else {
        if (_sortStack.length === 1 && _sortStack[0].colIndex === colIndex) {
            if (_sortStack[0].asc) {
                _sortStack[0].asc = false;
            } else {
                _sortStack = [];
            }
        } else {
            _sortStack = [{ colIndex: colIndex, colName: col, asc: true }];
        }
    }

    if (_sortStack.length > 0) {
        _sortCol = _sortStack[0].colIndex;
        _sortAsc = _sortStack[0].asc;
    } else {
        _sortCol = -1;
        _sortAsc = true;
    }

    _applyTableFiltersAndSort(_tableData.containerId);
}

// ── Column Header Context Menu (Right-Click) ───────────────────
function openColHeaderMenu(event, containerId, colIndex) {
    if (event) {
        event.preventDefault();
        event.stopPropagation();
    }
    closeColHeaderMenu();

    var state = _vsState[containerId];
    if (!state || !state.columns || !state.columns[colIndex]) return;

    var col = state.columns[colIndex];
    var masterRows = (_tableData && _tableData.containerId === containerId && _tableData.masterRows) ?
        _tableData.masterRows : (state.rows || []);
    var colType = _detectColType(col, masterRows);
    var activeFilter = (_tableFilters[containerId] && _tableFilters[containerId][col]) ? _tableFilters[containerId][col] : null;

    var uniqueItems = _getColUniqueValues(col, masterRows);
    var uniqueCount = uniqueItems.length;

    var opOptions = [];
    if (colType === 'numeric') {
        opOptions = [
            { val: 'equals', text: '= Equals' },
            { val: 'not_equals', text: '!= Not Equals' },
            { val: 'gt', text: '> Greater Than' },
            { val: 'gte', text: '>= Greater Than or Equal' },
            { val: 'lt', text: '< Less Than' },
            { val: 'lte', text: '<= Less Than or Equal' },
            { val: 'between', text: 'Between (Min - Max)' },
            { val: 'empty', text: 'Is Empty' },
            { val: 'not_empty', text: 'Is Not Empty' }
        ];
    } else if (colType === 'date') {
        opOptions = [
            { val: 'equals', text: 'Equals' },
            { val: 'starts_with', text: 'Starts With' },
            { val: 'contains', text: 'Contains' },
            { val: 'between', text: 'Between Dates' },
            { val: 'empty', text: 'Is Empty' },
            { val: 'not_empty', text: 'Is Not Empty' }
        ];
    } else {
        opOptions = [
            { val: 'contains', text: 'Contains' },
            { val: 'not_contains', text: 'Does Not Contain' },
            { val: 'equals', text: 'Equals' },
            { val: 'not_equals', text: 'Does Not Equal' },
            { val: 'starts_with', text: 'Starts With' },
            { val: 'ends_with', text: 'Ends With' },
            { val: 'empty', text: 'Is Empty' },
            { val: 'not_empty', text: 'Is Not Empty' }
        ];
    }

    var activeOp = activeFilter && activeFilter.type === 'condition' ? activeFilter.op : (colType === 'numeric' ? 'equals' : 'contains');
    var activeVal1 = activeFilter && activeFilter.type === 'condition' ? (activeFilter.val1 || '') : '';
    var activeVal2 = activeFilter && activeFilter.type === 'condition' ? (activeFilter.val2 || '') : '';

    var opHtml = opOptions.map(function(o) {
        var sel = o.val === activeOp ? ' selected' : '';
        return '<option value="' + o.val + '"' + sel + '>' + o.text + '</option>';
    }).join('');

    var activeValuesSet = (activeFilter && activeFilter.type === 'values' && activeFilter.selectedValues) ? activeFilter.selectedValues : null;

    var menu = document.createElement('div');
    menu.id = 'col-header-context-menu';
    menu.className = 'col-header-context-menu';
    menu.setAttribute('data-container-id', containerId);
    menu.setAttribute('data-col-index', colIndex);
    menu.setAttribute('data-col-name', col);

    menu.innerHTML =
        '<div class="col-menu-header">' +
            '<div style="display:flex;align-items:center;gap:6px;overflow:hidden;">' +
                '<span class="col-menu-title" title="' + _escHtml(col) + '">' + _escHtml(col) + '</span>' +
                '<span class="col-menu-type-tag">' + colType + '</span>' +
            '</div>' +
            '<button class="col-menu-close-btn" onclick="closeColHeaderMenu()">✕</button>' +
        '</div>' +

        '<div class="col-menu-section">' +
            '<div class="col-menu-item" onclick="applyColSort(\'' + containerId + '\', ' + colIndex + ', true)">' +
                '<span class="col-menu-icon">▲</span> Sort Ascending (A → Z / 0 → 9)' +
            '</div>' +
            '<div class="col-menu-item" onclick="applyColSort(\'' + containerId + '\', ' + colIndex + ', false)">' +
                '<span class="col-menu-icon">▼</span> Sort Descending (Z → A / 9 → 0)' +
            '</div>' +
            '<div class="col-menu-item" onclick="clearColSort(\'' + containerId + '\', ' + colIndex + ')">' +
                '<span class="col-menu-icon">↺</span> Clear Column Sort' +
            '</div>' +
        '</div>' +

        '<div class="col-menu-divider"></div>' +

        '<div class="col-menu-tabs">' +
            '<button class="col-menu-tab' + (activeValuesSet ? '' : ' active') + '" id="tab-btn-cond" onclick="switchColMenuTab(\'cond\')">Condition Filter</button>' +
            '<button class="col-menu-tab' + (activeValuesSet ? ' active' : '') + '" id="tab-btn-vals" onclick="switchColMenuTab(\'vals\')">Values (' + Math.min(uniqueCount, 500) + ')</button>' +
        '</div>' +

        '<div id="col-menu-tab-cond" class="col-menu-tab-content"' + (activeValuesSet ? ' style="display:none;"' : '') + '>' +
            '<div class="col-menu-field">' +
                '<label>Condition:</label>' +
                '<select id="col-filter-op" class="col-menu-select" onchange="toggleBetweenFilterInputs()">' +
                    opHtml +
                '</select>' +
            '</div>' +
            '<div class="col-menu-field" id="col-filter-val1-container"' + ((activeOp === 'empty' || activeOp === 'not_empty') ? ' style="display:none;"' : '') + '>' +
                '<label id="col-filter-val1-label">' + (activeOp === 'between' ? 'From (Min):' : 'Value:') + '</label>' +
                '<input type="text" id="col-filter-val1" class="col-menu-input" placeholder="Type filter value..." value="' + _escHtml(activeVal1) + '" onkeydown="if(event.key===\'Enter\'){applyColConditionFilter(\'' + containerId + '\', ' + colIndex + ');}" />' +
            '</div>' +
            '<div class="col-menu-field" id="col-filter-val2-container"' + (activeOp === 'between' ? '' : ' style="display:none;"') + '>' +
                '<label>To (Max):</label>' +
                '<input type="text" id="col-filter-val2" class="col-menu-input" placeholder="Upper value..." value="' + _escHtml(activeVal2) + '" onkeydown="if(event.key===\'Enter\'){applyColConditionFilter(\'' + containerId + '\', ' + colIndex + ');}" />' +
            '</div>' +
            '<div class="col-menu-actions">' +
                '<button class="btn btn-primary btn-sm" onclick="applyColConditionFilter(\'' + containerId + '\', ' + colIndex + ')">Apply Filter</button>' +
            '</div>' +
        '</div>' +

        '<div id="col-menu-tab-vals" class="col-menu-tab-content"' + (activeValuesSet ? '' : ' style="display:none;"') + '>' +
            '<div class="col-menu-field">' +
                '<input type="text" id="col-val-search" class="col-menu-input" placeholder="Search values..." oninput="filterChecklistValues()" />' +
            '</div>' +
            '<div class="col-val-checklist-header">' +
                '<label style="cursor:pointer; display:flex; align-items:center; gap:6px; font-weight:600;">' +
                    '<input type="checkbox" id="col-val-select-all" ' + (activeValuesSet ? '' : 'checked') + ' onchange="toggleChecklistSelectAll(this.checked)" /> (Select All)' +
                '</label>' +
                '<span id="col-val-matched-count" style="font-size:0.72rem; color:var(--text-muted);">' + Math.min(uniqueCount, 500) + ' items</span>' +
            '</div>' +
            '<div class="col-val-checklist-container" id="col-val-checklist">' +
                uniqueItems.slice(0, 500).map(function(item) {
                    var isChecked = activeValuesSet ? activeValuesSet.has(item.val) : true;
                    return '<label class="col-val-item">' +
                        '<input type="checkbox" value="' + _escHtml(item.val) + '" ' + (isChecked ? 'checked' : '') + ' onchange="updateChecklistSelectAllState()" /> ' +
                        '<span class="col-val-text" title="' + _escHtml(item.val) + '">' + _escHtml(item.val) + '</span> ' +
                        '<span class="col-val-cnt">(' + item.count.toLocaleString() + ')</span>' +
                    '</label>';
                }).join('') +
            '</div>' +
            '<div class="col-menu-actions">' +
                '<button class="btn btn-primary btn-sm" onclick="applyColValuesFilter(\'' + containerId + '\', ' + colIndex + ')">Apply Values</button>' +
            '</div>' +
        '</div>' +

        '<div class="col-menu-divider"></div>' +

        '<div class="col-menu-section">' +
            (activeFilter ?
                '<div class="col-menu-item" onclick="clearColFilter(\'' + containerId + '\', ' + colIndex + ')">' +
                    '<span class="col-menu-icon" style="color:var(--danger)">✕</span> Clear Filter on this Column' +
                '</div>' : '') +
            '<div class="col-menu-item" onclick="clearAllColFilters(\'' + containerId + '\')">' +
                '<span class="col-menu-icon" style="color:var(--warning)">⌫</span> Clear All Filters' +
            '</div>' +
        '</div>';

    document.body.appendChild(menu);

    var menuW = 290;
    var menuH = 430;
    var clickX = (event && event.clientX) ? event.clientX : 200;
    var clickY = (event && event.clientY) ? event.clientY : 150;

    var posX = clickX;
    var posY = clickY;

    if (posX + menuW > window.innerWidth - 12) {
        posX = Math.max(10, window.innerWidth - menuW - 14);
    }
    if (posY + menuH > window.innerHeight - 12) {
        posY = Math.max(10, window.innerHeight - menuH - 14);
    }

    menu.style.left = posX + 'px';
    menu.style.top = posY + 'px';

    setTimeout(function() {
        var inp = document.getElementById('col-filter-val1');
        if (inp && inp.offsetParent !== null) {
            inp.focus();
            inp.select();
        }
    }, 40);
}

function closeColHeaderMenu() {
    var menu = document.getElementById('col-header-context-menu');
    if (menu) {
        menu.remove();
    }
}

function switchColMenuTab(tab) {
    var condTab = document.getElementById('col-menu-tab-cond');
    var valsTab = document.getElementById('col-menu-tab-vals');
    var condBtn = document.getElementById('tab-btn-cond');
    var valsBtn = document.getElementById('tab-btn-vals');
    if (tab === 'cond') {
        if (condTab) condTab.style.display = 'flex';
        if (valsTab) valsTab.style.display = 'none';
        if (condBtn) condBtn.classList.add('active');
        if (valsBtn) valsBtn.classList.remove('active');
    } else {
        if (condTab) condTab.style.display = 'none';
        if (valsTab) valsTab.style.display = 'flex';
        if (condBtn) condBtn.classList.remove('active');
        if (valsBtn) valsBtn.classList.add('active');
    }
}

function toggleBetweenFilterInputs() {
    var op = document.getElementById('col-filter-op').value;
    var val1Cont = document.getElementById('col-filter-val1-container');
    var val2Cont = document.getElementById('col-filter-val2-container');
    var val1Lbl = document.getElementById('col-filter-val1-label');

    if (op === 'empty' || op === 'not_empty') {
        if (val1Cont) val1Cont.style.display = 'none';
        if (val2Cont) val2Cont.style.display = 'none';
    } else if (op === 'between') {
        if (val1Cont) val1Cont.style.display = 'flex';
        if (val2Cont) val2Cont.style.display = 'flex';
        if (val1Lbl) val1Lbl.textContent = 'From (Min):';
    } else {
        if (val1Cont) val1Cont.style.display = 'flex';
        if (val2Cont) val2Cont.style.display = 'none';
        if (val1Lbl) val1Lbl.textContent = 'Value:';
    }
}

function filterChecklistValues() {
    var q = (document.getElementById('col-val-search').value || '').toLowerCase().trim();
    var container = document.getElementById('col-val-checklist');
    if (!container) return;
    var items = container.querySelectorAll('.col-val-item');
    var visible = 0;
    items.forEach(function(item) {
        var txt = (item.querySelector('.col-val-text').textContent || '').toLowerCase();
        if (!q || txt.indexOf(q) !== -1) {
            item.style.display = 'flex';
            visible++;
        } else {
            item.style.display = 'none';
        }
    });
    var countEl = document.getElementById('col-val-matched-count');
    if (countEl) countEl.textContent = visible + ' items';
}

function toggleChecklistSelectAll(checked) {
    var container = document.getElementById('col-val-checklist');
    if (!container) return;
    var items = container.querySelectorAll('.col-val-item');
    items.forEach(function(item) {
        if (item.style.display !== 'none') {
            var cb = item.querySelector('input[type="checkbox"]');
            if (cb) cb.checked = checked;
        }
    });
}

function updateChecklistSelectAllState() {
    var selectAll = document.getElementById('col-val-select-all');
    var container = document.getElementById('col-val-checklist');
    if (!selectAll || !container) return;
    var cbs = container.querySelectorAll('.col-val-item input[type="checkbox"]');
    var allChecked = true;
    for (var i = 0; i < cbs.length; i++) {
        if (!cbs[i].checked) {
            allChecked = false;
            break;
        }
    }
    selectAll.checked = allChecked;
}

function applyColSort(containerId, colIndex, isAsc) {
    if (!_tableData || _tableData.containerId !== containerId) return;
    var col = _tableData.columns[colIndex];
    if (!col) return;

    _sortStack = [{ colIndex: colIndex, colName: col, asc: isAsc }];
    _sortCol = colIndex;
    _sortAsc = isAsc;

    _applyTableFiltersAndSort(containerId);
    closeColHeaderMenu();
}

function clearColSort(containerId, colIndex) {
    if (!_tableData || _tableData.containerId !== containerId) return;
    if (_sortStack && _sortStack.length > 0) {
        _sortStack = _sortStack.filter(function(s) { return s.colIndex !== colIndex; });
        if (_sortStack.length > 0) {
            _sortCol = _sortStack[0].colIndex;
            _sortAsc = _sortStack[0].asc;
        } else {
            _sortCol = -1;
            _sortAsc = true;
        }
    }
    _applyTableFiltersAndSort(containerId);
    closeColHeaderMenu();
}

function clearAllSorts(containerId) {
    _sortStack = [];
    _sortCol = -1;
    _sortAsc = true;
    _applyTableFiltersAndSort(containerId);
    closeColHeaderMenu();
}

function applyColConditionFilter(containerId, colIndex) {
    var state = _vsState[containerId];
    if (!state || !state.columns || !state.columns[colIndex]) return;
    var colName = state.columns[colIndex];

    var op = document.getElementById('col-filter-op').value;
    var val1 = (document.getElementById('col-filter-val1').value || '').trim();
    var val2 = (document.getElementById('col-filter-val2').value || '').trim();

    if (op !== 'empty' && op !== 'not_empty' && !val1) {
        showToast('Please enter a filter value', 'warning');
        return;
    }

    if (!_tableFilters[containerId]) _tableFilters[containerId] = {};
    _tableFilters[containerId][colName] = {
        type: 'condition',
        op: op,
        val1: val1,
        val2: val2
    };

    closeColHeaderMenu();
    _applyTableFiltersAndSort(containerId);
}

function applyColValuesFilter(containerId, colIndex) {
    var state = _vsState[containerId];
    if (!state || !state.columns || !state.columns[colIndex]) return;
    var colName = state.columns[colIndex];

    var container = document.getElementById('col-val-checklist');
    if (!container) return;
    var checkedCbs = container.querySelectorAll('.col-val-item input[type="checkbox"]:checked');
    var allCbs = container.querySelectorAll('.col-val-item input[type="checkbox"]');

    if (checkedCbs.length === allCbs.length) {
        if (_tableFilters[containerId]) {
            delete _tableFilters[containerId][colName];
        }
    } else {
        var selectedSet = new Set();
        checkedCbs.forEach(function(cb) {
            selectedSet.add(cb.value);
        });
        if (!_tableFilters[containerId]) _tableFilters[containerId] = {};
        _tableFilters[containerId][colName] = {
            type: 'values',
            selectedValues: selectedSet
        };
    }

    closeColHeaderMenu();
    _applyTableFiltersAndSort(containerId);
}

function clearColFilter(containerId, colIndex) {
    var state = _vsState[containerId];
    if (state && state.columns && state.columns[colIndex]) {
        var colName = state.columns[colIndex];
        if (_tableFilters[containerId]) {
            delete _tableFilters[containerId][colName];
        }
    }
    closeColHeaderMenu();
    _applyTableFiltersAndSort(containerId);
}

function clearAllColFilters(containerId) {
    _tableFilters[containerId] = {};
    closeColHeaderMenu();
    _applyTableFiltersAndSort(containerId);
}

// Global click & Escape listeners to dismiss column context menu
if (typeof document !== 'undefined') {
    document.addEventListener('click', function(e) {
        var menu = document.getElementById('col-header-context-menu');
        if (menu && !menu.contains(e.target) && !e.target.closest('th') && !e.target.closest('.col-filter-badge')) {
            closeColHeaderMenu();
        }
    });
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape') {
            closeColHeaderMenu();
        }
    });
}

// ── Select-all checkbox ───────────────────────────────────────
function toggleAllCheckboxes(checked, containerId) {
    if (!containerId && _tableData) containerId = _tableData.containerId;
    var state = _vsState[containerId];
    if (state && state.options.checkboxes) {
        state.rows.forEach(function(row, rIdx) {
            if (row._row_id === undefined) row._row_id = 'rid_' + rIdx;
            state.checkStates[row._row_id] = !!checked;
        });
        state.groupCheckedCache = {};
        state.renderedStart = -1;
        state.renderedEnd = -1;
        state.startIdx = -1; // force repaint
        _vsRender(containerId);
        _updateSelectionDock(containerId);
    }
}

// ── Get checked rows ──────────────────────────────────────────
function isAllVsRowsChecked(containerId) {
    var state = _vsState[containerId];
    if (!state || !state.rows || state.rows.length === 0) return false;
    for (var i = 0; i < state.rows.length; i++) {
        if (state.checkStates[state.rows[i]._row_id] !== true) return false;
    }
    return true;
}

function getVsCheckedRows(containerId, rowsSource, allowFallback) {
    var state = _vsState[containerId];
    if (!state) return [];
    var result = [];
    var rows = state.rows;
    var checkedCounter = 1;
    for (var i = 0; i < rows.length; i++) {
        if (state.checkStates && state.checkStates[rows[i]._row_id] === true) {
            var r = rows[i];
            if (typeof r === 'object' && r !== null) {
                if (!r.SrNo && !r.sr_no && !r.s_no) {
                    r.SrNo = checkedCounter;
                }
                r._sr_val = checkedCounter;
                r._fallback_sr = checkedCounter;
            }
            checkedCounter++;
            result.push(r);
        }
    }

    // Single-row fallback: ONLY if explicitly allowed by caller (e.g., single item action)
    if (allowFallback === true && result.length === 0 && state.selectedRowIndex !== undefined && state.selectedRowIndex !== null && state.selectedRowIndex >= 0) {
        var selRow = state.rows[state.selectedRowIndex];
        if (selRow) {
            var rSingle = Object.assign({}, selRow);
            rSingle.SrNo = 1;
            rSingle._sr_val = 1;
            rSingle._fallback_sr = 1;
            result.push(rSingle);
        }
    }

    return result;
}

// ── Open E-Pay folder click handler ───────────────────────────
function _vsOpenEpayFolder(containerId, idx) {
    var state = _vsState[containerId];
    if (!state) return;
    var row = state.rows[idx];
    if (!row) return;

    var fallbackSr = (idx + 1);
    if (typeof row === 'object' && row !== null) {
        row._fallback_sr = fallbackSr;
    }

    // Call python api
    pywebview.api.open_epay_folder(row, fallbackSr).then(function(res) {
        if (res && !res.success) {
            var msg = res.message || 'Voucher not downloaded yet';
            if (window.showToast) window.showToast(msg, 'warning');
            else alert(msg);
        }
    }).catch(function(err) {
        if (window.showToast) window.showToast('Error: ' + err, 'error');
        else alert('Error: ' + err);
    });
}

// ── Open Account / Group folder click handler ─────────────────
function _vsOpenAccountFolder(accountVal) {
    if (!accountVal) return;
    if (window.pywebview && pywebview.api && pywebview.api.open_account_folder) {
        pywebview.api.open_account_folder(accountVal).then(function(res) {
            if (res && res.message) {
                if (!res.success) {
                    if (window.showToast) window.showToast(res.message, 'warning');
                    else alert(res.message);
                } else {
                    if (window.showToast) window.showToast(res.message, 'success');
                }
            }
        }).catch(function(err) {
            if (window.showToast) window.showToast('Error: ' + err, 'error');
        });
    }
}

// ── Bill Type Color Badge Mapper (Saturated & Perfectly Harmonized with Row Ribbons) ──
function getBillTypeBadge(strVal) {
    var val = (strVal || '').trim().toLowerCase();
    
    // 1. Pay Bill / Salary -> Vibrant Emerald Green
    if (val === 'pay bill' || val === 'वेतन बिल' || val.includes('pay bill') || val === 'pay' || val.includes('salary')) {
        return '<span class="badge" style="background: rgba(16, 185, 129, 0.18); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 2. FVC / Contingent -> Warm Orange
    if (val.includes('fvc') || val.includes('contingent') || val.includes('f.v.c')) {
        return '<span class="badge" style="background: rgba(234, 88, 12, 0.18); color: #fb923c; border: 1px solid rgba(234, 88, 12, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 3. TA Bill -> Vibrant Electric Blue
    if (val.includes('ta ') || val.includes('ta_') || val === 'ta' || val.includes('travel') || val.includes('t.a')) {
        return '<span class="badge" style="background: rgba(59, 130, 246, 0.18); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 4. DPF / GPF -> Bright High-Contrast Cyan (Distinct from Blue TA & Green Pay)
    if (val.includes('gpf') || val.includes('dpf')) {
        return '<span class="badge" style="background: rgba(6, 182, 212, 0.18); color: #22d3ee; border: 1px solid rgba(6, 182, 212, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 5. Medical Bill -> Vibrant Teal (Never red, reserving red strictly for risk flags)
    if (val.includes('medical') || val.includes('med ')) {
        return '<span class="badge" style="background: rgba(20, 184, 166, 0.18); color: #2dd4bf; border: 1px solid rgba(20, 184, 166, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 6. Grant / Scholarship / Stipend -> Royal Purple (Matches purple row ribbon)
    if (val.includes('scholarship') || val.includes('grant') || val.includes('stipend')) {
        return '<span class="badge" style="background: rgba(139, 92, 246, 0.18); color: #c4b5fd; border: 1px solid rgba(139, 92, 246, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 7. Advance / Advnc -> Vibrant Amber / Gold
    if (val.includes('adv') || val.includes('advance') || val.includes('advnc')) {
        return '<span class="badge" style="background: rgba(245, 158, 11, 0.18); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 8. MPTC -> Distinct Deep Indigo
    if (val.includes('mptc')) {
        return '<span class="badge" style="background: rgba(99, 102, 241, 0.18); color: #a5b4fc; border: 1px solid rgba(99, 102, 241, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 9. Pension / Gratuity / CVP / DCRG -> Vibrant Rose / Pink
    if (val.includes('pension') || val.includes('cvp') || val.includes('dcrg') || val.includes('gratuity')) {
        return '<span class="badge" style="background: rgba(236, 72, 153, 0.18); color: #f472b6; border: 1px solid rgba(236, 72, 153, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 10. Refund / GST / CCD -> Vibrant Lime Green
    if (val.includes('refund') || val.includes('gst') || val.includes('ccd')) {
        return '<span class="badge" style="background: rgba(132, 204, 22, 0.18); color: #a3e635; border: 1px solid rgba(132, 204, 22, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 11. Arrear / Arrears -> Warm Amber-Gold
    if (val.includes('arrear')) {
        return '<span class="badge" style="background: rgba(217, 119, 6, 0.18); color: #fde68a; border: 1px solid rgba(217, 119, 6, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 12. 1-st Pymnt / 1st Payment / First Payment -> Vibrant Sky Blue / Azure
    if (val.includes('1-st') || val.includes('1st') || val.includes('first')) {
        return '<span class="badge" style="background: rgba(14, 165, 233, 0.18); color: #38bdf8; border: 1px solid rgba(14, 165, 233, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 13. WorkID / Works / Work -> Rich Golden Ochre
    if (val.includes('work')) {
        return '<span class="badge" style="background: rgba(234, 179, 8, 0.18); color: #facc15; border: 1px solid rgba(234, 179, 8, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }
    // 14. Lapse / Lapsed -> Crimson Rose / Coral
    if (val.includes('lapse')) {
        return '<span class="badge" style="background: rgba(244, 63, 94, 0.18); color: #fb7185; border: 1px solid rgba(244, 63, 94, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
    }

    // 15. Dynamic Fallback: Deterministic vibrant HSL hue so NO bill type is ever gray or blank
    var hash = 0;
    for (var hIdx = 0; hIdx < val.length; hIdx++) {
        hash = val.charCodeAt(hIdx) + ((hash << 5) - hash);
    }
    var hue = Math.abs(hash % 360);
    return '<span class="badge" style="background: hsla(' + hue + ', 70%, 50%, 0.18); color: hsl(' + hue + ', 85%, 65%); border: 1px solid hsla(' + hue + ', 70%, 50%, 0.40); font-weight: 700; letter-spacing: 0.3px;">' + _escHtml(strVal) + '</span>';
}

// ── Helper to escape HTML ─────────────────────────────────────
function _escHtml(str) {
    if (str === undefined || str === null) return '';
    var s = String(str);
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// ── Floating Selection Action Dock Handlers ──────────────────
var _activeSelectionContainer = null;

function _updateSelectionDock(containerId) {
    if (!containerId && _tableData) containerId = _tableData.containerId;
    var dock = document.getElementById('table-selection-dock');
    if (!dock) return;
    
    if (containerId) {
        dock.dataset.activeContainer = containerId;
        _activeSelectionContainer = containerId;
    }
    
    var state = _vsState[containerId];
    if (!state || !state.options || !state.options.checkboxes) {
        dock.style.display = 'none';
        return;
    }
    
    var countEl = document.getElementById('dock-selected-count');
    var sumEl = document.getElementById('dock-selected-sum') || document.getElementById('dock-selected-amount');
    
    var amountCols = [];
    if (state.columns) {
        state.columns.forEach(function(c) {
            var cl = String(c).toLowerCase();
            if (cl.includes('amount') || cl.includes('paid') || cl.includes('gross') || cl.includes('total') || cl.includes('sum') || cl.includes('amt')) {
                amountCols.push(c);
            }
        });
    }
    
    var checkedCount = 0;
    var totalSum = 0;
    var rows = state.rows || [];
    
    for (var i = 0; i < rows.length; i++) {
        var r = rows[i];
        if (state.checkStates[r._row_id] === true) {
            checkedCount++;
            if (amountCols.length > 0) {
                var primaryAmt = r[amountCols[0]];
                if (typeof primaryAmt === 'number' && !isNaN(primaryAmt)) {
                    totalSum += primaryAmt;
                } else if (primaryAmt) {
                    var parsed = parseFloat(String(primaryAmt).replace(/[^0-9.-]/g, ''));
                    if (!isNaN(parsed)) totalSum += parsed;
                }
            }
        }
    }
    
    // Display the floating dock whenever records are actively checked
    if (checkedCount > 0) {
        if (countEl) countEl.textContent = formatIndianNumber(checkedCount);
        if (sumEl) sumEl.textContent = formatIndianCurrency(totalSum);
        var labelEl = document.getElementById('dock-selected-label');
        if (labelEl) {
            var isSummary = (typeof currentFlagView !== 'undefined' && currentFlagView === 'summary') || (state.options && state.options.isSummary);
            if (isSummary) {
                labelEl.textContent = checkedCount === 1 ? 'account selected' : 'accounts selected';
            } else {
                labelEl.textContent = checkedCount === 1 ? 'voucher selected' : 'vouchers selected';
            }
        }
        dock.style.display = 'flex';
        var bottomBars = document.querySelectorAll('.bottom-bar');
        bottomBars.forEach(function(b) { b.style.display = 'none'; });
    } else {
        dock.style.display = 'none';
        var bottomBars = document.querySelectorAll('.bottom-bar');
        bottomBars.forEach(function(b) { b.style.display = 'flex'; });
    }
}

function hideSelectionDock() {
    var dock = document.getElementById('table-selection-dock');
    if (dock) dock.style.display = 'none';
    var bottomBars = document.querySelectorAll('.bottom-bar');
    bottomBars.forEach(function(b) { b.style.display = 'flex'; });
}

function _getActiveVsContainerId(passedId) {
    if (passedId && typeof _vsState !== 'undefined' && _vsState[passedId]) {
        return passedId;
    }
    var dock = document.getElementById('table-selection-dock');
    if (dock && dock.dataset && dock.dataset.activeContainer && typeof _vsState !== 'undefined' && _vsState[dock.dataset.activeContainer]) {
        return dock.dataset.activeContainer;
    }
    if (_activeSelectionContainer && typeof _vsState !== 'undefined' && _vsState[_activeSelectionContainer]) {
        return _activeSelectionContainer;
    }
    // Inspect _vsState containers that actually have checked rows
    if (typeof _vsState !== 'undefined') {
        var priorityIds = ['flag-table-container', 'epay-analyser-table-container', 'payroll-flag-table-container', 'payroll-table-container', 'cross-recon-table-container', 'preview-table'];
        for (var i = 0; i < priorityIds.length; i++) {
            var cid = priorityIds[i];
            if (_vsState[cid] && _vsState[cid].checkStates) {
                var cKeys = Object.keys(_vsState[cid].checkStates);
                for (var k = 0; k < cKeys.length; k++) {
                    if (_vsState[cid].checkStates[cKeys[k]] === true) {
                        return cid;
                    }
                }
            }
        }
        for (var j = 0; j < priorityIds.length; j++) {
            var el = document.getElementById(priorityIds[j]);
            if (el && el.offsetParent !== null && _vsState[priorityIds[j]]) {
                return priorityIds[j];
            }
        }
    }
    if (_tableData && _tableData.containerId && typeof _vsState !== 'undefined' && _vsState[_tableData.containerId]) {
        return _tableData.containerId;
    }
    return 'flag-table-container';
}

function clearAllTableSelections(containerId) {
    containerId = _getActiveVsContainerId(containerId);
    toggleAllCheckboxes(false, containerId);
    var allCb = document.getElementById(containerId + '-select-all-cb') || document.getElementById('select-all-cb');
    if (allCb) allCb.checked = false;
    hideSelectionDock();
}

// ── Party Exclusion Quick-Add from Results ──────────────────────────────────
var _pendingExcludeParties = [];

function extractPartyNamesFromRow(row) {
    if (!row || typeof row !== 'object') return [];
    var names = [];
    var priorityKeys = [
        'Party Name', 'Party_Name', 'party_name', 'partyname', 'PARTY_NAME', 'PartyName',
        'Beneficiary Name', 'Beneficiary_Name', 'beneficiary_name', 'beneficiary', 'BENEFICIARY_NAME',
        'Beneficiary_Names', 'Beneficiary Names', 'Party Names', 'Party Name Variations',
        'Party', 'party', 'PARTY', 'Name', 'name', 'NAME', 'Payee', 'payee', 'PAYEE',
        'Vendor', 'vendor', 'VENDOR'
    ];
    
    var rawValues = [];
    for (var i = 0; i < priorityKeys.length; i++) {
        var k = priorityKeys[i];
        if (row[k] !== undefined && row[k] !== null) {
            var s = String(row[k]).trim();
            if (s !== '' && s !== '-' && s !== 'None' && s !== 'nan') {
                rawValues.push(s);
            }
        }
    }
    
    if (rawValues.length === 0) {
        var allKeys = Object.keys(row);
        for (var j = 0; j < allKeys.length; j++) {
            var lk = allKeys[j].toLowerCase();
            if ((lk.indexOf('party') !== -1 || lk.indexOf('benef') !== -1 || lk.indexOf('payee') !== -1) &&
                lk.indexOf('code') === -1 && lk.indexOf('count') === -1 && lk.indexOf('id') === -1 &&
                lk.indexOf('acc') === -1 && lk.indexOf('num') === -1 && lk.indexOf('amt') === -1 &&
                lk.indexOf('date') === -1 && lk.indexOf('status') === -1 && lk.indexOf('share') === -1) {
                var val = String(row[allKeys[j]]).trim();
                if (val && val !== '-' && val !== 'None' && val !== 'nan') {
                    rawValues.push(val);
                }
            }
        }
    }
    
    rawValues.forEach(function(rawStr) {
        // Strip out count suffixes like (+5 more) or (+ 2 more)
        var cleaned = rawStr.replace(/\(\s*\+\s*\d+\s+more\s*\)/gi, '').trim();
        // Split by pipe, semicolon, or newline
        var parts = cleaned.split(/[\r\n|;]+/);
        parts.forEach(function(part) {
            part = part.trim();
            if (!part) return;
            if (part.indexOf(',') !== -1 && part.length > 35) {
                var subParts = part.split(',');
                subParts.forEach(function(sp) {
                    var spClean = sp.trim();
                    if (spClean && spClean.length >= 2 && names.indexOf(spClean) === -1) {
                        names.push(spClean);
                    }
                });
            } else {
                if (part && part.length >= 2 && names.indexOf(part) === -1) {
                    names.push(part);
                }
            }
        });
    });
    
    return names;
}

function extractPartyNameFromRow(row) {
    var list = extractPartyNamesFromRow(row);
    return list.length > 0 ? list[0] : null;
}

async function addSelectedToPartyExclusion(containerId) {
    containerId = _getActiveVsContainerId(containerId);

    var checkedRows = getVsCheckedRows(containerId);
    if ((!checkedRows || checkedRows.length === 0) && typeof _vsState !== 'undefined' && _vsState && _vsState[containerId]) {
        var selIdx = _vsState[containerId].selectedRowIndex;
        if (selIdx !== undefined && selIdx !== null && selIdx >= 0 && _vsState[containerId].rows) {
            var selRow = _vsState[containerId].rows[selIdx];
            if (selRow) checkedRows = [selRow];
        }
    }
    
    var names = [];
    if (checkedRows && checkedRows.length > 0) {
        checkedRows.forEach(function(r) {
            var pnames = extractPartyNamesFromRow(r);
            pnames.forEach(function(pn) {
                if (pn && names.indexOf(pn) === -1) {
                    names.push(pn);
                }
            });
        });
    }

    // Fallback: If in Red Flags Summary View where summary rows do not contain party column directly (e.g. Check 17)
    if (names.length === 0 && typeof currentFlagData !== 'undefined' && currentFlagData && checkedRows && checkedRows.length > 0) {
        var summaryCols = currentFlagData.flagged_columns || Object.keys(checkedRows[0]).filter(function(c) { return c.charAt(0) !== '_'; });
        var accCol = summaryCols.find(function(c) {
            var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
            return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc' || cl.indexOf('group') !== -1;
        }) || summaryCols[0];
        
        var selectedKeys = [];
        checkedRows.forEach(function(r) {
            var val = r[accCol] !== undefined && r[accCol] !== null ? String(r[accCol]).trim() : '';
            if (val && selectedKeys.indexOf(val) === -1) selectedKeys.push(val);
        });

        if (currentFlagData.detail && currentFlagData.detail.length > 0) {
            var detCols = currentFlagData.detail_columns || Object.keys(currentFlagData.detail[0]).filter(function(c) { return c.charAt(0) !== '_'; });
            var detAccCol = detCols.find(function(c) {
                var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
                return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc' || cl.indexOf('group') !== -1;
            }) || detCols[0];
            
            var keySet = {};
            selectedKeys.forEach(function(k) { keySet[k] = true; keySet[k.replace(/^0+/, '')] = true; });
            
            currentFlagData.detail.forEach(function(dRow) {
                var dVal = dRow[detAccCol] !== undefined && dRow[detAccCol] !== null ? String(dRow[detAccCol]).trim() : '';
                if (keySet[dVal] || keySet[dVal.replace(/^0+/, '')]) {
                    var pnames = extractPartyNamesFromRow(dRow);
                    pnames.forEach(function(pn) {
                        if (pn && names.indexOf(pn) === -1) names.push(pn);
                    });
                }
            });
        } else if (window.pywebview && pywebview.api && pywebview.api.get_flag_detail_rows) {
            try {
                showToast('Retrieving party names for selected records…', 'info');
                var excOffset = 0;
                var excChunk = 5000;
                var excSeen = {};
                while (true) {
                    var res = await pywebview.api.get_flag_detail_rows(currentFlagData.flag_num, excOffset, excChunk, selectedKeys, accCol);
                    if (!res || !res.rows || res.rows.length === 0) break;
                    res.rows.forEach(function(dRow) {
                        var pnames = extractPartyNamesFromRow(dRow);
                        pnames.forEach(function(pn) {
                            if (pn && !excSeen[pn]) {
                                excSeen[pn] = true;
                                names.push(pn);
                            }
                        });
                    });
                    excOffset += res.rows.length;
                    if (res.total_rows === undefined || excOffset >= res.total_rows || res.rows.length < excChunk) break;
                }
            } catch(e) {
                console.error('Failed to fetch detail party names:', e);
            }
        }
    }

    _pendingExcludeParties = names.slice();
    renderExcludePartyModalTags();
    var inp = document.getElementById('exclude-party-manual-inp');
    if (inp) inp.value = '';
    var modal = document.getElementById('modal-exclude-party');
    if (modal) modal.style.display = 'flex';
}

function renderExcludePartyModalTags() {
    var container = document.getElementById('exclude-party-tags');
    if (!container) return;
    if (_pendingExcludeParties.length === 0) {
        container.innerHTML = '<span style="color:var(--text-muted); font-size:0.82rem; font-style:italic;">No party names selected from table. Type a party name below to add manually.</span>';
        return;
    }
    var html = '';
    _pendingExcludeParties.forEach(function(name, idx) {
        html += '<span class="excl-tag" style="background:rgba(239,68,68,0.15); color:#f87171; border:1px solid rgba(239,68,68,0.3); padding:4px 10px; border-radius:14px; font-size:0.8rem; display:inline-flex; align-items:center; gap:6px; margin:3px 4px;">' +
            _escHtml(name) +
            '<button type="button" onclick="removePendingExcludePartyTag(' + idx + ')" style="background:none; border:none; color:inherit; cursor:pointer; font-weight:bold; font-size:0.9rem; padding:0 2px; line-height:1;" title="Remove this party">✕</button>' +
        '</span>';
    });
    container.innerHTML = html;
}

function addManualExcludePartyTag() {
    var inp = document.getElementById('exclude-party-manual-inp');
    if (!inp || !inp.value.trim()) return;
    var val = inp.value.trim();
    if (_pendingExcludeParties.indexOf(val) === -1) {
        _pendingExcludeParties.push(val);
        renderExcludePartyModalTags();
    }
    inp.value = '';
}

function removePendingExcludePartyTag(idx) {
    if (idx >= 0 && idx < _pendingExcludeParties.length) {
        _pendingExcludeParties.splice(idx, 1);
        renderExcludePartyModalTags();
    }
}

function closeExcludePartyModal() {
    var modal = document.getElementById('modal-exclude-party');
    if (modal) modal.style.display = 'none';
}

async function confirmAppendPartyExclusions() {
    if (_pendingExcludeParties.length === 0) {
        showToast('No party names to exclude. Please select rows or type at least one.', 'warning');
        return;
    }

    var btn = document.getElementById('btn-confirm-exclude-party');
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Saving...';
    }

    try {
        var flagToRefresh = (typeof currentFlag !== 'undefined' && currentFlag) ? currentFlag : null;
        var res = await pywebview.api.append_party_exclusions(_pendingExcludeParties, flagToRefresh);
        if (btn) {
            btn.disabled = false;
            btn.textContent = '💾 Add & Refresh Results';
        }

        if (res && res.success) {
            closeExcludePartyModal();
            showToast('Added ' + (res.added_count || _pendingExcludeParties.length) + ' party name(s) to Exclusion Database! Re-running analysis...', 'success');
            clearAllTableSelections();
            
            // Invalidate ALL cached check results across the entire tool
            if (typeof analysisResults !== 'undefined') {
                for (var k in analysisResults) {
                    delete analysisResults[k];
                }
            }
            
            // Re-run the active flag analysis immediately
            if (flagToRefresh && typeof loadFlag === 'function') {
                loadFlag(flagToRefresh);
            }
        } else {
            showToast('Error adding exclusions: ' + (res ? res.error : 'Unknown error'), 'error');
        }
    } catch(e) {
        if (btn) {
            btn.disabled = false;
            btn.textContent = '💾 Add & Refresh Results';
        }
        showToast('Failed to append party exclusions: ' + e, 'error');
    }
}

async function exportSelectedRows(containerId) {
    containerId = _getActiveVsContainerId(containerId);
    var state = _vsState && _vsState[containerId];
    var checkedRows = getVsCheckedRows(containerId);
    if (!checkedRows || checkedRows.length === 0) {
        showToast('No rows selected to export', 'warning');
        return;
    }

    var cols = (state && state.columns && state.columns.length > 0)
        ? state.columns
        : (_tableData && _tableData.containerId === containerId && _tableData.columns ? _tableData.columns : Object.keys(checkedRows[0]).filter(function(c) { return c.charAt(0) !== '_'; }));

    var defaultName = 'Selected_' + checkedRows.length + '_Records';
    if (containerId === 'flag-table-container' && typeof currentFlag !== 'undefined' && currentFlag && typeof currentFlagData !== 'undefined' && currentFlagData) {
        var flagTitle = currentFlagData.flag_title || ('Flag_' + currentFlag);
        var cleanTitle = String(flagTitle).replace(/[^a-zA-Z0-9_-]/g, '_').replace(/_+/g, '_');
        var viewSuffix = (typeof currentFlagView !== 'undefined' && currentFlagView === 'summary') ? '_Summary_' : '_Detail_';
        defaultName = cleanTitle + viewSuffix + checkedRows.length + '_Records';
    } else if (containerId === 'payroll-flag-table-container' || containerId === 'payroll-table-container') {
        defaultName = 'Payroll_Selected_' + checkedRows.length + '_Records';
    } else if (containerId === 'epay-analyser-table-container') {
        defaultName = 'EPay_Selected_' + checkedRows.length + '_Records';
    }

    showExportSpinner('Exporting ' + checkedRows.length + ' selected records to Excel…');
    try {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_custom_rows(cols, checkedRows, defaultName, maskFlag);
        if (!res || res.cancelled) {
            hideExportSpinner();
        } else if (res.error) {
            hideExportSpinner();
            showToast('Export error: ' + res.error, 'error');
        }
    } catch(e) {
        hideExportSpinner();
        showToast('Export failed: ' + e, 'error');
    }
}

function _rowsHaveVouchers(rows) {
    if (!rows || rows.length === 0) return false;
    var sample = rows[0];
    var keys = Object.keys(sample);
    for (var i = 0; i < keys.length; i++) {
        var k = keys[i].toLowerCase().replace(/[^a-z0-9]/g, '');
        if (k.indexOf('voucher') !== -1 || k.indexOf('vchno') !== -1 || k === 'vch' || k.indexOf('efile') !== -1) {
            var val = sample[keys[i]];
            if (val !== undefined && val !== null && String(val).trim() !== '' && String(val).trim() !== '-') {
                return true;
            }
        }
    }
    return false;
}

async function exportSelectedVoucherFolders(containerId) {
    containerId = _getActiveVsContainerId(containerId);

    // Hide any open dropdown menus
    var expMenu = document.getElementById('export-menu');
    if (expMenu) expMenu.style.display = 'none';
    var epayExpMenu = document.getElementById('epay-export-menu');
    if (epayExpMenu) epayExpMenu.style.display = 'none';

    var checkedRows = getVsCheckedRows(containerId);

    // If no rows checked directly, check single selected row fallback
    if ((!checkedRows || checkedRows.length === 0) && _vsState && _vsState[containerId]) {
        var selIdx = _vsState[containerId].selectedRowIndex;
        if (selIdx !== undefined && selIdx !== null && selIdx >= 0 && _vsState[containerId].rows) {
            var selRow = _vsState[containerId].rows[selIdx];
            if (selRow) checkedRows = [selRow];
        }
    }

    if (!checkedRows || checkedRows.length === 0) {
        showToast('Please select at least one record by checking its checkbox to export.', 'warning');
        return;
    }

    var voucherRowsToExport = checkedRows;

    // Check if the checked rows are Summary rows (e.g. Red Flags Summary View) lacking voucher numbers
    var isSummaryView = (containerId === 'flag-table-container' && typeof currentFlagView !== 'undefined' && currentFlagView === 'summary');
    if (isSummaryView || !_rowsHaveVouchers(checkedRows)) {
        if (typeof currentFlagData !== 'undefined' && currentFlagData) {
            var summaryCols = currentFlagData.flagged_columns || Object.keys(checkedRows[0]).filter(function(c) { return c.charAt(0) !== '_'; });
            var accCol = summaryCols.find(function(c) {
                var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
                return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc' || cl.indexOf('group') !== -1;
            }) || summaryCols[0];

            var selectedAccList = [];
            checkedRows.forEach(function(r) {
                var val = r[accCol];
                if (val !== undefined && val !== null) {
                    var sVal = String(val).trim();
                    if (sVal && selectedAccList.indexOf(sVal) === -1) {
                        selectedAccList.push(sVal);
                    }
                }
            });

            // 1. Check if currentFlagData.detail already in memory
            if (currentFlagData.detail && currentFlagData.detail.length > 0) {
                var detCols = currentFlagData.detail_columns || Object.keys(currentFlagData.detail[0]).filter(function(c) { return c.charAt(0) !== '_'; });
                var detAccCol = detCols.find(function(c) {
                    var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
                    return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc' || cl.indexOf('group') !== -1;
                }) || detCols[0];
                var accSet = {};
                selectedAccList.forEach(function(a) { accSet[a] = true; accSet[a.replace(/^0+/, '')] = true; });
                voucherRowsToExport = currentFlagData.detail.filter(function(r) {
                    var a = r[detAccCol];
                    if (a === undefined || a === null) return false;
                    var s = String(a).trim();
                    return !!(accSet[s] || accSet[s.replace(/^0+/, '')]);
                });
            } else if (window.pywebview && pywebview.api && pywebview.api.get_flag_detail_rows) {
                // Fetch all detail voucher rows across paginated chunks from SQLite backend
                showExportSpinner('Loading voucher records for selected accounts…');
                try {
                    var vchOffset = 0;
                    var vchChunk = 10000;
                    var allDetRows = [];
                    while (true) {
                        var detRes = await pywebview.api.get_flag_detail_rows(currentFlagData.flag_num, vchOffset, vchChunk, selectedAccList, accCol);
                        if (!detRes || !detRes.rows || detRes.rows.length === 0) break;
                        allDetRows = allDetRows.concat(detRes.rows);
                        vchOffset += detRes.rows.length;
                        if (detRes.total_rows === undefined || vchOffset >= detRes.total_rows || detRes.rows.length < vchChunk) break;
                    }
                    hideExportSpinner();
                    if (allDetRows.length > 0) {
                        voucherRowsToExport = allDetRows;
                    } else {
                        showToast('No voucher records found in database for the selected accounts.', 'warning');
                        return;
                    }
                } catch(e) {
                    hideExportSpinner();
                    showToast('Failed to load voucher details: ' + e, 'error');
                    return;
                }
            }
        }
    }

    if (!voucherRowsToExport || voucherRowsToExport.length === 0) {
        showToast('Please select at least one voucher by checking its checkbox to export.', 'warning');
        return;
    }

    // In Desktop mode, prompt user for destination directory; in Web Server mode, auto-export & download ZIP
    var targetDir = null;
    if (!window.isWebMode && window.pywebview && pywebview.api && pywebview.api.select_folder) {
        try {
            targetDir = await pywebview.api.select_folder();
            if (!targetDir) {
                // User cancelled directory dialog
                return;
            }
        } catch(e) {
            console.error('Error selecting folder:', e);
        }
    }

    showExportSpinner('Exporting ' + voucherRowsToExport.length + ' voucher folders…');
    try {
        var res = await pywebview.api.export_selected_voucher_folders(voucherRowsToExport, targetDir);
        hideExportSpinner();
        if (res && res.error) {
            showToast('Export error: ' + res.error, 'error');
            return;
        }
        if (res && res.cancelled) {
            return;
        }
        if (res && res.success) {
            var copied = res.copied_count || 0;
            var missing = res.missing_count || 0;
            var total = res.total || voucherRowsToExport.length;
            var target = res.target_dir || targetDir;
            var folderName = target.split('\\').pop().split('/').pop();

            if (copied > 0) {
                var statsMsg = copied + ' of ' + total + ' voucher folders exported' + (missing > 0 ? ' (' + missing + ' not downloaded)' : '');
                showToast('✅ ' + statsMsg, 'success');
                showExportDoneDialog(folderName + ' (' + statsMsg + ')', target, 'Voucher Folders');
            } else {
                showToast('⚠️ None of the ' + total + ' selected vouchers were found on disk to export.', 'warning');
            }
        }
    } catch(err) {
        hideExportSpinner();
        showToast('Export failed: ' + err, 'error');
    }
}

// ── Row Click & Split-Pane Inspector Triggers ─────────────────
function _vsRowClick(containerId, originalIndex, event) {
    var state = _vsState[containerId];
    if (!state || !state.rows) return;
    var row = state.rows[originalIndex];
    if (!row) return;

    window._lastSelectedRow = row;
    state.selectedRowIndex = originalIndex;

    // Update active highlight in DOM
    var tbody = document.getElementById(containerId + '-tbody');
    if (tbody) {
        tbody.querySelectorAll('tr.selected-table-row').forEach(function(r) {
            r.classList.remove('selected-table-row');
        });
        var tr = tbody.querySelector('tr[data-orig-idx="' + originalIndex + '"]');
        if (tr) tr.classList.add('selected-table-row');
    }
}

function _vsRowDblClick(containerId, originalIndex, event) {
    var state = _vsState[containerId];
    if (!state || !state.rows) return;
    var row = state.rows[originalIndex];
    if (row && typeof openInspector === 'function') {
        openInspector(row);
    }
}

// ── Column Visibility & Layout Presets ────────────────────────
function toggleColumnVisibilityMenu(event, containerId) {
    if (event) {
        event.stopPropagation();
        event.preventDefault();
    }
    var btn = null;
    if (event && event.target) {
        btn = event.target.closest('button');
    }
    if (!btn) {
        btn = document.querySelector('button[onclick*="toggleColumnVisibilityMenu"]');
    }

    var menuId = containerId + '-col-menu';
    var existingMenu = document.getElementById(menuId);

    // If menu is currently visible, toggle close
    if (existingMenu && existingMenu.style.display === 'flex') {
        existingMenu.style.display = 'none';
        return;
    }

    // Always re-create/refresh the menu contents so it reflects current view columns (Summary vs Detail)
    if (existingMenu) {
        existingMenu.remove();
    }

    var menu = _createColumnVisibilityMenu(containerId, btn);
    if (!menu) return;

    document.body.appendChild(menu);

    if (btn) {
        var rect = btn.getBoundingClientRect();
        var menuWidth = 260;
        var top = rect.bottom + 6;
        var left = rect.right - menuWidth;
        if (left < 10) left = 10;
        if (left + menuWidth > window.innerWidth - 10) {
            left = window.innerWidth - menuWidth - 10;
        }
        menu.style.position = 'fixed';
        menu.style.top = top + 'px';
        menu.style.left = left + 'px';
        menu.style.zIndex = '99999';
    }

    menu.style.display = 'flex';
}

// ── Drag & Drop Table Header Reordering ───────────────────────
var _draggedColMeta = null;
var _isHeaderDragging = false;

function _onColHeaderDragStart(e, containerId, colIndex) {
    _isHeaderDragging = true;
    _draggedColMeta = { containerId: containerId, fromIndex: colIndex };
    if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = 'move';
        try { e.dataTransfer.setData('text/plain', String(colIndex)); } catch(_) {}
    }
    var th = e.target.closest('th');
    if (th) th.classList.add('th-dragging');
}

function _onColHeaderDragOver(e, containerId, targetIndex) {
    if (!_draggedColMeta || _draggedColMeta.containerId !== containerId) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    var th = e.target.closest('th');
    if (!th) return;
    var rect = th.getBoundingClientRect();
    var isLeft = (e.clientX - rect.left) < (rect.width / 2);
    th.classList.remove('th-drop-target-left', 'th-drop-target-right');
    th.classList.add(isLeft ? 'th-drop-target-left' : 'th-drop-target-right');
}

function _onColHeaderDragLeave(e) {
    var th = e.target.closest('th');
    if (th) th.classList.remove('th-drop-target-left', 'th-drop-target-right');
}

function _onColHeaderDragEnd(e) {
    var th = e.target.closest('th');
    if (th) th.classList.remove('th-dragging', 'th-drop-target-left', 'th-drop-target-right');
    document.querySelectorAll('th.th-drop-target-left, th.th-drop-target-right, th.th-dragging').forEach(function(el) {
        el.classList.remove('th-drop-target-left', 'th-drop-target-right', 'th-dragging');
    });
    setTimeout(function() { _isHeaderDragging = false; }, 120);
}

function _onColHeaderDrop(e, containerId, targetIndex) {
    e.preventDefault();
    var th = e.target.closest('th');
    var isLeft = true;
    if (th) {
        var rect = th.getBoundingClientRect();
        isLeft = (e.clientX - rect.left) < (rect.width / 2);
    }
    document.querySelectorAll('th.th-drop-target-left, th.th-drop-target-right, th.th-dragging').forEach(function(el) {
        el.classList.remove('th-drop-target-left', 'th-drop-target-right', 'th-dragging');
    });

    var fromIndex = _draggedColMeta ? _draggedColMeta.fromIndex : -1;
    _draggedColMeta = null;
    setTimeout(function() { _isHeaderDragging = false; }, 120);

    if (fromIndex === -1 || fromIndex === undefined || fromIndex === targetIndex) return;

    var newIndex = isLeft ? targetIndex : (targetIndex + 1);
    if (fromIndex < newIndex) newIndex--;
    if (fromIndex === newIndex) return;

    moveColumnIndex(containerId, fromIndex, newIndex);
}

function moveColumnIndex(containerId, fromIndex, toIndex) {
    var state = _vsState[containerId];
    if (!state || !state.columns) return;
    if (fromIndex < 0 || fromIndex >= state.columns.length) return;
    if (toIndex < 0 || toIndex >= state.columns.length) return;

    var movedCol = state.columns.splice(fromIndex, 1)[0];
    state.columns.splice(toIndex, 0, movedCol);

    // Synchronize relative order in state.allColumns
    if (state.allColumns && Array.isArray(state.allColumns)) {
        var afIdx = state.allColumns.indexOf(movedCol);
        if (afIdx !== -1) {
            state.allColumns.splice(afIdx, 1);
            var refCol = (toIndex > 0) ? state.columns[toIndex - 1] : null;
            var insertPos = refCol ? (state.allColumns.indexOf(refCol) + 1) : 0;
            if (insertPos < 0) insertPos = 0;
            state.allColumns.splice(insertPos, 0, movedCol);
        }
    }

    // Save custom column order
    _saveCustomColOrder(containerId, state.columns);

    var opts = Object.assign({}, state.options, { preserveFilters: true });
    renderDataTable(containerId, state.columns, state.rows, opts);

    if (typeof showToast === 'function') {
        showToast('Moved "' + movedCol + '" to position ' + (toIndex + 1), 'info');
    }
}

function _moveColOrder(containerId, colName, direction, event) {
    if (event) {
        event.stopPropagation();
        event.preventDefault();
    }
    var state = _vsState[containerId];
    if (!state) return;

    var curCols = state.columns || [];
    var idx = curCols.indexOf(colName);
    if (idx !== -1) {
        var targetIdx = idx + direction;
        if (targetIdx >= 0 && targetIdx < curCols.length) {
            moveColumnIndex(containerId, idx, targetIdx);
            _refreshColumnVisibilityMenu(containerId);
        }
    } else if (state.allColumns) {
        // If hidden, reorder in allColumns list
        var aIdx = state.allColumns.indexOf(colName);
        var aTarget = aIdx + direction;
        if (aIdx !== -1 && aTarget >= 0 && aTarget < state.allColumns.length) {
            var moved = state.allColumns.splice(aIdx, 1)[0];
            state.allColumns.splice(aTarget, 0, moved);
            _refreshColumnVisibilityMenu(containerId);
        }
    }
}

function _saveCustomColOrder(containerId, cols) {
    try {
        var storageKey = 'ti_col_order_' + containerId;
        if (typeof currentFlag !== 'undefined' && currentFlag) {
            storageKey += '_flag_' + currentFlag;
        }
        if (typeof currentFlagView !== 'undefined' && currentFlagView) {
            storageKey += '_' + currentFlagView;
        }
        localStorage.setItem(storageKey, JSON.stringify(cols));
    } catch(e) {}
}

function _clearCustomColOrder(containerId) {
    try {
        var storageKey = 'ti_col_order_' + containerId;
        if (typeof currentFlag !== 'undefined' && currentFlag) {
            storageKey += '_flag_' + currentFlag;
        }
        if (typeof currentFlagView !== 'undefined' && currentFlagView) {
            storageKey += '_' + currentFlagView;
        }
        localStorage.removeItem(storageKey);
    } catch(e) {}
}

function _getCustomColOrder(containerId) {
    try {
        var storageKey = 'ti_col_order_' + containerId;
        if (typeof currentFlag !== 'undefined' && currentFlag) {
            storageKey += '_flag_' + currentFlag;
        }
        if (typeof currentFlagView !== 'undefined' && currentFlagView) {
            storageKey += '_' + currentFlagView;
        }
        var raw = localStorage.getItem(storageKey);
        if (raw) return JSON.parse(raw);
    } catch(e) {}
    return null;
}

// Menu item Drag & Drop reordering
var _draggedMenuCol = null;

function _onColMenuItemDragStart(e, containerId, col) {
    _draggedMenuCol = { containerId: containerId, col: col };
    if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = 'move';
        try { e.dataTransfer.setData('text/plain', col); } catch(_) {}
    }
    var item = e.target.closest('.column-list-item');
    if (item) item.classList.add('col-menu-dragging');
}

function _onColMenuItemDragOver(e) {
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    var item = e.target.closest('.column-list-item');
    if (!item) return;
    var rect = item.getBoundingClientRect();
    var isTop = (e.clientY - rect.top) < (rect.height / 2);
    item.classList.remove('col-menu-drop-before', 'col-menu-drop-after');
    item.classList.add(isTop ? 'col-menu-drop-before' : 'col-menu-drop-after');
}

function _onColMenuItemDragLeave(e) {
    var item = e.target.closest('.column-list-item');
    if (item) item.classList.remove('col-menu-drop-before', 'col-menu-drop-after');
}

function _onColMenuItemDrop(e, containerId, targetCol) {
    e.preventDefault();
    var item = e.target.closest('.column-list-item');
    var isTop = true;
    if (item) {
        var rect = item.getBoundingClientRect();
        isTop = (e.clientY - rect.top) < (rect.height / 2);
    }
    document.querySelectorAll('.col-menu-drop-before, .col-menu-drop-after, .col-menu-dragging').forEach(function(el) {
        el.classList.remove('col-menu-drop-before', 'col-menu-drop-after', 'col-menu-dragging');
    });

    var fromCol = _draggedMenuCol ? _draggedMenuCol.col : null;
    _draggedMenuCol = null;
    if (!fromCol || fromCol === targetCol) return;

    var state = _vsState[containerId];
    if (!state) return;

    var fromIdx = state.columns.indexOf(fromCol);
    var targetIdx = state.columns.indexOf(targetCol);
    if (fromIdx !== -1 && targetIdx !== -1) {
        var newIdx = isTop ? targetIdx : (targetIdx + 1);
        if (fromIdx < newIdx) newIdx--;
        moveColumnIndex(containerId, fromIdx, newIdx);
    } else if (state.allColumns) {
        var aFrom = state.allColumns.indexOf(fromCol);
        var aTarget = state.allColumns.indexOf(targetCol);
        if (aFrom !== -1 && aTarget !== -1) {
            var moved = state.allColumns.splice(aFrom, 1)[0];
            var aNew = isTop ? aTarget : (aTarget + 1);
            if (aFrom < aNew) aNew--;
            state.allColumns.splice(aNew, 0, moved);
            _refreshColumnVisibilityMenu(containerId);
        }
    }
    _refreshColumnVisibilityMenu(containerId);
}

function _buildColumnListItem(containerId, col, isVisible) {
    var item = document.createElement('div');
    item.className = 'column-list-item';
    item.setAttribute('data-col', col);
    item.setAttribute('draggable', 'true');
    item.ondragstart = function(e) { _onColMenuItemDragStart(e, containerId, col); };
    item.ondragover = function(e) { _onColMenuItemDragOver(e); };
    item.ondragleave = function(e) { _onColMenuItemDragLeave(e); };
    item.ondrop = function(e) { _onColMenuItemDrop(e, containerId, col); };

    var safeCol = _escHtml(col).replace(/'/g, "\\'");
    item.innerHTML = 
        '<span class="col-drag-handle" title="Drag up/down to reorder">⠿</span>' +
        '<input type="checkbox" ' + (isVisible ? 'checked' : '') + ' onchange="toggleColumnVisibility(\'' + containerId + '\', \'' + safeCol + '\', this.checked)">' +
        '<span class="col-name-label" style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; padding:0 4px;" title="' + _escHtml(col) + '">' + _escHtml(col) + '</span>' +
        '<div class="col-order-btn-group">' +
            '<button type="button" class="col-order-btn" onclick="_moveColOrder(\'' + containerId + '\', \'' + safeCol + '\', -1, event)" title="Move Up">▲</button>' +
            '<button type="button" class="col-order-btn" onclick="_moveColOrder(\'' + containerId + '\', \'' + safeCol + '\', 1, event)" title="Move Down">▼</button>' +
        '</div>';
    return item;
}

function _refreshColumnVisibilityMenu(containerId) {
    var menu = document.getElementById(containerId + '-col-menu');
    if (!menu) return;
    var listContainer = document.getElementById(containerId + '-col-list');
    if (!listContainer) return;
    var state = _vsState[containerId];
    if (!state) return;

    var allCols = state.allColumns || state.columns;
    listContainer.innerHTML = '';
    allCols.forEach(function(col) {
        var isVisible = state.columns.indexOf(col) !== -1;
        var item = _buildColumnListItem(containerId, col, isVisible);
        listContainer.appendChild(item);
    });

    var countBadge = document.getElementById(containerId + '-col-count');
    if (countBadge) {
        countBadge.textContent = 'Visible: ' + state.columns.length + '/' + allCols.length;
    }
}

function _createColumnVisibilityMenu(containerId, anchorBtn) {
    var state = _vsState[containerId];
    if (!state) return null;

    var menu = document.createElement('div');
    menu.id = containerId + '-col-menu';
    menu.className = 'column-visibility-menu';
    menu.style.display = 'none';

    var presetsBar = document.createElement('div');
    presetsBar.className = 'column-presets-bar';
    presetsBar.innerHTML = 
        '<span class="column-preset-chip" onclick="applyColumnPreset(\'' + containerId + '\', \'all\')">All</span>' +
        '<span class="column-preset-chip" onclick="applyColumnPreset(\'' + containerId + '\', \'fraud\')">Fraud Focus</span>' +
        '<span class="column-preset-chip" onclick="applyColumnPreset(\'' + containerId + '\', \'vlc\')">VLC Scheme</span>' +
        '<span class="column-preset-chip" onclick="applyColumnPreset(\'' + containerId + '\', \'reset\')">Reset</span>';
    menu.appendChild(presetsBar);

    var allCols = state.allColumns || state.columns;
    state.allColumns = allCols.slice();

    var hint = document.createElement('div');
    hint.className = 'column-organize-hint';
    hint.innerHTML = '<span>Drag ⠿ or click ▲▼ to order</span><span class="column-count-badge" id="' + containerId + '-col-count">Visible: ' + state.columns.length + '/' + allCols.length + '</span>';
    menu.appendChild(hint);

    var searchInput = document.createElement('input');
    searchInput.type = 'text';
    searchInput.className = 'column-search-input';
    searchInput.placeholder = 'Search columns…';
    searchInput.style.cssText = 'margin:6px 12px 4px; padding:4px 8px; font-size:0.75rem; background:rgba(0,0,0,0.3); border:1px solid var(--border-color); border-radius:4px; color:var(--text-primary); outline:none;';
    searchInput.oninput = function() {
        var query = this.value.toLowerCase().trim();
        var items = listContainer.querySelectorAll('.column-list-item');
        items.forEach(function(it) {
            var name = (it.getAttribute('data-col') || '').toLowerCase();
            it.style.display = (!query || name.indexOf(query) !== -1) ? 'flex' : 'none';
        });
    };
    menu.appendChild(searchInput);

    var listContainer = document.createElement('div');
    listContainer.className = 'column-list-container';
    listContainer.id = containerId + '-col-list';

    allCols.forEach(function(col) {
        var isVisible = state.columns.indexOf(col) !== -1;
        var item = _buildColumnListItem(containerId, col, isVisible);
        listContainer.appendChild(item);
    });

    menu.appendChild(listContainer);
    return menu;
}

// Global outside-click listener for column visibility menus
document.addEventListener('click', function(e) {
    var colMenus = document.querySelectorAll('.column-visibility-menu');
    colMenus.forEach(function(menu) {
        if (menu && menu.style.display === 'flex') {
            if (!menu.contains(e.target) && !e.target.closest('button[onclick*="toggleColumnVisibilityMenu"]')) {
                menu.style.display = 'none';
            }
        }
    });
});

function toggleColumnVisibility(containerId, colName, isVisible) {
    var state = _vsState[containerId];
    if (!state) return;
    if (!state.allColumns) state.allColumns = state.columns.slice();

    if (isVisible) {
        if (state.columns.indexOf(colName) === -1) {
            var newCols = state.allColumns.filter(function(c) {
                return state.columns.indexOf(c) !== -1 || c === colName;
            });
            state.columns = newCols;
        }
    } else {
        if (state.columns.length <= 1) {
            showToast('At least one column must remain visible', 'warning');
            return;
        }
        state.columns = state.columns.filter(function(c) { return c !== colName; });
    }

    _saveCustomColOrder(containerId, state.columns);
    renderDataTable(containerId, state.columns, state.rows, state.options);
    _refreshColumnVisibilityMenu(containerId);
}

function applyColumnPreset(containerId, presetType) {
    var state = _vsState[containerId];
    if (!state) return;
    var master = state.allColumns || state.columns;
    state.allColumns = master.slice();

    var selectedCols = [];
    if (presetType === 'all') {
        selectedCols = master.slice();
    } else if (presetType === 'fraud') {
        var fraudKeywords = ['account', 'amt', 'amount', 'ddo', 'party', 'benf', 'name', 'token', 'date', 'status', 'voucher'];
        selectedCols = master.filter(function(c) {
            var cl = c.toLowerCase();
            return fraudKeywords.some(function(kw) { return cl.includes(kw); });
        });
        if (selectedCols.length === 0) selectedCols = master.slice(0, 6);
    } else if (presetType === 'vlc') {
        var vlcKeywords = ['account', 'party', 'name', 'vlc_', 'vlc', 'head', 'major', 'scheme', 'detail', 'voucher', 'amount', 'ddo', 'month', 'year'];
        selectedCols = master.filter(function(c) {
            var cl = c.toLowerCase();
            return vlcKeywords.some(function(kw) { return cl.includes(kw); });
        });
        if (selectedCols.length === 0) selectedCols = master.slice(0, 6);
    } else if (presetType === 'reset') {
        _clearCustomColOrder(containerId);
        if (state.options && state.options.defaultColumns && Array.isArray(state.options.defaultColumns)) {
            selectedCols = state.options.defaultColumns.slice();
        } else {
            selectedCols = master.slice(0, 15);
        }
    } else {
        selectedCols = master.slice();
    }

    state.columns = selectedCols;
    _saveCustomColOrder(containerId, state.columns);
    renderDataTable(containerId, state.columns, state.rows, state.options);
    _refreshColumnVisibilityMenu(containerId);
}


// ── Non-Blocking Custom Confirmation Modal Dialog ─────────────
var _activeConfirmResolver = null;

function showConfirmDialog(title, message, okText, okColor) {
    okText = okText || 'OK';
    okColor = okColor || '#dc2626';
    return new Promise(function(resolve) {
        _activeConfirmResolver = resolve;
        var modal = document.getElementById('custom-confirm-modal');
        var titleEl = document.getElementById('custom-confirm-title');
        var msgEl = document.getElementById('custom-confirm-message');
        var okBtn = document.getElementById('custom-confirm-ok-btn');
        
        if (titleEl) titleEl.textContent = title;
        if (msgEl) {
            msgEl.textContent = message;
            msgEl.style.whiteSpace = 'pre-wrap';
        }
        if (okBtn) {
            okBtn.textContent = okText;
            okBtn.style.background = okColor;
        }
        if (modal) modal.style.display = 'flex';
    });
}

function closeCustomConfirm(confirmed) {
    var modal = document.getElementById('custom-confirm-modal');
    if (modal) modal.style.display = 'none';
    if (typeof _a11yRefresh === 'function') _a11yRefresh(false);
    if (typeof _activeConfirmResolver === 'function') {
        _activeConfirmResolver(confirmed);
        _activeConfirmResolver = null;
    }
}

// ── Modal accessibility: dialog semantics, focus trap, focus restore ──
var _modalA11yActive = null;
var _modalA11yReturnFocus = null;

function _a11yVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    if (el.hidden) return false;
    var rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) return false;
    var style = window.getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden';
}

function _a11yModalFor(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.classList && (el.classList.contains('modal-overlay') || el.classList.contains('custom-modal-overlay'))) {
        return el;
    }
    return el.closest ? el.closest('.modal-overlay, .custom-modal-overlay') : null;
}

function _a11yTopModal() {
    var nodes = document.querySelectorAll('.modal-overlay, .custom-modal-overlay');
    var top = null;
    for (var i = 0; i < nodes.length; i++) {
        if (_a11yVisible(nodes[i])) top = nodes[i];
    }
    return top;
}

function _a11yDialogContent(overlay) {
    return overlay.querySelector('.modal-content, .custom-modal') || overlay;
}

function _a11yFocusables(root) {
    var sel = 'a[href], area[href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), iframe, object, embed, [contenteditable="true"], [tabindex]:not([tabindex="-1"])';
    var all = root.querySelectorAll(sel);
    var out = [];
    for (var i = 0; i < all.length; i++) {
        var el = all[i];
        if (!_a11yVisible(el)) continue;
        if (el.offsetParent === null && el !== document.activeElement) continue;
        out.push(el);
    }
    return out;
}

function initModalA11y(root) {
    var scope = (root && root.querySelectorAll) ? root : document;
    var overlays = scope.querySelectorAll ? scope.querySelectorAll('.modal-overlay, .custom-modal-overlay') : [];
    for (var i = 0; i < overlays.length; i++) {
        var overlay = overlays[i];
        var content = _a11yDialogContent(overlay);
        if (!content || content === overlay) continue;
        if (!content.hasAttribute('role')) content.setAttribute('role', 'dialog');
        content.setAttribute('aria-modal', 'true');
        if (!content.hasAttribute('tabindex')) content.setAttribute('tabindex', '-1');
        if (!content.hasAttribute('aria-labelledby') && !content.hasAttribute('aria-label')) {
            var heading = content.querySelector('h1, h2, h3, h4, [id$="-title"]');
            if (heading) {
                if (!heading.id) heading.id = (overlay.id || 'modal') + '-a11y-title';
                content.setAttribute('aria-labelledby', heading.id);
            } else {
                content.setAttribute('aria-label', 'Dialog');
            }
        }
    }
}

function _a11yFocusDialog(overlay) {
    var content = _a11yDialogContent(overlay);
    var focusables = _a11yFocusables(content);
    if (focusables.length) {
        var preferred = null;
        for (var i = 0; i < focusables.length; i++) {
            var tag = focusables[i].tagName;
            if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') { preferred = focusables[i]; break; }
        }
        (preferred || focusables[0]).focus();
    } else if (content && content.focus) {
        content.focus();
    }
}

function _a11yRefresh(initNew) {
    if (initNew) initModalA11y(document);
    var top = _a11yTopModal();
    if (top === _modalA11yActive) return;
    if (!top) {
        if (_modalA11yReturnFocus && document.contains(_modalA11yReturnFocus)) {
            try { _modalA11yReturnFocus.focus(); } catch (e) {}
        }
        _modalA11yReturnFocus = null;
        _modalA11yActive = null;
        return;
    }
    if (!_modalA11yActive) _modalA11yReturnFocus = document.activeElement;
    _modalA11yActive = top;
    setTimeout(function() {
        if (_modalA11yActive !== top) return;
        var content = _a11yDialogContent(top);
        if (content && content.contains(document.activeElement)) return;
        _a11yFocusDialog(top);
    }, 30);
}

var _a11yRefreshScheduled = false;
function _a11yScheduleRefresh(initNew) {
    if (initNew) initModalA11y(document);
    if (_a11yRefreshScheduled) return;
    _a11yRefreshScheduled = true;
    var done = false;
    var run = function() {
        if (done) return;
        done = true;
        _a11yRefreshScheduled = false;
        _a11yRefresh(false);
    };
    // rAF keeps this cheap; the timeout fallback still runs when the page is
    // in a background/hidden tab and animation frames are paused.
    if (window.requestAnimationFrame) window.requestAnimationFrame(run);
    setTimeout(run, 60);
}

if (typeof document !== 'undefined') {
    var _a11yStart = function() {
        initModalA11y(document);
        if (typeof MutationObserver !== 'undefined' && document.body) {
            var observer = new MutationObserver(function(mutations) {
                var newDialog = false;
                for (var i = 0; i < mutations.length; i++) {
                    var m = mutations[i];
                    if (m.type === 'childList') {
                        for (var j = 0; j < m.addedNodes.length; j++) {
                            var n = m.addedNodes[j];
                            if (n.nodeType === 1 && (n.matches('.modal-overlay, .custom-modal-overlay') ||
                                    n.querySelector('.modal-overlay, .custom-modal-overlay'))) {
                                newDialog = true;
                                break;
                            }
                        }
                    }
                }
                _a11yScheduleRefresh(newDialog);
            });
            observer.observe(document.body, {
                subtree: true,
                childList: true,
                attributes: true,
                attributeFilter: ['style', 'class']
            });
        }
        document.addEventListener('keydown', function(e) {
            if (e.key !== 'Tab' && e.key !== 'Escape') return;
            var top = _a11yTopModal();
            if (!top) return;
            if (e.key === 'Escape') {
                if (top.id === 'custom-confirm-modal') { e.preventDefault(); closeCustomConfirm(false); }
                else if (top.id === 'custom-alert-dialog') { e.preventDefault(); closeCustomAlert(); }
                else if (top.id === 'custom-prompt-dialog') { e.preventDefault(); closeCustomPrompt(null); }
                return;
            }
            var content = _a11yDialogContent(top);
            var focusables = _a11yFocusables(content);
            if (!focusables.length) {
                e.preventDefault();
                if (content.focus) content.focus();
                return;
            }
            var first = focusables[0];
            var last = focusables[focusables.length - 1];
            var active = document.activeElement;
            if (e.shiftKey) {
                if (active === first || !content.contains(active)) { e.preventDefault(); last.focus(); }
            } else if (active === last || !content.contains(active)) {
                e.preventDefault();
                first.focus();
            }
        }, true);
        _a11yScheduleRefresh(false);
    };
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', _a11yStart, { once: true });
    } else {
        _a11yStart();
    }
}

// ── In-app alert dialog (replaces blocking window.alert) ──────
var _activeAlertResolver = null;

function _ensureAppDialog(id, html) {
    var el = document.getElementById(id);
    if (el) return el;
    el = document.createElement('div');
    el.id = id;
    el.className = 'modal-overlay';
    el.style.display = 'none';
    el.style.zIndex = '999999';
    el.innerHTML = html;
    document.body.appendChild(el);
    return el;
}

function showAlertDialog(title, message, okText) {
    return new Promise(function(resolve) {
        var modal = _ensureAppDialog('custom-alert-dialog',
            '<div class="modal-content" style="max-width:460px;border-radius:10px;">' +
                '<div class="modal-header">' +
                    '<h3 id="custom-alert-title">Notice</h3>' +
                    '<button type="button" class="modal-close" aria-label="Close dialog" data-dialog-close="1">✕</button>' +
                '</div>' +
                '<div class="modal-body" id="custom-alert-message" style="white-space:pre-wrap;font-size:0.9rem;line-height:1.55;"></div>' +
                '<div class="modal-footer">' +
                    '<button type="button" class="btn btn-primary" id="custom-alert-ok">OK</button>' +
                '</div>' +
            '</div>');
        if (modal.dataset.bound !== '1') {
            modal.addEventListener('click', function(e) { if (e.target === modal) closeCustomAlert(); });
            var closeBtn = modal.querySelector('[data-dialog-close="1"]');
            if (closeBtn) closeBtn.addEventListener('click', closeCustomAlert);
            var okBtn = document.getElementById('custom-alert-ok');
            if (okBtn) okBtn.addEventListener('click', closeCustomAlert);
            modal.dataset.bound = '1';
        }
        var titleEl = document.getElementById('custom-alert-title');
        var msgEl = document.getElementById('custom-alert-message');
        var okEl = document.getElementById('custom-alert-ok');
        if (titleEl) titleEl.textContent = title || 'Notice';
        if (msgEl) msgEl.textContent = message || '';
        if (okEl) okEl.textContent = okText || 'OK';
        _activeAlertResolver = resolve;
        modal.style.display = 'flex';
    });
}

function closeCustomAlert() {
    var modal = document.getElementById('custom-alert-dialog');
    if (modal) modal.style.display = 'none';
    if (typeof _a11yRefresh === 'function') _a11yRefresh(false);
    if (typeof _activeAlertResolver === 'function') {
        _activeAlertResolver(true);
        _activeAlertResolver = null;
    }
}

// ── In-app prompt dialog (replaces blocking window.prompt) ────
var _activePromptResolver = null;

function showPromptDialog(title, message, defaultValue, placeholder) {
    return new Promise(function(resolve) {
        var modal = _ensureAppDialog('custom-prompt-dialog',
            '<div class="modal-content" style="max-width:480px;border-radius:10px;">' +
                '<div class="modal-header">' +
                    '<h3 id="custom-prompt-title">Input</h3>' +
                    '<button type="button" class="modal-close" aria-label="Close dialog" data-prompt-cancel="1">✕</button>' +
                '</div>' +
                '<div class="modal-body">' +
                    '<label id="custom-prompt-message" for="custom-prompt-input" style="display:block;white-space:pre-wrap;font-size:0.9rem;line-height:1.5;margin-bottom:10px;"></label>' +
                    '<input type="text" id="custom-prompt-input" style="width:100%;" />' +
                '</div>' +
                '<div class="modal-footer">' +
                    '<button type="button" class="btn btn-secondary" data-prompt-cancel="1">Cancel</button>' +
                    '<button type="button" class="btn btn-primary" id="custom-prompt-ok">OK</button>' +
                '</div>' +
            '</div>');
        var input = document.getElementById('custom-prompt-input');
        if (modal.dataset.bound !== '1') {
            modal.addEventListener('click', function(e) { if (e.target === modal) closeCustomPrompt(null); });
            var cancels = modal.querySelectorAll('[data-prompt-cancel="1"]');
            for (var i = 0; i < cancels.length; i++) {
                cancels[i].addEventListener('click', function() { closeCustomPrompt(null); });
            }
            var okBtn = document.getElementById('custom-prompt-ok');
            if (okBtn) okBtn.addEventListener('click', function() { closeCustomPrompt(input ? input.value : ''); });
            if (input) {
                input.addEventListener('keydown', function(e) {
                    if (e.key === 'Enter') { e.preventDefault(); closeCustomPrompt(input.value); }
                });
            }
            modal.dataset.bound = '1';
        }
        var titleEl = document.getElementById('custom-prompt-title');
        var msgEl = document.getElementById('custom-prompt-message');
        if (titleEl) titleEl.textContent = title || 'Input';
        if (msgEl) msgEl.textContent = message || '';
        if (input) {
            input.value = defaultValue === undefined || defaultValue === null ? '' : String(defaultValue);
            input.placeholder = placeholder || '';
        }
        _activePromptResolver = resolve;
        modal.style.display = 'flex';
        setTimeout(function() { if (input) { input.focus(); input.select(); } }, 30);
    });
}

function closeCustomPrompt(value) {
    var modal = document.getElementById('custom-prompt-dialog');
    if (modal) modal.style.display = 'none';
    if (typeof _a11yRefresh === 'function') _a11yRefresh(false);
    if (typeof _activePromptResolver === 'function') {
        _activePromptResolver(value === undefined ? null : value);
        _activePromptResolver = null;
    }
}

function retractSelectionDockOnReset() {
    var dock = document.getElementById('table-selection-dock');
    if (dock) dock.style.display = 'none';
    
    // Clear selection state in virtual scroll table
    if (typeof _vsState !== 'undefined') {
        for (var k in _vsState) {
            if (_vsState[k] && _vsState[k].checkStates) {
                _vsState[k].checkStates = {};
            }
        }
    }
}

window.showConfirmDialog = showConfirmDialog;
window.closeCustomConfirm = closeCustomConfirm;
window.showAlertDialog = showAlertDialog;
window.closeCustomAlert = closeCustomAlert;
window.showPromptDialog = showPromptDialog;
window.closeCustomPrompt = closeCustomPrompt;
window.initModalA11y = initModalA11y;
window.retractSelectionDockOnReset = retractSelectionDockOnReset;

window.openPayrollSourceFile = function(filePath, context) {
    if (!filePath || filePath === 'N/A' || filePath === 'None' || filePath === '') {
        if (typeof showToast === 'function') {
            showToast('No raw paybill file associated with this record.', 'warning');
        }
        return;
    }
    if (window.pywebview && pywebview.api && pywebview.api.open_file) {
        pywebview.api.open_file(filePath, context || null).then(function(res) {
            if (res && res.error) {
                if (typeof showToast === 'function') showToast('Failed to open file: ' + res.error, 'error');
            } else {
                var dispName = (res && res.path) ? res.path.split('\\').pop().split('/').pop() : (filePath.split('\\').pop().split('/').pop());
                if (typeof showToast === 'function') showToast('Opening raw file: ' + dispName, 'success');
            }
        }).catch(function(err) {
            if (typeof showToast === 'function') showToast('Error opening file: ' + err, 'error');
        });
    } else {
        if (typeof showToast === 'function') showToast('File opening API not available.', 'error');
    }
};



// Responsive auto-refresh for virtual scroll tables when screen or DPI scaling changes
var _vsResizeDebounce = null;
window.addEventListener('resize', function() {
    if (_vsResizeDebounce) clearTimeout(_vsResizeDebounce);
    _vsResizeDebounce = setTimeout(function() {
        for (var cId in _vsState) {
            if (_vsState.hasOwnProperty(cId)) {
                var s = _vsState[cId];
                if (s && s.renderedStart !== undefined) {
                    s.renderedStart = -1;
                    s.renderedEnd = -1;
                    if (typeof _vsRenderWindow === 'function') {
                        _vsRenderWindow(cId);
                    }
                }
            }
        }
    }, 150);
});
