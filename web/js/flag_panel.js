/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Flag Results Panel
   Renders analysis results: KPI cards, toolbar, table, actions
   ═══════════════════════════════════════════════════════════════ */

var currentFlagView = 'summary';
var currentFlagData = null;
var currentEpayFlaggedRows = [];

var _isFlagLoadingMore = false;
var _flagServerPageIndex = 0;
var _flagServerPageSize = 500;

function _isCompoundFlag(fn) {
    var n = parseInt(fn, 10);
    return (n === 4 || n === 13 || n === 16 || n === 23);
}

function _updateFlagRecordBadge() {
    if (!currentFlagData) return;
    var badge = document.getElementById('flag-record-badge');
    var controls = document.getElementById('flag-load-controls');
    var isDetail = (currentFlagView === 'detail');
    var rows = isDetail ? (currentFlagData.detail || []) : (currentFlagData.flagged || []);
    var total = isDetail ? (currentFlagData.total_detail_rows || rows.length) : (currentFlagData.total_flagged_rows || rows.length);
    var totalCases = currentFlagData.total_flagged_rows || (currentFlagData.flagged ? currentFlagData.flagged.length : 0);

    var totAmt = currentFlagData.total_flagged_amount || (currentFlagData.stats && currentFlagData.stats.total_amount) || 0;
    var amtStr = (totAmt > 0 && typeof formatIndianCurrency === 'function') ? formatIndianCurrency(totAmt) : (totAmt > 0 ? ('₹' + Number(totAmt).toLocaleString('en-IN')) : '');

    if (badge) {
        if (isDetail) {
            if (total > rows.length) {
                badge.innerHTML = 'Showing:&nbsp;<b>' + rows.length.toLocaleString() + '</b>&nbsp;of&nbsp;<b>' + total.toLocaleString() + '</b>&nbsp;Detail (' + totalCases.toLocaleString() + ' Cases)' + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
            } else {
                badge.innerHTML = 'Total:&nbsp;<b>' + total.toLocaleString() + '</b>&nbsp;Detail (' + totalCases.toLocaleString() + ' Cases)' + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
            }
        } else {
            if (total > rows.length) {
                badge.innerHTML = 'Showing:&nbsp;<b>' + rows.length.toLocaleString() + '</b>&nbsp;of&nbsp;<b>' + total.toLocaleString() + '</b>&nbsp;Cases' + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
            } else {
                badge.innerHTML = 'Cases:&nbsp;<b>' + total.toLocaleString() + '</b>' + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
            }
        }
    }
    if (controls) {
        controls.style.display = (total > rows.length) ? 'inline-flex' : 'none';
    }
}

async function loadMoreFlagRows(chunkSize) {
    if (!currentFlagData || _isFlagLoadingMore) return;
    chunkSize = chunkSize || 5000;

    var view = currentFlagView;
    var currentRows = (view === 'detail') ? (currentFlagData.detail || []) : (currentFlagData.flagged || []);
    var total = (view === 'detail') ? (currentFlagData.total_detail_rows || 0) : (currentFlagData.total_flagged_rows || 0);
    var offset = currentRows.length;

    if (offset >= total) {
        _updateFlagRecordBadge();
        return;
    }

    _isFlagLoadingMore = true;
    if (typeof setDataTableLoadingMore === 'function') {
        setDataTableLoadingMore('flag-table-container', true);
    }

    var loadMoreBtn = document.getElementById('flag-load-more-btn');
    if (loadMoreBtn) {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = '⏳ Loading...';
    }

    try {
        var res;
        if (view === 'detail' && currentFlagData._wasFilteredFetch && currentFlagData._detailFilterAccs && currentFlagData._detailFilterAccs.length > 0 && window.pywebview && pywebview.api && pywebview.api.get_flag_detail_rows) {
            res = await pywebview.api.get_flag_detail_rows(currentFlagData.flag_num, offset, chunkSize, currentFlagData._detailFilterAccs, currentFlagData._detailFilterGroupCol || null);
        } else {
            res = await pywebview.api.get_flag_more_rows(currentFlagData.flag_num, view, offset, chunkSize);
        }
        if (res && res.rows && res.rows.length > 0) {
            if (view === 'detail') {
                currentFlagData.detail = (currentFlagData.detail || []).concat(res.rows);
                if (res.columns && (!currentFlagData.detail_columns || currentFlagData.detail_columns.length === 0)) {
                    currentFlagData.detail_columns = res.columns;
                }
                if (res.total_rows) currentFlagData.total_detail_rows = res.total_rows;
            } else {
                currentFlagData.flagged = (currentFlagData.flagged || []).concat(res.rows);
                if (res.columns && (!currentFlagData.flagged_columns || currentFlagData.flagged_columns.length === 0)) {
                    currentFlagData.flagged_columns = res.columns;
                }
                if (res.total_rows) currentFlagData.total_flagged_rows = res.total_rows;
            }
            if (typeof appendDataTableRows === 'function') {
                appendDataTableRows('flag-table-container', res.rows, res.total_rows || total);
            }
            _updateFlagRecordBadge();
        }
    } catch(err) {
        console.error("Error loading more flag rows:", err);
    } finally {
        _isFlagLoadingMore = false;
        if (typeof setDataTableLoadingMore === 'function') {
            setDataTableLoadingMore('flag-table-container', false);
        }
        if (loadMoreBtn) {
            loadMoreBtn.disabled = false;
            loadMoreBtn.textContent = '⏬ +5,000';
        }
    }
}

async function loadAllFlagRows() {
    if (!currentFlagData || _isFlagLoadingMore) return;
    var view = currentFlagView;
    var currentRows = (view === 'detail') ? (currentFlagData.detail || []) : (currentFlagData.flagged || []);
    var total = (view === 'detail') ? (currentFlagData.total_detail_rows || 0) : (currentFlagData.total_flagged_rows || 0);

    if (currentRows.length >= total) {
        showToast('All records are already loaded', 'info');
        return;
    }

    var MAX_BROWSER_LOAD = 50000;
    var targetLimit = total;
    if (total > MAX_BROWSER_LOAD) {
        if (!(await showConfirmDialog('Large Dataset Detected', 'This dataset contains ' + total.toLocaleString() + ' records. Loading all into browser view may consume large amounts of memory.\n\nClick Proceed to load the first ' + MAX_BROWSER_LOAD.toLocaleString() + ' records for instant interactive preview, or Cancel.\n\n(Tip: For full analysis, use Export to Excel or CSV).', 'Proceed', '#2563eb'))) {
            return;
        }
        targetLimit = MAX_BROWSER_LOAD;
    }

    _isFlagLoadingMore = true;
    if (typeof setDataTableLoadingMore === 'function') {
        setDataTableLoadingMore('flag-table-container', true);
    }

    var loadAllBtn = document.getElementById('flag-load-all-btn');
    if (loadAllBtn) {
        loadAllBtn.disabled = true;
        loadAllBtn.textContent = '⏳ Streaming...';
    }

    if (typeof showTaskDock === 'function') {
        showTaskDock('Streaming records: ' + currentRows.length.toLocaleString() + ' of ' + targetLimit.toLocaleString(), Math.round((currentRows.length / targetLimit) * 100));
    }

    try {
        while (true) {
            var rowsNow = (view === 'detail') ? (currentFlagData.detail || []) : (currentFlagData.flagged || []);
            var offset = rowsNow.length;
            if (offset >= targetLimit) break;

            var chunkSize = 10000;
            var res;
            if (view === 'detail' && currentFlagData._wasFilteredFetch && currentFlagData._detailFilterAccs && currentFlagData._detailFilterAccs.length > 0 && window.pywebview && pywebview.api && pywebview.api.get_flag_detail_rows) {
                res = await pywebview.api.get_flag_detail_rows(currentFlagData.flag_num, offset, chunkSize, currentFlagData._detailFilterAccs, currentFlagData._detailFilterGroupCol || null);
            } else {
                res = await pywebview.api.get_flag_more_rows(currentFlagData.flag_num, view, offset, chunkSize);
            }
            if (!res || !res.rows || res.rows.length === 0) break;

            if (view === 'detail') {
                currentFlagData.detail = (currentFlagData.detail || []).concat(res.rows);
                if (res.total_rows) currentFlagData.total_detail_rows = res.total_rows;
            } else {
                currentFlagData.flagged = (currentFlagData.flagged || []).concat(res.rows);
                if (res.total_rows) currentFlagData.total_flagged_rows = res.total_rows;
            }

            if (typeof appendDataTableRows === 'function') {
                appendDataTableRows('flag-table-container', res.rows, res.total_rows || total);
            }

            var pct = Math.min(99, Math.round(((offset + res.rows.length) / targetLimit) * 100));
            if (typeof updateTaskDock === 'function') {
                updateTaskDock(pct, 'Streaming records: ' + (offset + res.rows.length).toLocaleString() + ' of ' + targetLimit.toLocaleString());
            }
            _updateFlagRecordBadge();
        }
        if (typeof hideTaskDock === 'function') hideTaskDock();
        var finalLoadedRows = (view === 'detail') ? (currentFlagData.detail || []) : (currentFlagData.flagged || []);
        showToast('Successfully loaded ' + finalLoadedRows.length.toLocaleString() + ' records!', 'success');
    } catch(e) {
        if (typeof hideTaskDock === 'function') hideTaskDock();
        console.error("Error streaming all records:", e);
        showToast('Error streaming records: ' + e, 'error');
    } finally {
        _isFlagLoadingMore = false;
        if (typeof setDataTableLoadingMore === 'function') {
            setDataTableLoadingMore('flag-table-container', false);
        }
        if (loadAllBtn) {
            loadAllBtn.disabled = false;
            loadAllBtn.textContent = '⚡ Load All';
        }
        _updateFlagRecordBadge();
    }
}

async function changeFlagServerPage(delta) {
    if (!currentFlagData) return;
    var total = (currentFlagView === 'detail') ? (currentFlagData.total_detail_rows || (currentFlagData.detail ? currentFlagData.detail.length : 0)) : (currentFlagData.total_flagged_rows || (currentFlagData.flagged ? currentFlagData.flagged.length : 0));
    var maxPage = Math.max(1, Math.ceil(total / _flagServerPageSize));
    var targetPage = _flagServerPageIndex + delta;
    if (targetPage < 0 || targetPage >= maxPage) return;
    await loadFlagServerPage(targetPage);
}

async function loadFlagServerPage(pageIndex) {
    if (!currentFlagData || _isFlagLoadingMore) return;
    var view = currentFlagView;
    var offset = pageIndex * _flagServerPageSize;
    var limit = _flagServerPageSize;
    var search = (document.getElementById('flag-table-search') ? document.getElementById('flag-table-search').value : '');

    _isFlagLoadingMore = true;
    var container = document.getElementById('flag-table-container');
    if (typeof setDataTableLoadingMore === 'function') {
        setDataTableLoadingMore('flag-table-container', true);
    }

    try {
        if (window.pywebview && pywebview.api && pywebview.api.get_flag_page) {
            var res = await pywebview.api.get_flag_page(currentFlagData.flag_num, view, offset, limit, search);
            if (res && res.rows) {
                _flagServerPageIndex = pageIndex;
                var total = res.total !== undefined ? res.total : ((view === 'detail') ? currentFlagData.total_detail_rows : currentFlagData.total_flagged_rows);
                var maxPage = Math.max(1, Math.ceil(total / _flagServerPageSize));

                var pageCurrEl = document.getElementById('flag-page-curr');
                var pageTotEl = document.getElementById('flag-page-total');
                if (pageCurrEl) pageCurrEl.textContent = total > 0 ? (pageIndex + 1) : 0;
                if (pageTotEl) pageTotEl.textContent = total > 0 ? maxPage : 0;

                var cols = res.columns || (view === 'detail' ? currentFlagData.detail_columns : currentFlagData.flagged_columns);
                var groupCol = _findGroupCol(cols);
                var amtCol = cols.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;

                renderDataTable('flag-table-container', cols, res.rows, {
                    checkboxes: true,
                    groupByCol: groupCol,
                    groupUniqueCol: (_isCompoundFlag(currentFlagData.flag_num) ? amtCol : null),
                    showEpayIcon: true,
                    totalRows: total,
                    isSummary: (view === 'summary')
                });

                var badge = document.getElementById('flag-record-badge');
                if (badge) {
                    var startRec = total > 0 ? (offset + 1) : 0;
                    var endRec = Math.min(total, offset + res.rows.length);
                    var totAmt = currentFlagData.total_flagged_amount || (currentFlagData.stats && currentFlagData.stats.total_amount) || 0;
                    var amtStr = (totAmt > 0 && typeof formatIndianCurrency === 'function') ? formatIndianCurrency(totAmt) : (totAmt > 0 ? ('₹' + Number(totAmt).toLocaleString('en-IN')) : '');
                    var isFiltered = Boolean(search && String(search).trim());
                    var filterPill = isFiltered ? ' <span class="filter-active-pill" style="background:rgba(239,68,68,0.2);color:#f87171;border:1px solid rgba(239,68,68,0.3);padding:1px 6px;border-radius:4px;font-size:0.7rem;font-weight:700;">Filtered</span>' : '';

                    if (total === 0) {
                        badge.innerHTML = 'Showing:&nbsp;<b>0</b>&nbsp;records' + filterPill + '&nbsp;<span style="color:var(--text-muted);font-size:0.78rem;">(No matches found in database)</span>';
                    } else if (view === 'detail') {
                        badge.innerHTML = 'Showing:&nbsp;<b>' + startRec.toLocaleString() + '–' + endRec.toLocaleString() + '</b>&nbsp;of&nbsp;<b>' + total.toLocaleString() + '</b>&nbsp;Detail' + filterPill + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
                    } else {
                        badge.innerHTML = 'Showing:&nbsp;<b>' + startRec.toLocaleString() + '–' + endRec.toLocaleString() + '</b>&nbsp;of&nbsp;<b>' + total.toLocaleString() + '</b>&nbsp;Cases' + filterPill + (amtStr ? '&nbsp;|&nbsp;<b>' + amtStr + '</b>' : '');
                    }
                }
            }
        }
    } catch(e) {
        console.error("Error loading server page:", e);
    } finally {
        _isFlagLoadingMore = false;
        if (typeof setDataTableLoadingMore === 'function') {
            setDataTableLoadingMore('flag-table-container', false);
        }
    }
}

function renderFlagPanel(data, filterQuery) {
    currentFlagData = data;
    currentFlagView = 'summary';
    _flagServerPageIndex = 0;
    if (typeof hideSelectionDock === 'function') hideSelectionDock();
    var content = document.getElementById('flag-content');
    if (!content) return;

    if (data.error) {
        content.innerHTML = '<div class="status-bar text-danger">❌ ' + _escHtml(data.error) + '</div>';
        return;
    }

    var stats = data.stats || {};
    var flagged = data.flagged || [];
    var hasDetail = Boolean(data.has_detail || (data.detail && data.detail.length > 0));

    var namesCount = stats.unique_names || stats.unique_benef || stats.unique_codes || stats.n_party_names || 0;

    var totalRecords = data.total_flagged_rows !== undefined ? data.total_flagged_rows : (flagged ? flagged.length : 0);
    var totalGroups = 0;
    if (stats && stats.n_groups !== undefined && stats.n_groups !== null && !isNaN(stats.n_groups)) {
        totalGroups = Math.round(Number(stats.n_groups));
    } else {
        totalGroups = _calcGroupsCount(flagged, data.flag_num);
    }

    var showLoadControls = totalRecords > flagged.length || totalRecords > _flagServerPageSize;
    var maxPages = Math.max(1, Math.ceil(totalRecords / _flagServerPageSize));

    var totAmt = data.total_flagged_amount || (stats && stats.total_amount) || 0;
    var amtStr = (totAmt > 0 && typeof formatIndianCurrency === 'function') ? formatIndianCurrency(totAmt) : (totAmt > 0 ? ('₹' + Number(totAmt).toLocaleString('en-IN')) : '');
    var badgeHtml = (totalRecords > flagged.length ? ('Showing:&nbsp;<b>' + flagged.length.toLocaleString() + '</b>&nbsp;of&nbsp;<b>' + totalRecords.toLocaleString() + '</b>&nbsp;Cases') : ('Cases:&nbsp;<b>' + totalRecords.toLocaleString() + '</b>')) + (amtStr ? '&nbsp;|&nbsp;Total:&nbsp;<b>' + amtStr + '</b>' : '');

    content.innerHTML =
        '<div class="toolbar" style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; padding:6px 12px;">' +
            '<div class="toolbar-left-group" style="display:inline-flex; align-items:center; gap:8px; flex-shrink:0;">' +
                '<div class="toolbar-search-wrap">' +
                    '<span class="toolbar-search-icon"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg></span>' +
                    '<input type="text" id="flag-table-search" class="toolbar-search-input" placeholder="Search table..." value="' + (filterQuery ? _escHtml(filterQuery) : '') + '" oninput="filterFlagTable(this.value)" onkeydown="if(event.key===\'Enter\'){ filterFlagTable(this.value, true); }" />' +
                '</div>' +
                '<div id="flag-record-badge" class="record-count-badge" style="padding:4px 12px; margin-left:2px; flex-shrink:0;">' + badgeHtml + '</div>' +
                '<div id="flag-load-controls" style="display:' + (showLoadControls ? 'inline-flex' : 'none') + ';gap:4px;align-items:center; flex-shrink:0;">' +
                    '<button class="btn btn-secondary btn-sm" id="flag-load-more-btn" onclick="loadMoreFlagRows(5000)" title="Load next 5,000 records into virtual scroll" style="padding:2px 8px;font-size:0.78rem;">⏬ +5,000</button>' +
                    '<button class="btn btn-secondary btn-sm" id="flag-load-all-btn" onclick="loadAllFlagRows()" title="Stream all records into table" style="padding:2px 8px;font-size:0.78rem;">⚡ Load All</button>' +
                    '<div id="flag-page-nav" style="display:inline-flex;align-items:center;gap:4px;background:var(--bg-secondary, #0f172a);padding:1px 6px;border-radius:6px;border:1px solid var(--border-color, #334155);font-size:0.75rem;margin-left:4px;">' +
                        '<button class="btn-icon" onclick="changeFlagServerPage(-1)" title="Previous Page" style="font-size:0.72rem;padding:2px 4px;background:none;border:none;color:var(--text-secondary, #cbd5e1);cursor:pointer;">◀</button>' +
                        '<span>Page <b id="flag-page-curr">1</b>/<span id="flag-page-total">' + maxPages + '</span></span>' +
                        '<button class="btn-icon" onclick="changeFlagServerPage(1)" title="Next Page" style="font-size:0.72rem;padding:2px 4px;background:none;border:none;color:var(--text-secondary, #cbd5e1);cursor:pointer;">▶</button>' +
                    '</div>' +
                '</div>' +
            '</div>' +
            '<div class="toolbar-right-group" style="display:inline-flex; align-items:center; gap:6px; flex-shrink:0; margin-left:auto;">' +
                (hasDetail ? '<button class="btn btn-primary btn-sm" id="view-toggle-btn" onclick="toggleFlagView()">Detail View →</button>' : '') +
                '<div style="position:relative; display:inline-block;">' +
                    '<button class="btn btn-secondary btn-sm" onclick="toggleColumnVisibilityMenu(event, \'flag-table-container\')" title="Column Visibility & Presets">Columns ▾</button>' +
                '</div>' +
                '<button class="btn btn-secondary btn-sm export-btn" onclick="toggleExportMenu(event)">Export ▾</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="toggleInspector()" title="Open Voucher Inspector (Space)">🔍 Inspect</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="addSelectedToPartyExclusion()" title="Add selected party/beneficiary names to Global Party Exclusion List">🚫 Exclude Party</button>' +
                '<button class="btn btn-secondary btn-sm" onclick="rerunFlag()">⟳ Re-run</button>' +
                (String(data.flag_num).indexOf('custom_') === 0 ?
                    '<button class="btn btn-secondary btn-sm" onclick="openCustomRuleModal(\'' + data.flag_num + '\')">✏️ Edit Rule</button>' :
                    '<button class="btn btn-secondary btn-sm" onclick="openFlagSettings(\'' + data.flag_num + '\')">⚙ Settings</button>') +
            '</div>' +
        '</div>' +
        '<div id="flag-table-container" class="data-table-container" style="flex:1;margin-top:2px;display:flex;flex-direction:column;min-height:0;"></div>' +
        '<div class="bottom-bar" style="display:flex; justify-content:space-between; align-items:center; padding:8px 16px; background:var(--bg-secondary); border-top:1px solid var(--border-color); border-radius:0 0 8px 8px; flex-wrap:wrap; gap:10px;">' +
            '<div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">' +
                '<button class="btn btn-secondary btn-sm dev-only" onclick="startEpayDownload()">📋 E-Payment Status</button>' +
                ([4, 16].indexOf(data.flag_num) !== -1 ? '<button class="btn btn-primary btn-sm dev-only" style="background:linear-gradient(135deg, #ef4444, #dc2626);box-shadow:0 2px 10px rgba(239,68,68,0.3);" onclick="startEpayAnalysis()">🚨 E-Payment Analysis</button>' : '') +
                ([4, 16].indexOf(data.flag_num) !== -1 ? '<button class="btn btn-primary btn-sm" style="background:linear-gradient(135deg, #ab47bc, #8e24aa);box-shadow:0 2px 10px rgba(156,39,176,0.3);" onclick="startDuplicateDetection()">🔍 Duplicate Detection</button>' : '') +
                '<button class="btn btn-secondary btn-sm dev-only" onclick="startVoucherDownload()">📥 Download Voucher</button>' +
            '</div>' +
            '<div id="sys-resource-widget" style="display:flex; gap:10px; align-items:center; margin-left:auto; padding:5px 14px; background:rgba(0,0,0,0.25); border:1px solid var(--border-color); border-radius:20px; font-size:0.75rem; color:var(--text-secondary); font-family:var(--font-mono, monospace); user-select:none; cursor:pointer;" onclick="updateSystemResourceWidget(true)" title="System Resource Monitor (Click to refresh)">' +
                '<div id="res-cpu-pill" style="display:flex; align-items:center; gap:5px;" title="System CPU Utilization">' +
                    '<span style="color:#60a5fa;">⚡</span>' +
                    '<span style="font-weight:600; color:var(--text-muted);">CPU:</span>' +
                    '<span id="res-cpu-val" style="color:var(--text-primary); font-weight:700;">--%</span>' +
                '</div>' +
                '<span style="color:rgba(255,255,255,0.2);">|</span>' +
                '<div id="res-ram-pill" style="display:flex; align-items:center; gap:5px;" title="System Physical RAM Usage">' +
                    '<span style="color:#34d399;">🧠</span>' +
                    '<span style="font-weight:600; color:var(--text-muted);">RAM:</span>' +
                    '<span id="res-ram-val" style="color:var(--text-primary); font-weight:700;">--%</span>' +
                    '<span id="res-ram-detail" style="color:var(--text-muted); font-size:0.7rem;">(--/-- GB)</span>' +
                '</div>' +
                '<span style="color:rgba(255,255,255,0.2);">|</span>' +
                '<div id="res-disk-pill" style="display:flex; align-items:center; gap:5px;" title="Active Storage Drive">' +
                    '<span style="color:#fbbf24;">💾</span>' +
                    '<span style="font-weight:600; color:var(--text-muted);">DISK:</span>' +
                    '<span id="res-disk-val" style="color:var(--text-primary); font-weight:700;">-- GB</span>' +
                    '<span id="res-disk-label" style="color:var(--text-muted); font-size:0.7rem;">Free</span>' +
                '</div>' +
            '</div>' +
        '</div>';

    if (flagged.length > 0) {
        var columns = data.flagged_columns || Object.keys(flagged[0]).filter(function(c) { return c.charAt(0) !== '_'; });
        var groupCol = _findGroupCol(columns);
        var amtCol = columns.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;
        renderDataTable('flag-table-container', columns, flagged, {
            checkboxes: true,
            groupByCol: groupCol,
            groupUniqueCol: (_isCompoundFlag(data.flag_num) ? amtCol : null),
            showEpayIcon: true,
            totalRows: totalRecords,
            checkStates: (data && data._summaryCheckStates) ? data._summaryCheckStates : {},
            isSummary: true,
            onReachEnd: function() { loadMoreFlagRows(5000); }
        });
    } else {
        var emptyContainer = document.getElementById('flag-table-container');
        if (emptyContainer) {
            emptyContainer.innerHTML =
                '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;min-height:220px;color:var(--text-secondary);gap:10px;padding:32px;text-align:center;">' +
                    '<div style="font-size:2rem;opacity:0.65;">🔍</div>' +
                    '<div style="font-size:1rem;font-weight:600;color:var(--text-primary);">No Matching Flagged Records Found</div>' +
                    '<div style="font-size:0.85rem;max-width:440px;line-height:1.5;">No anomalies matched the current thresholds or Detailed Filter Options (Audit Scope). Adjust or clear filters in <strong>⚙ Settings</strong> and click <strong>Save &amp; Apply</strong>.</div>' +
                '</div>';
        }
    }

    if (filterQuery) {
        setTimeout(function() {
            var searchInput = document.getElementById('flag-table-search');
            if (searchInput) {
                searchInput.value = filterQuery;
                filterFlagTable(filterQuery, true);
            }
        }, 50);
    }

    if (typeof initSystemResourceMonitor === 'function') {
        initSystemResourceMonitor();
    }
}

function _findGroupCol(columns) {
    if (!columns || columns.length === 0) return null;
    var cols = columns.filter(function(c) { return c && c.charAt(0) !== '_'; });
    // Priority 0: Group_ID
    var grp = cols.find(function(c) {
        var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
        return cl === 'groupid' || cl === 'group';
    });
    if (grp) return grp;
    // Priority 1: Account
    var acc = cols.find(function(c) {
        var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
        return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc';
    });
    if (acc) return acc;
    // Priority 2: DDO
    var ddo = cols.find(function(c) {
        var cl = c.toLowerCase();
        return cl.indexOf('ddo') !== -1;
    });
    if (ddo) return ddo;
    // Priority 3: Party
    var party = cols.find(function(c) {
        var cl = c.toLowerCase();
        return cl.indexOf('party') !== -1;
    });
    if (party) return party;
    // Priority 4: Head
    var head = cols.find(function(c) {
        var cl = c.toLowerCase();
        return cl.indexOf('head') !== -1;
    });
    if (head) return head;
    return cols[0] || null;
}

function _calcGroupsCount(rows, flagNum, cols) {
    if (!rows || rows.length === 0) return 0;
    var columns = cols || (rows.length > 0 ? Object.keys(rows[0]).filter(function(c) { return c.charAt(0) !== '_'; }) : []);
    var gCol = columns.find(function(c) {
        var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
        return cl === 'groupid' || cl === 'group';
    }) || columns.find(function(c) {
        var cl = c.toLowerCase().replace(/[^a-z0-9]/g, '');
        return cl.indexOf('account') !== -1 || cl === 'accno' || cl === 'acc';
    }) || null;
    var amtCol = columns.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;
    var groupSet = {};
    rows.forEach(function(row) {
        var key;
        if (row._group_key) {
            key = row._group_key;
        } else if (_isCompoundFlag(flagNum) && amtCol && gCol) {
            key = (row[gCol] || '') + '_' + (row[amtCol] || '');
        } else if (gCol) {
            key = row[gCol];
        } else {
            key = '';
        }
        if (key !== undefined && key !== null && key !== '') {
            groupSet[key] = true;
        }
    });
    return Object.keys(groupSet).length;
}

var _flagTableSearchDebounceTimer = null;

function filterFlagTable(query, immediate) {
    if (!currentFlagData) return;
    query = (query !== undefined && query !== null) ? String(query).trim() : '';

    var totalRecords = (currentFlagView === 'detail') 
        ? (currentFlagData.total_detail_rows !== undefined ? currentFlagData.total_detail_rows : (currentFlagData.detail ? currentFlagData.detail.length : 0))
        : (currentFlagData.total_flagged_rows !== undefined ? currentFlagData.total_flagged_rows : (currentFlagData.flagged ? currentFlagData.flagged.length : 0));

    // Check if server-side cursor pagination should be used:
    // If total records exceed the in-memory page size (2,500), OR if a server search was already active
    var shouldUseServer = Boolean(window.pywebview && pywebview.api && pywebview.api.get_flag_page && (totalRecords > _flagServerPageSize || currentFlagData._isServerSearchActive));

    if (shouldUseServer) {
        clearTimeout(_flagTableSearchDebounceTimer);
        var delay = immediate ? 0 : 350;
        _flagTableSearchDebounceTimer = setTimeout(async function() {
            if (currentFlagData) {
                currentFlagData._isServerSearchActive = Boolean(query);
            }
            await loadFlagServerPage(0);
        }, delay);
        return;
    }

    if (_tableData && _tableData.containerId === 'flag-table-container' && typeof _applyTableFiltersAndSort === 'function') {
        _tableData.globalSearch = query;
        _applyTableFiltersAndSort('flag-table-container');
        return;
    }

    var rows = currentFlagView === 'summary' ? (currentFlagData.flagged || []) : (currentFlagData.detail || []);
    if (!rows || rows.length === 0) return;

    var cols = currentFlagView === 'summary' ? 
        (currentFlagData.flagged_columns || Object.keys(rows[0]).filter(function(c) { return c.charAt(0) !== '_'; })) :
        (currentFlagData.detail_columns || Object.keys(rows[0]).filter(function(c) { return c.charAt(0) !== '_'; }));

    query = query.toLowerCase();
    var filteredRows = rows;
    if (query) {
        filteredRows = rows.filter(function(row) {
            return cols.some(function(col) {
                var val = row[col];
                return val !== null && val !== undefined && String(val).toLowerCase().includes(query);
            });
        });
    }

    var badge = document.getElementById('flag-record-badge');
    if (badge) {
        var filteredGroups = _calcGroupsCount(filteredRows, currentFlagData.flag_num, cols);
        if (query) {
            badge.innerHTML = 'Showing: <b>' + filteredRows.length.toLocaleString() + '</b> / ' + rows.length.toLocaleString() + ' records (<b>' + filteredGroups.toLocaleString() + '</b> Groups)';
        } else {
            var origGroups = (currentFlagData.stats && currentFlagData.stats.n_groups !== undefined && currentFlagData.stats.n_groups !== null && !isNaN(currentFlagData.stats.n_groups)) ?
                Math.round(Number(currentFlagData.stats.n_groups)) : _calcGroupsCount(rows, currentFlagData.flag_num, cols);
            badge.innerHTML = 'Total Records: <b>' + rows.length.toLocaleString() + '</b> | Total Groups: <b>' + origGroups.toLocaleString() + '</b>';
        }
    }

    var groupCol = cols.find(function(c) { return c.toLowerCase().indexOf('account') !== -1; }) || null;
    var amtCol = cols.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;
    renderDataTable('flag-table-container', cols, filteredRows, {
        checkboxes: true, groupByCol: groupCol, groupUniqueCol: (_isCompoundFlag(currentFlagData.flag_num) ? amtCol : null), showEpayIcon: true
    });
}

async function toggleFlagView() {
    if (!currentFlagData) return;
    var btn = document.getElementById('view-toggle-btn');
    var scrollEl = document.getElementById('flag-table-container-scroll');

    if (currentFlagView === 'summary') {
        // Save summary scroll position
        if (scrollEl) {
            currentFlagData._summaryScrollTop = scrollEl.scrollTop;
        }

        // Save summary checkStates
        if (_vsState['flag-table-container'] && _vsState['flag-table-container'].checkStates) {
            currentFlagData._summaryCheckStates = Object.assign({}, _vsState['flag-table-container'].checkStates);
        }

        // Get checked rows from summary view (genuine checked checkboxes or single selected row)
        var checked = getCheckedRows(false);
        if ((!checked || checked.length === 0) && _vsState['flag-table-container']) {
            var selIdx = _vsState['flag-table-container'].selectedRowIndex;
            if (selIdx !== undefined && selIdx !== null && selIdx >= 0 && _vsState['flag-table-container'].rows) {
                var selRow = _vsState['flag-table-container'].rows[selIdx];
                if (selRow) checked = [selRow];
            }
        }

        var checkedAccs = {};
        var checkedCompoundKeys = {};
        currentFlagData._summaryCheckedAccs = [];
        var isSubset = false;

        var summaryCols = currentFlagData.flagged_columns || (currentFlagData.flagged && currentFlagData.flagged.length > 0 ? Object.keys(currentFlagData.flagged[0]).filter(function(c) { return c.charAt(0) !== '_'; }) : []);
        var accColSummary = _findGroupCol(summaryCols);
        var amtColSummary = summaryCols.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;

        if (checked && checked.length > 0 && currentFlagData.flagged) {
            var totalSummaryCount = currentFlagData.total_flagged_rows || currentFlagData.flagged.length;
            isSubset = (checked.length < totalSummaryCount || totalSummaryCount === 1);
            if (accColSummary) {
                var fnNum = parseInt(currentFlagData.flag_num, 10);
                var isComp = _isCompoundFlag(fnNum);
                checked.forEach(function(row) {
                    var val = row[accColSummary];
                    if (val !== undefined && val !== null) {
                        var sVal = String(val).trim();
                        checkedAccs[sVal] = true;
                        var sValNoZero = sVal.replace(/^0+/, '');
                        if (sValNoZero) checkedAccs[sValNoZero] = true;
                        currentFlagData._summaryCheckedAccs.push(sVal);

                        if (isComp && amtColSummary && row[amtColSummary] !== undefined) {
                            var rawAmt = String(row[amtColSummary]).replace(/,/g, '').trim();
                            var numAmt = parseFloat(rawAmt);
                            var amtVal = !isNaN(numAmt) ? (numAmt % 1 === 0 ? String(Math.round(numAmt)) : numAmt.toFixed(2)) : rawAmt;
                            checkedCompoundKeys[sVal + "_" + amtVal] = true;
                            if (sValNoZero) checkedCompoundKeys[sValNoZero + "_" + amtVal] = true;
                        }
                    }
                });
            }
        }

        // On-demand fetch if detail rows are not loaded yet or filter changed
        var needFetch = (!currentFlagData.detail || currentFlagData.detail.length === 0 || isSubset || currentFlagData._wasFilteredFetch);

        if (needFetch) {
            var container = document.getElementById('flag-table-container');
            if (container) {
                container.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:200px;color:var(--text-secondary);gap:8px;"><div class="spinner" style="width:24px;height:24px;"></div> Loading Detail Rows...</div>';
            }
            if (window.pywebview && pywebview.api && pywebview.api.get_flag_detail_rows) {
                try {
                    var fn = parseInt(currentFlagData.flag_num, 10);
                    var useCompound = _isCompoundFlag(fn) && Object.keys(checkedCompoundKeys).length > 0;
                    var accList = isSubset ? (useCompound ? Object.keys(checkedCompoundKeys) : (Object.keys(checkedAccs).length > 0 ? Object.keys(checkedAccs) : null)) : null;
                    currentFlagData._detailFilterAccs = accList;
                    currentFlagData._detailFilterGroupCol = isSubset ? accColSummary : null;
                    var res = await pywebview.api.get_flag_detail_rows(currentFlagData.flag_num, 0, 5000, accList, accColSummary);
                    if (res && res.rows !== undefined) {
                        currentFlagData.detail = res.rows || [];
                        if (res.columns && res.columns.length > 0) {
                            currentFlagData.detail_columns = res.columns;
                        }
                        currentFlagData.total_detail_rows = res.total_rows !== undefined ? res.total_rows : (res.rows ? res.rows.length : 0);
                        currentFlagData._wasFilteredFetch = Boolean(isSubset);
                    }
                } catch(e) {
                    console.error("Failed to fetch detail rows:", e);
                }
            }
        }

        currentFlagView = 'detail';
        if (btn) btn.textContent = '← Summary View';
        var cols = currentFlagData.detail_columns || (currentFlagData.detail && currentFlagData.detail.length > 0 ? Object.keys(currentFlagData.detail[0]).filter(function(c) { return c.charAt(0) !== '_'; }) : []);
        var gCol = _findGroupCol(cols);
        var amtCol = cols.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;

        // Filter detail rows if summary rows were checked as a subset and not already filtered by backend
        var rowsToRender = (currentFlagData.detail || []).slice();
        if (isSubset && Object.keys(checkedAccs).length > 0 && gCol && !currentFlagData._wasFilteredFetch) {
            var fn = parseInt(currentFlagData.flag_num, 10);
            var useCompound = _isCompoundFlag(fn) && amtCol && Object.keys(checkedCompoundKeys).length > 0;
            rowsToRender = currentFlagData.detail.filter(function(row) {
                var val = row[gCol];
                if (val === undefined || val === null) return false;
                var sVal = String(val).trim();
                var sValNoZero = sVal.replace(/^0+/, '');
                if (useCompound) {
                    if (row[amtCol] !== undefined && row[amtCol] !== null) {
                        var rawDetAmt = String(row[amtCol]).replace(/,/g, '').trim();
                        var numDetAmt = parseFloat(rawDetAmt);
                        var detAmtNorm = !isNaN(numDetAmt) ? (numDetAmt % 1 === 0 ? String(Math.round(numDetAmt)) : numDetAmt.toFixed(2)) : rawDetAmt;
                        var cKey = sVal + "_" + detAmtNorm;
                        var cKeyNoZero = sValNoZero + "_" + detAmtNorm;
                        return !!(checkedCompoundKeys[cKey] || checkedCompoundKeys[cKeyNoZero]);
                    }
                    return false;
                }
                return !!(checkedAccs[sVal] || (sValNoZero && checkedAccs[sValNoZero]));
            });
        }

        // Align Detail View group order with Summary View group order
        if (currentFlagData.flagged && currentFlagData.flagged.length > 0 && rowsToRender.length > 0 && gCol) {
            var fn = parseInt(currentFlagData.flag_num, 10);
            var isCompound = _isCompoundFlag(fn) && amtCol;

            if (rowsToRender[0]._sum_rank !== undefined) {
                rowsToRender.sort(function(a, b) {
                    var rA = a._sum_rank !== undefined ? Number(a._sum_rank) : 999999999;
                    var rB = b._sum_rank !== undefined ? Number(b._sum_rank) : 999999999;
                    return rA - rB;
                });
            } else {
                var summaryAccCol = _findGroupCol(currentFlagData.flagged_columns || Object.keys(currentFlagData.flagged[0]));
                var summaryAmtCol = isCompound ? (currentFlagData.flagged_columns || Object.keys(currentFlagData.flagged[0])).find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) : null;
                if (summaryAccCol) {
                    var orderIndexMap = {};
                    currentFlagData.flagged.forEach(function(sRow, idx) {
                        var sAcc = sRow[summaryAccCol] !== undefined && sRow[summaryAccCol] !== null ? String(sRow[summaryAccCol]).trim() : '';
                        if (sAcc) {
                            if (isCompound && summaryAmtCol && sRow[summaryAmtCol] !== undefined) {
                                var sAmt = parseFloat(String(sRow[summaryAmtCol]).replace(/,/g, ''));
                                var sAmtNorm = !isNaN(sAmt) ? (sAmt % 1 === 0 ? String(Math.round(sAmt)) : sAmt.toFixed(2)) : String(sRow[summaryAmtCol]).trim();
                                var cKey = sAcc + '_' + sAmtNorm;
                                if (orderIndexMap[cKey] === undefined) orderIndexMap[cKey] = idx;
                                var sAccNoZero = sAcc.replace(/^0+/, '');
                                if (sAccNoZero && orderIndexMap[sAccNoZero + '_' + sAmtNorm] === undefined) {
                                    orderIndexMap[sAccNoZero + '_' + sAmtNorm] = idx;
                                }
                            } else {
                                if (orderIndexMap[sAcc] === undefined) orderIndexMap[sAcc] = idx;
                                var sAccNoZero = sAcc.replace(/^0+/, '');
                                if (sAccNoZero && orderIndexMap[sAccNoZero] === undefined) {
                                    orderIndexMap[sAccNoZero] = idx;
                                }
                            }
                        }
                    });

                    rowsToRender.sort(function(a, b) {
                        var aAcc = a[gCol] !== undefined && a[gCol] !== null ? String(a[gCol]).trim() : '';
                        var bAcc = b[gCol] !== undefined && b[gCol] !== null ? String(b[gCol]).trim() : '';
                        var aKey, bKey;
                        if (isCompound && a[amtCol] !== undefined && b[amtCol] !== undefined) {
                            var aAmt = parseFloat(String(a[amtCol]).replace(/,/g, ''));
                            var bAmt = parseFloat(String(b[amtCol]).replace(/,/g, ''));
                            var aAmtNorm = !isNaN(aAmt) ? (aAmt % 1 === 0 ? String(Math.round(aAmt)) : aAmt.toFixed(2)) : String(a[amtCol]).trim();
                            var bAmtNorm = !isNaN(bAmt) ? (bAmt % 1 === 0 ? String(Math.round(bAmt)) : bAmt.toFixed(2)) : String(b[amtCol]).trim();
                            aKey = aAcc + '_' + aAmtNorm;
                            bKey = bAcc + '_' + bAmtNorm;
                        } else {
                            aKey = aAcc;
                            bKey = bAcc;
                        }
                        var aIdx = orderIndexMap[aKey] !== undefined ? orderIndexMap[aKey] : 999999;
                        var bIdx = orderIndexMap[bKey] !== undefined ? orderIndexMap[bKey] : 999999;
                        return aIdx - bIdx;
                    });
                }
            }
        }

        var initialDetailCheckStates = {};
        if (isSubset && rowsToRender && rowsToRender.length > 0) {
            rowsToRender.forEach(function(r, rIdx) {
                r._row_id = 'det_rid_' + rIdx;
                initialDetailCheckStates[r._row_id] = true;
            });
        } else if (currentFlagData._detailCheckStates) {
            initialDetailCheckStates = currentFlagData._detailCheckStates;
        }

        renderDataTable('flag-table-container', cols, rowsToRender, {
            checkboxes: true,
            groupByCol: gCol,
            groupUniqueCol: (_isCompoundFlag(currentFlagData.flag_num) ? amtCol : null),
            showEpayIcon: true,
            totalRows: currentFlagData.total_detail_rows || rowsToRender.length,
            checkStates: initialDetailCheckStates,
            isSummary: false,
            onReachEnd: function() { loadMoreFlagRows(5000); }
        });

        _updateFlagRecordBadge();
        _flagServerPageIndex = 0;
        var maxDetailPages = Math.max(1, Math.ceil((currentFlagData.total_detail_rows || rowsToRender.length) / _flagServerPageSize));
        var pCurr = document.getElementById('flag-page-curr');
        var pTot = document.getElementById('flag-page-total');
        if (pCurr) pCurr.textContent = '1';
        if (pTot) pTot.textContent = maxDetailPages;

        // Restore detail scroll position if it exists (only if not a filtered subset)
        if (!isSubset && currentFlagData._detailScrollTop !== undefined) {
            var newScrollEl = document.getElementById('flag-table-container-scroll');
            if (newScrollEl) {
                newScrollEl.scrollTop = currentFlagData._detailScrollTop;
                _vsRender('flag-table-container');
            }
        }
    } else {
        // Save detail scroll position
        if (scrollEl) {
            currentFlagData._detailScrollTop = scrollEl.scrollTop;
        }
        // Save detail checkStates
        if (_vsState['flag-table-container'] && _vsState['flag-table-container'].checkStates) {
            currentFlagData._detailCheckStates = Object.assign({}, _vsState['flag-table-container'].checkStates);
        }

        currentFlagView = 'summary';
        if (btn) btn.textContent = 'Detail View →';
        _flagServerPageIndex = 0;
        var totSum = currentFlagData.total_flagged_rows || (currentFlagData.flagged ? currentFlagData.flagged.length : 0);
        var maxSummaryPages = Math.max(1, Math.ceil(totSum / _flagServerPageSize));
        var pCurr2 = document.getElementById('flag-page-curr');
        var pTot2 = document.getElementById('flag-page-total');
        if (pCurr2) pCurr2.textContent = '1';
        if (pTot2) pTot2.textContent = maxSummaryPages;

        var cols2 = currentFlagData.flagged_columns || Object.keys(currentFlagData.flagged[0]).filter(function(c) { return c.charAt(0) !== '_'; });
        var gCol2 = _findGroupCol(cols2);
        var amtCol2 = cols2.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;
        renderDataTable('flag-table-container', cols2, currentFlagData.flagged, {
            checkboxes: true,
            groupByCol: gCol2,
            groupUniqueCol: (_isCompoundFlag(currentFlagData.flag_num) ? amtCol2 : null),
            showEpayIcon: true,
            totalRows: currentFlagData.total_flagged_rows || currentFlagData.flagged.length,
            checkStates: currentFlagData._summaryCheckStates || {},
            isSummary: true,
            onReachEnd: function() { loadMoreFlagRows(5000); }
        });

        _updateFlagRecordBadge();

        // Restore summary scroll position if it exists
        if (currentFlagData._summaryScrollTop !== undefined) {
            var newScrollEl = document.getElementById('flag-table-container-scroll');
            if (newScrollEl) {
                newScrollEl.scrollTop = currentFlagData._summaryScrollTop;
                _vsRender('flag-table-container');
            }
        }
    }
    if (!isSubset) {
        var searchEl = document.getElementById('flag-table-search');
        if (searchEl && searchEl.value && searchEl.value.trim()) {
            filterFlagTable(searchEl.value, true);
        }
    }
}

function rerunFlag() {
    if (!currentFlag || currentFlag === 0) return;
    delete analysisResults[currentFlag];
    loadFlag(currentFlag);
}

async function exportData(format) {
    document.getElementById('export-menu').style.display = 'none';

    // Check if we are on the Step 2 preview panel
    var previewPanel = document.getElementById('panel-analyser-preview');
    var isPreview = previewPanel && previewPanel.classList.contains('active');

    var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
    if (isPreview) {
        showExportSpinner(format === 'csv' ? 'Exporting merged database to CSV…' : 'Exporting merged database to Excel…');
        try {
            var result = format === 'csv'
                ? await pywebview.api.export_to_csv(0, 'flagged', null, maskFlag)
                : await pywebview.api.export_to_excel(0, 'flagged', null, null, maskFlag);
            if (result && result.error) {
                hideExportSpinner();
                showToast('Export error: ' + result.error, 'error');
            } else if (!result) {
                // User cancelled file dialog
                hideExportSpinner();
            }
            // success handled by onExportComplete callback from Python
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
        return;
    }

    if (!currentFlag || !currentFlagData) return;
    var dataKey = currentFlagView === 'detail' ? 'detail' : 'flagged';
    
    // Find checked or filter-active accounts
    var checkedAccounts = [];
    var checked = getCheckedRows();
    if (checked && checked.length > 0) {
        var cols = currentFlagView === 'detail' ? currentFlagData.detail_columns : currentFlagData.flagged_columns;
        if (!cols && currentFlagData.flagged.length > 0) {
            cols = Object.keys(currentFlagData.flagged[0]);
        }
        var accCol = cols ? cols.find(function(c) { 
            var cl = String(c).toLowerCase().replace(/[^a-z]/g, '');
            return cl.indexOf('account') !== -1 || cl.indexOf('acc') !== -1; 
        }) : null;
        if (accCol) {
            checked.forEach(function(row) {
                var val = row[accCol];
                if (val !== undefined && val !== null) {
                    checkedAccounts.push(String(val).trim());
                }
            });
        }
    } else if (currentFlagView === 'detail' && currentFlagData._summaryCheckedAccs && currentFlagData._summaryCheckedAccs.length > 0) {
        checkedAccounts = currentFlagData._summaryCheckedAccs;
    }

    var spinnerText = 'Exporting to Excel…';
    if (format === 'csv') spinnerText = 'Exporting Summary & Detail to CSV (Zip)…';
    else if (format === 'parquet') spinnerText = 'Exporting to Apache Parquet (ZSTD)…';
    showExportSpinner(spinnerText);
    try {
        var result2 = format === 'csv'
            ? await pywebview.api.export_to_csv(currentFlag, dataKey, checkedAccounts, maskFlag)
            : (format === 'parquet'
                ? await pywebview.api.export_to_parquet(currentFlag, dataKey, checkedAccounts, maskFlag)
                : await pywebview.api.export_to_excel(currentFlag, dataKey, checkedAccounts, null, maskFlag));
        
        if (result2 && result2.prompt_large_dataset) {
            hideExportSpinner();
            showLargeExportPromptDialog(result2, checkedAccounts);
            return;
        }

        if (result2 && result2.error) {
            hideExportSpinner();
            showToast('Export error: ' + result2.error, 'error');
        } else if (!result2 || result2.cancelled) {
            hideExportSpinner();
        }
        // success handled by onExportComplete callback from Python
    } catch(e) {
        hideExportSpinner();
        showToast('Export failed: ' + e, 'error');
    }
}

// Dialog for choosing format when check detail exceeds Excel's 1M row limit
function showLargeExportPromptDialog(info, checkedAccounts) {
    var existing = document.getElementById('large-export-modal');
    if (existing) existing.remove();

    var formattedCount = Number(info.total_rows).toLocaleString('en-IN');
    var flagTitle = info.flag_title || ('Check ' + info.flag_num);
    var cleanTitle = String(flagTitle).replace(/</g, '&lt;').replace(/>/g, '&gt;');

    var modal = document.createElement('div');
    modal.id = 'large-export-modal';
    modal.className = 'custom-modal-overlay';
    modal.innerHTML = `
        <div class="custom-modal large-export-modal-box">
            <div class="large-export-header">
                <div class="large-export-icon-badge">⚡</div>
                <div>
                    <h3 class="large-export-title">Large Dataset Detected</h3>
                    <div class="large-export-subtitle">${cleanTitle} &bull; <strong>${formattedCount}</strong> Records</div>
                </div>
            </div>

            <div class="large-export-body">
                <p class="large-export-desc">
                    This check contains <strong>${formattedCount}</strong> detail records, which exceeds Microsoft Excel's single-sheet limit of <strong>1,048,576 rows</strong>.
                    Please select your preferred export format:
                </p>

                <div class="large-export-options">
                    <div class="large-export-card" id="large-opt-parquet">
                        <div class="large-export-card-icon">⚡</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Apache Parquet (.parquet)
                                <span class="large-export-badge-db" style="background:#10b981;color:#fff;">88% Storage Saved &bull; Instant</span>
                            </div>
                            <div class="large-export-card-desc">
                                Modern columnar format with Zstandard compression. Exports in seconds, uses minimal disk space, and imports natively into Excel (via Power Query), Power BI, or Python.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="large-opt-csv">
                        <div class="large-export-card-icon">📦</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Fast CSV Archive (.zip)
                                <span class="large-export-badge-db">Universal Format</span>
                            </div>
                            <div class="large-export-card-desc">
                                Exports both <strong>Summary</strong> and <strong>Detail</strong> CSV files into a compressed ZIP archive. Ideal for Excel (via Power Query/Get Data), Power BI, or legacy tools.
                            </div>
                        </div>
                    </div>

                    <div class="large-export-card" id="large-opt-excel">
                        <div class="large-export-card-icon">📑</div>
                        <div class="large-export-card-content">
                            <div class="large-export-card-title">
                                Split Excel Workbook (.xlsx)
                                <span class="large-export-badge-rec">Excel Native</span>
                            </div>
                            <div class="large-export-card-desc">
                                Creates Summary + Detail partitioned across sequential tabs (<code>Part 1</code>, <code>Part 2</code>, etc.) in a single file. Includes full styling and formatting.
                            </div>
                        </div>
                    </div>
                </div>
                ${typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('modal') : ''}
            </div>

            <div class="large-export-footer">
                <button class="btn btn-secondary" id="large-export-cancel">Cancel</button>
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    document.getElementById('large-opt-parquet').onclick = async function() {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        modal.remove();
        showExportSpinner('Exporting to Apache Parquet…');
        try {
            var res = await pywebview.api.export_to_parquet(info.flag_num, info.data_key, checkedAccounts, maskFlag);
            if (res && res.error) {
                hideExportSpinner();
                showToast('Export error: ' + res.error, 'error');
            } else if (!res) {
                hideExportSpinner();
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
    };

    document.getElementById('large-opt-excel').onclick = async function() {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        modal.remove();
        showExportSpinner('Exporting Multi-Part Excel…');
        try {
            var res = await pywebview.api.export_to_excel(info.flag_num, info.data_key, checkedAccounts, 'split_excel', maskFlag);
            if (res && res.error) {
                hideExportSpinner();
                showToast('Export error: ' + res.error, 'error');
            } else if (!res) {
                hideExportSpinner();
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
    };

    document.getElementById('large-opt-csv').onclick = async function() {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        modal.remove();
        showExportSpinner('Exporting Summary & Detail CSV Archive (.zip)…');
        try {
            var res = await pywebview.api.export_to_csv(info.flag_num, info.data_key, checkedAccounts, maskFlag);
            if (res && res.error) {
                hideExportSpinner();
                showToast('Export error: ' + res.error, 'error');
            } else if (!res) {
                hideExportSpinner();
            }
        } catch(e) {
            hideExportSpinner();
            showToast('Export failed: ' + e, 'error');
        }
    };

    document.getElementById('large-export-cancel').onclick = function() {
        modal.remove();
    };
}

// Called by Python when export completes successfully
function onExportComplete(filepath, format) {
    hideExportSpinner();
    var label = format === 'csv' ? 'CSV' : (format === 'parquet' ? 'Parquet Columnar Data' : 'Excel');
    var filename = filepath.split('\\').pop().split('/').pop();
    showExportDoneDialog(filename, filepath, label);
}

// Called by Python when export throws an error
function onExportError(errMsg) {
    hideExportSpinner();
    showToast('Export error: ' + errMsg, 'error');
}


function getCheckedRows(allowFallback) {
    if (!currentFlagData) return [];
    var rowsSource = currentFlagView === 'detail' ? currentFlagData.detail : currentFlagData.flagged;
    if (!rowsSource) return [];
    // Query checked rows from virtual scroll state store
    return getVsCheckedRows('flag-table-container', rowsSource, allowFallback);
}

async function startEpayDownload() {
    if (!window.isDevMode) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }
    if (!currentFlag || !currentFlagData) return;
    var checked = getCheckedRows();

    if (checked && checked.length > 0) {
        // User specifically selected records -> download ONLY selected records
        loadEpayVouchersForDownload({
            all_flagged: false,
            checkedRows: checked
        });
        return;
    }

    // No individual records selected -> confirm before downloading full flag
    var totalAccounts = currentFlagData.total_flagged_rows || (currentFlagData.flagged ? currentFlagData.flagged.length : 0);
    var totalVouchers = currentFlagData.total_detail_rows || 0;
    if (totalAccounts === 0) {
        showToast('No flagged records available for E-Payment download.', 'warning');
        return;
    }
    var flagLabel = (currentFlagData && currentFlagData.rule_name) ? currentFlagData.rule_name : ('Flag ' + currentFlag);
    var msg = "No individual records are selected.\n\n" +
              "Do you want to download E-Payment Status for ALL " + totalAccounts.toLocaleString() + " flagged accounts" +
              (totalVouchers > 0 ? (" (" + totalVouchers.toLocaleString() + " detail vouchers)") : "") + 
              " in " + flagLabel + "?\n\n" +
              "Click OK to download all flagged records, or Cancel to go back and select specific records.";
    if (!(await showConfirmDialog('Download E-Payment Status', msg, 'Download All', '#2563eb'))) {
        return;
    }

    var sampleRows = (currentFlagData.detail && currentFlagData.detail.length > 0) ? currentFlagData.detail.slice(0, 100) : (currentFlagData.flagged || []).slice(0, 100);
    loadEpayVouchersForDownload({
        all_flagged: true,
        totalAccounts: totalAccounts,
        totalVouchers: totalVouchers,
        sampleRows: sampleRows
    });
}

// ── Headless E-Payment Downloader Handlers ────────────────────────────
function onEpayProgress(data) {
    if (data && data.message) {
        updateProgress(0, data.message);
    }
}

function onEpayFinished(data) {
    hideProgress();
    showAlertDialog("E-Payment Check Completed", data.message || "E-Payment Status reports download completed successfully!");
}

function onEpayError(data) {
    hideProgress();
    showAlertDialog("E-Payment Check Error", data.message || "An error occurred during E-Payment Status automation.");
}

// ── E-Payment Status Analysis Dashboard ───────────────────────────────
async function startEpayAnalysis() {
    if (!currentFlag && currentFlagData && currentFlagData.flag_num) {
        currentFlag = currentFlagData.flag_num;
    }
    if (!currentFlag && typeof appSettings !== 'undefined' && appSettings && appSettings.last_active_flag) {
        currentFlag = appSettings.last_active_flag;
    }
    if (!currentFlag && typeof analysisResults !== 'undefined' && analysisResults) {
        var flagKeys = Object.keys(analysisResults);
        if (flagKeys.length > 0) {
            currentFlag = parseInt(flagKeys[0]);
        }
    }
    if (!currentFlag) {
        currentFlag = 16;
    }
    if (!currentFlagData && typeof analysisResults !== 'undefined' && analysisResults && analysisResults[currentFlag]) {
        currentFlagData = analysisResults[currentFlag];
    }
    
    // Check if user specifically checked rows in current table view or downloader
    var checked = [];
    if (typeof activeTab !== 'undefined' && activeTab === 'epay_downloader' && typeof epayCheckedRows !== 'undefined' && Array.isArray(epayCheckedRows) && epayCheckedRows.length > 0 && (!epayDownloadConfig || !epayDownloadConfig.all_flagged)) {
        checked = epayCheckedRows;
    } else {
        if (typeof getCheckedRows === 'function') {
            checked = getCheckedRows();
        }
        if ((!checked || checked.length === 0) && typeof epayCheckedRows !== 'undefined' && Array.isArray(epayCheckedRows) && epayCheckedRows.length > 0 && (!epayDownloadConfig || !epayDownloadConfig.all_flagged)) {
            checked = epayCheckedRows;
        }
    }

    // Only pass checked if the user explicitly checked rows
    var payloadChecked = (checked && checked.length > 0) ? checked : null;
    
    // Switch to analyser view if currently on another panel (such as epay_downloader)
    if (typeof currentPanel !== 'undefined' && currentPanel !== 'analyser' && typeof navigate === 'function') {
        navigate('analyser');
    }
    
    // 1. Open/switch the tab first
    switchTab('epay_analyser');
    
    // Clear UI layout elements and show loading text
    var tableContainer = document.getElementById('epay-analyser-table-container');
    if (tableContainer) {
        tableContainer.innerHTML = '<div style="color:var(--text-secondary); padding:20px; text-align:center;">⌛ Preparing analysis data...</div>';
    }
    
    // Adjust title to loading
    var flagLabel = (currentFlagData && currentFlagData.rule_name) ? currentFlagData.rule_name : ('Flag ' + currentFlag);
    var title = document.getElementById('epay-analyser-title');
    if (title) {
        title.style.color = 'var(--text-secondary)';
        title.textContent = '🚨 E-Payment Verification Results (' + flagLabel + ') - Loading...';
    }
    
    // 2. Open progress bar
    showProgress('⏳ E-Payment Analysis: Initializing...');
    
    try {
        var res = await pywebview.api.start_epay_analysis_thread(currentFlag, payloadChecked);
        if (res && res.error) {
            hideProgress();
            showToast('Failed to start: ' + res.error, 'error');
            if (tableContainer) {
                tableContainer.innerHTML = '<div style="color:var(--danger, #ef4444); padding:30px; text-align:center; font-size:1rem;">⚠️ ' + res.error + '</div>';
            }
        }
    } catch(e) {
        hideProgress();
        showToast('Error starting E-Payment Analysis: ' + e, 'error');
        if (tableContainer) {
            tableContainer.innerHTML = '<div style="color:var(--danger, #ef4444); padding:30px; text-align:center; font-size:1rem;">⚠️ ' + e + '</div>';
        }
    }
}

function onEpayAnalysisProgress(data) {
    updateProgress(data.percent, data.message);
}

function onEpayAnalysisComplete(result) {
    hideProgress();
    if (result && result.error) {
        showToast('Analysis failed: ' + result.error, 'error');
        return;
    }
    
    var kpis = result.summary || {};
    
    // Adjust title color based on fraud groups found
    var flagLabel = (currentFlagData && currentFlagData.rule_name) ? currentFlagData.rule_name : ('Flag ' + (currentFlag || 4));
    var title = document.getElementById('epay-analyser-title');
    if (title) {
        if (kpis.verified_groups > 0) {
            title.style.color = '#ff5252';
            title.textContent = '🚨 E-Payment Verification Results (' + flagLabel + ') - Potential Irregularity Detected!';
        } else {
            title.style.color = '#4fc3f7';
            title.textContent = '🚨 E-Payment Verification Results (' + flagLabel + ') - All Groups Cleared';
        }
    }
    
    // Render Table
    var columns = result.flagged_columns || [];
    var flagged = result.flagged || [];
    var groupCol = columns.find(function(c) { return c.toLowerCase().indexOf('account') !== -1; }) || null;
    var amtCol = columns.find(function(c) { return c.toLowerCase().indexOf('amount') !== -1; }) || null;
    
    currentEpayFlaggedRows = flagged;
    renderDataTable('epay-analyser-table-container', columns, flagged, {
        checkboxes: true, groupByCol: groupCol, groupUniqueCol: amtCol, showEpayIcon: true
    });
}

function onEpayAnalysisError(data) {
    hideProgress();
    showToast('Analysis failed: ' + data.message, 'error');
}

function closeEpayAnalyser() {
    closeTab('epay_analyser');
}



async function startVoucherDownload() {
    if (!window.isDevMode) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }
    if (!currentFlag || !currentFlagData) return;
    var checked = getCheckedRows();
    if (checked.length === 0) {
        showToast('Please select at least one row by checking its checkbox.', 'error');
        return;
    }
    showToast('Opening Voucher Downloader...', 'info');
    if (typeof switchTab === 'function') switchTab('voucher_downloader');
    try {
        var res = await pywebview.api.launch_voud_downloader(checked);
        if (res && res.error) {
            showToast('Failed to launch: ' + res.error, 'error');
        }
    } catch (e) {
        showToast('Error launching: ' + e, 'error');
    }
}

async function startEpayVoucherDownload() {
    if (!window.isDevMode) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }
    if (!currentEpayFlaggedRows || currentEpayFlaggedRows.length === 0) {
        showToast('No rows available in E-Payment Analysis to download.', 'error');
        return;
    }
    var checked = getVsCheckedRows('epay-analyser-table-container', currentEpayFlaggedRows);
    if (checked.length === 0) {
        showToast('Please select at least one row by checking its checkbox.', 'error');
        return;
    }
    showToast('Opening Voucher Downloader...', 'info');
    if (typeof switchTab === 'function') switchTab('voucher_downloader');
    try {
        var res = await pywebview.api.launch_voud_downloader(checked);
        if (res && res.error) {
            showToast('Failed to launch: ' + res.error, 'error');
        }
    } catch (e) {
        showToast('Error launching: ' + e, 'error');
    }
}

function checkOnlyRedFlags() {
    var containerId = 'epay-analyser-table-container';
    var state = _vsState[containerId];
    if (!state || !state.rows) return;
    
    state.rows.forEach(function(row) {
        var colorTag = undefined;
        var epayStatus = undefined;
        
        Object.keys(row).forEach(function(k) {
            var kLow = k.toLowerCase().replace(/[^a-z0-9]/g, '');
            if (kLow === 'colortag') {
                colorTag = row[k];
            }
            if (kLow === 'epaystatus' || kLow === 'epay') {
                epayStatus = row[k];
            }
        });
        
        var isRed = false;
        if (colorTag) {
            var cTagLow = String(colorTag).toLowerCase();
            if (cTagLow === 'verified_red' || cTagLow === 'no_record' || cTagLow === 'pending' || cTagLow.includes('fraud')) {
                isRed = true;
            }
        }
        if (epayStatus) {
            var epayLow = String(epayStatus).toLowerCase();
            if (epayLow.includes('fraud') || epayLow.includes('no record') || epayLow.includes('pending')) {
                isRed = true;
            }
        }
        
        state.checkStates[row._row_id] = isRed;
    });
    
    // Force virtual scroll to immediately re-render visible checkboxes without requiring user scroll
    state.startIdx = -1;
    state.endIdx = -1;
    _vsRender(containerId);
    
    // Direct DOM sync for instant visual feedback
    var tableEl = document.getElementById(containerId + '-table');
    if (tableEl) {
        var cbs = tableEl.querySelectorAll('input[type="checkbox"][data-row-id]');
        for (var i = 0; i < cbs.length; i++) {
            var rid = cbs[i].getAttribute('data-row-id');
            if (rid && state.checkStates[rid] !== undefined) {
                cbs[i].checked = state.checkStates[rid];
            }
        }
    }
    
    if (typeof _updateSelectionDock === 'function') {
        _updateSelectionDock(containerId);
    }
    showToast('Selected high-risk red flag records; cleared rows unchecked.', 'info');
}

async function startDuplicateDetection() {
    showToast('Initializing Duplicate Voucher Detection...', 'info');
    if (typeof showProgress === 'function') showProgress('Running Duplicate Voucher Detection...');
    try {
        var flagNum = currentFlag || 4;
        var res = await pywebview.api.start_duplicate_detection(flagNum);
        if (res && res.error) {
            if (typeof hideProgress === 'function') hideProgress();
            showToast('Failed to start Duplicate Detection: ' + res.error, 'error');
        }
    } catch (e) {
        if (typeof hideProgress === 'function') hideProgress();
        showToast('Error initiating Duplicate Detection: ' + e, 'error');
    }
}

// ── E-Payment Analysis Export Handlers ─────────────────────────────────────
function toggleEpayExportMenu(event) {
    if (event) event.stopPropagation();
    var menu = document.getElementById('epay-export-menu');
    if (menu) {
        menu.style.display = (menu.style.display === 'none' || !menu.style.display) ? 'block' : 'none';
    }
}

document.addEventListener('click', function(e) {
    var menu = document.getElementById('epay-export-menu');
    if (menu && !e.target.closest('#epay-export-menu') && !e.target.closest('#epay-btn-export')) {
        menu.style.display = 'none';
    }
});

async function exportEpayAnalysisData(format) {
    var menu = document.getElementById('epay-export-menu');
    if (menu) menu.style.display = 'none';

    if (!currentEpayFlaggedRows || currentEpayFlaggedRows.length === 0) {
        showToast('No rows available in E-Payment Analysis to export.', 'error');
        return;
    }

    var checked = getVsCheckedRows('epay-analyser-table-container', currentEpayFlaggedRows);
    if (!checked || checked.length === 0) {
        showToast('Please select at least one row by checking its checkbox to export.', 'error');
        return;
    }

    var cleanCheckedRows = checked.map(function(row) {
        var cleanRow = {};
        Object.keys(row).forEach(function(k) {
            if (!k.startsWith || !k.startsWith('_')) {
                cleanRow[k] = row[k];
            }
        });
        return cleanRow;
    });

    showExportSpinner(format === 'csv' ? 'Exporting checked E-Payment data to CSV...' : 'Exporting checked E-Payment data to Excel...');
    try {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var result = await pywebview.api.export_epay_analysis_data(format, cleanCheckedRows, maskFlag);
        if (result && result.error) {
            hideExportSpinner();
            showToast('Export error: ' + result.error, 'error');
        } else if (!result) {
            hideExportSpinner();
        }
    } catch(e) {
        hideExportSpinner();
        showToast('Export failed: ' + e, 'error');
    }
}

// ═══════════════════════════════════════════════════════════════
// Pillar 2: Multi-Tab Document Interface (MDI) Manager
// ═══════════════════════════════════════════════════════════════
var MDIManager = {
    tabs: [],
    activeTabId: null,

    openTab: function(flagNum, title) {
        var id = 'tab_flag_' + flagNum;
        var existing = this.tabs.find(function(t) { return t.id === id; });
        if (!existing) {
            var tabTitle = title || (typeof FLAG_NAMES !== 'undefined' && FLAG_NAMES[flagNum] ? FLAG_NAMES[flagNum] : 'Flag ' + flagNum);
            var shortTitle = tabTitle.length > 22 ? tabTitle.substring(0, 20) + '…' : tabTitle;
            existing = {
                id: id,
                flagNum: flagNum,
                title: shortTitle,
                fullTitle: tabTitle,
                icon: '🚩'
            };
            this.tabs.push(existing);
        }
        this.activeTabId = id;
        this.render();
    },

    switchTab: function(tabId) {
        var tab = this.tabs.find(function(t) { return t.id === tabId; });
        if (!tab) return;
        this.activeTabId = tabId;
        this.render();
        if (tab.flagNum && typeof loadFlag === 'function') {
            loadFlag(tab.flagNum);
        }
    },

    closeTab: function(tabId, event) {
        if (event) event.stopPropagation();
        var idx = this.tabs.findIndex(function(t) { return t.id === tabId; });
        if (idx === -1) return;

        this.tabs.splice(idx, 1);
        if (this.tabs.length === 0) {
            var strip = document.getElementById('mdi-tabs-strip');
            if (strip) strip.style.display = 'none';
            this.activeTabId = null;
            return;
        }

        if (this.activeTabId === tabId) {
            var nextIdx = Math.max(0, idx - 1);
            var nextTab = this.tabs[nextIdx];
            this.switchTab(nextTab.id);
        } else {
            this.render();
        }
    },

    render: function() {
        var strip = document.getElementById('mdi-tabs-strip');
        if (!strip) return;
        if (this.tabs.length === 0) {
            strip.style.display = 'none';
            return;
        }
        strip.style.display = 'flex';

        var html = '';
        var self = this;
        this.tabs.forEach(function(t) {
            var isActive = (t.id === self.activeTabId);
            html += '<div class="mdi-tab' + (isActive ? ' active' : '') + '" onclick="MDIManager.switchTab(\'' + t.id + '\')" title="' + _escHtml(t.fullTitle || t.title) + '">' +
                    '<span class="mdi-tab-icon">' + t.icon + '</span>' +
                    '<span class="mdi-tab-label">' + _escHtml(t.title) + '</span>' +
                    '<span class="mdi-tab-close" onclick="MDIManager.closeTab(\'' + t.id + '\', event)" title="Close Tab">✕</span>' +
                    '</div>';
        });
        strip.innerHTML = html;
    }
};

// ═══════════════════════════════════════════════════════════════
// Pillar 2: Split-Pane Inspector Methods
// ═══════════════════════════════════════════════════════════════
// Pillar 2: Split-Pane Inspector & Human-Centric Audit Actions
// ═══════════════════════════════════════════════════════════════
var currentInspectedRow = null;

function _resolveAttr(row, keys, fallback) {
    if (!row) return fallback || '-';
    for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        if (row[k] !== undefined && row[k] !== null && String(row[k]).trim() !== '' && String(row[k]).trim() !== 'None' && String(row[k]).trim() !== 'nan') {
            return row[k];
        }
    }
    return fallback || '-';
}

function openInspector(row) {
    if (!row) row = window._lastSelectedRow;
    if (!row) return;
    currentInspectedRow = row;

    var drawer = document.getElementById('split-pane-inspector');
    if (!drawer) return;

    var vNo = _resolveAttr(row, ['Voucher_Number', 'Voucher_No', 'VoucherNumber', 'Vch_No', 'Voucher_Numbers', 'Distinct Vouchers', 'Bill No']);
    var vParts = String(vNo || '').split('/');
    var vTrCode = (vParts.length >= 2) ? vParts[0].trim() : '';

    var amtRaw = _resolveAttr(row, ['Amount_Paid', 'Total_Disbursed', 'Gross Amount', 'Amount', 'GROSS_AMT', 'amount'], 0);
    var benf = _resolveAttr(row, ['Party_Name', 'Beneficiary_Names', 'Beneficiary Name', 'Party Name', 'PARTY_NAME', 'Party Names', 'benf_name']);
    var acc = _resolveAttr(row, ['Account_Number', 'Account_No', 'account_no', 'Account Number', 'Bank Account No', 'Account No', 'ACCOUNT_NO', 'account', '_group_key']);
    if (acc === '-' && row._group_display) acc = row._group_display;

    var trVal = _resolveAttr(row, ['Treasury', 'Treasury_Code', 'TRY_CODE', 'try_code', 'TRY', 'Treasury_Name']);
    var ddo = _resolveAttr(row, ['VLC_DDO_CD', 'vlc_ddo_cd', 'DDO_Code', 'ddo_code', 'DDO_CD', 'ddo_cd', 'DDO', 'DDO Code']);
    if (ddo === trVal || (vTrCode && String(ddo).trim() === vTrCode)) {
        ddo = '-';
    }
    // Smart Fallback: If DDO is missing or matched treasury code, extract the 8-10 digit DDO code from Source_File (e.g. 1401902017_E.xlsx)
    if (ddo === '-' || !ddo) {
        var src = _resolveAttr(row, ['Source_File', 'source_file', 'Raw_File', 'raw_file', 'sourcefile']);
        if (src && src !== '-') {
            var mDdo = String(src).match(/(\d{8,10})/);
            if (mDdo) {
                ddo = mDdo[1];
            }
        }
    }
    var mh = _resolveAttr(row, ['Major_Head', 'major_head', 'MAJOR_HEAD', 'MH']);
    var bType = _resolveAttr(row, ['Bill_Type', 'bill_type', 'BILL_TYPE', 'Payment_Mode']);
    var vDate = _resolveAttr(row, ['Date_Of_Payment', 'Date_of_Payment', 'date_of_payment', 'Voucher Date', 'VOUCHER_DATE', 'Date Span', 'Earliest_Date']);

    // 2. Populate Quick Status & Metadata DOM elements
    var elVNo = document.getElementById('insp-voucherno'); if (elVNo) elVNo.textContent = vNo;

    var elAmt = document.getElementById('insp-amount'); 
    if (elAmt) {
        var numAmt = parseFloat(String(amtRaw).replace(/[^0-9.-]/g, ''));
        elAmt.textContent = !isNaN(numAmt) 
            ? (typeof formatIndianCurrency === 'function' ? formatIndianCurrency(numAmt) : ('₹' + numAmt.toLocaleString('en-IN'))) 
            : '₹0';
    }

    var elBenf = document.getElementById('insp-benf'); if (elBenf) elBenf.textContent = benf;
    var elAcc = document.getElementById('insp-acc'); if (elAcc) elAcc.textContent = acc;
    var elTr = document.getElementById('insp-treasury'); if (elTr) elTr.textContent = trVal;
    var elDdo = document.getElementById('insp-ddo'); if (elDdo) elDdo.textContent = ddo;
    var elMh = document.getElementById('insp-mh'); if (elMh) elMh.textContent = mh;
    var elBType = document.getElementById('insp-billtype'); if (elBType) elBType.textContent = bType;
    var elDate = document.getElementById('insp-date'); 
    if (elDate) {
        elDate.textContent = (typeof formatDateDisplay === 'function' ? formatDateDisplay(vDate) : vDate);
    }

    // 3. Render complete technical key-value pairs
    var container = document.getElementById('inspector-all-fields');
    if (container) {
        var html = '';
        var keys = Object.keys(row).filter(function(k) { return !k.startsWith('_'); });
        keys.forEach(function(k) {
            var kLow = k.toLowerCase();
            var isSource = (kLow === 'source_file' || kLow === 'raw_file' || kLow === 'sourcefile');
            var valStr = String(row[k] !== undefined && row[k] !== null ? row[k] : '-');
            if (isSource && valStr !== '-' && valStr !== 'N/A' && valStr !== 'None' && valStr !== '') {
                var escFp = valStr.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
                var mVal = row['Month'] || row['month'] || row['MONTH'] || row['VLC_MONTH'] || row['vlc_month'] || '';
                var yVal = row['Year'] || row['year'] || row['YEAR'] || row['VLC_YEAR'] || row['vlc_year'] || '';
                var dVal = row['Date_Of_Payment'] || row['Date'] || row['date'] || row['DATE_OF_PAYMENT'] || row['date_of_payment'] || '';
                var trVal = row['Treasury'] || row['treasury'] || row['TRY'] || row['TRY_CODE'] || (typeof currentTreasury !== 'undefined' ? currentTreasury : '') || '';
                var ddoVal = row['VLC_DDO_CD'] || row['vlc_ddo_cd'] || row['DDO_Code'] || row['ddo_code'] || row['DDO_CD'] || row['ddo_cd'] || row['DDO'] || '';
                var ctxStr = JSON.stringify({month: mVal, year: yVal, date: dVal, treasury: trVal, ddo: ddoVal}).replace(/"/g, '&quot;');
                html += '<div class="inspector-kv-row">' +
                        '<span class="inspector-kv-key">' + _escHtml(k) + '</span>' +
                        '<span class="inspector-kv-val"><button class="btn btn-secondary btn-sm" style="padding:1px 6px; font-size:0.75rem; border-color:rgba(59,130,246,0.35); color:#60a5fa; cursor:pointer;" onclick="window.openPayrollSourceFile(\'' + escFp + '\', ' + ctxStr + ')">📄 ' + _escHtml(valStr.split('\\').pop().split('/').pop()) + '</button></span>' +
                        '</div>';
            } else {
                var dispVal = valStr;
                if ((kLow.includes('date') || kLow.includes('dob') || kLow.includes('doj')) && typeof formatDateDisplay === 'function') {
                    dispVal = formatDateDisplay(valStr);
                }
                html += '<div class="inspector-kv-row">' +
                        '<span class="inspector-kv-key">' + _escHtml(k) + '</span>' +
                        '<span class="inspector-kv-val">' + _escHtml(dispVal) + '</span>' +
                        '</div>';
            }
        });
        container.innerHTML = html;
    }

    // 4. Adapt button labels based on Summary (Case level) vs Detail (Voucher level)
    var isSummaryView = (currentFlagView === 'summary');
    var btnPara = document.getElementById('btn-ai-para');
    var btnDismiss = document.getElementById('btn-ai-dismiss');
    if (btnPara) btnPara.innerHTML = isSummaryView ? "📌 Confirm Case" : "📌 Confirm Voucher";
    if (btnDismiss) btnDismiss.innerHTML = isSummaryView ? "✕ Dismiss Account" : "✕ Dismiss Voucher";

    // 5. Query Forensic Risk Clues
    var badge = document.getElementById('insp-ai-badge');
    var reason = document.getElementById('insp-ai-reason');

    if (badge && reason) {
        badge.textContent = "Evaluating...";
        badge.style.color = "#93c5fd";
        badge.style.background = "rgba(59,130,246,0.15)";
        reason.textContent = "Evaluating voucher parameters against treasury rules & baselines...";

        var queryPayload = Object.assign({}, row, { _is_summary: isSummaryView });

        if (window.pywebview && pywebview.api && typeof pywebview.api.get_record_ai_advisory === 'function') {
            pywebview.api.get_record_ai_advisory(queryPayload).then(function(res) {
                if (!res) return;
                badge.textContent = (res.risk_band || "Evaluated") + " (" + (res.confidence || 75) + "%)";
                reason.textContent = res.signals || "Standard expenditure pattern.";

                if (res.risk_band === "Elevated Risk") {
                    badge.style.color = "#fda4af";
                    badge.style.background = "rgba(244, 63, 94, 0.2)";
                } else if (res.risk_band === "Routine / Low Risk") {
                    badge.style.color = "#6ee7b7";
                    badge.style.background = "rgba(16, 185, 129, 0.2)";
                } else {
                    badge.style.color = "#93c5fd";
                    badge.style.background = "rgba(59, 130, 246, 0.15)";
                }
            }).catch(function(err) {
                badge.textContent = "Manual Review";
                reason.textContent = "Review voucher attributes and physical sanction orders.";
            });
        }
    }

    // 6. Slide in drawer
    drawer.classList.add('open');
}

function closeInspector() {
    var drawer = document.getElementById('split-pane-inspector');
    if (drawer) {
        drawer.classList.remove('open');
    }
}

function toggleInspector() {
    var drawer = document.getElementById('split-pane-inspector');
    if (drawer && drawer.classList.contains('open')) {
        closeInspector();
    } else if (window._lastSelectedRow) {
        openInspector(window._lastSelectedRow);
    } else if (currentFlagData && currentFlagData.flagged && currentFlagData.flagged.length > 0) {
        openInspector(currentFlagData.flagged[0]);
    } else {
        if (typeof showToast === 'function') showToast('Click on a row in the table first to inspect its details', 'info');
    }
}

async function markFeedbackAction(verdict) {
    if (!currentInspectedRow) {
        if (typeof showToast === 'function') showToast("No voucher selected in inspector", "warning");
        return;
    }

    var isPara = (verdict === 'CONFIRMED_PARA');
    var isSummaryView = (currentFlagView === 'summary');

    var promptMsg = isPara 
        ? "Enter Audit Observation Category (e.g. Split Invoicing, Fund Diversion, Temporary Advance):" 
        : "Enter Dismissal Justification (e.g. Verified Electricity Board, Statutory Body, BSNL):";
    
    var defaultTag = isPara ? "Split Invoicing" : "Legitimate Institutional Spend";
    var tag = await showPromptDialog(isPara ? 'Audit Observation' : 'Dismissal Justification', promptMsg, defaultTag);
    if (tag === null) return; // User cancelled

    if (window.pywebview && pywebview.api && typeof pywebview.api.record_auditor_feedback === 'function') {
        var payload = Object.assign({}, currentInspectedRow, { _is_summary: isSummaryView });
        pywebview.api.record_auditor_feedback(payload, verdict, tag, tag).then(function(res) {
            if (res && res.success) {
                var banner = isPara ? "📌 Added to Draft Para Annexure!" : "✕ Cleared as False Positive.";
                if (typeof showToast === 'function') showToast(banner, isPara ? "success" : "info");
                
                var statusBadge = document.getElementById('inspector-status-badge');
                if (statusBadge) {
                    statusBadge.innerHTML = isPara 
                        ? '<span style="background:rgba(34,197,94,0.15); color:#22c55e; border:1px solid rgba(34,197,94,0.3); padding:3px 8px; border-radius:4px; font-size:0.75rem; font-weight:700;">CONFIRMED PARA</span>'
                        : '<span style="background:rgba(148,163,184,0.15); color:#94a3b8; border:1px solid rgba(148,163,184,0.3); padding:3px 8px; border-radius:4px; font-size:0.75rem; font-weight:700;">FALSE POSITIVE</span>';
                }
            } else {
                if (typeof showToast === 'function') showToast("Feedback error: " + (res ? res.error : "Unknown error"), "error");
            }
        }).catch(function(err) {
            if (typeof showToast === 'function') showToast("Feedback communication error: " + err, "error");
        });
    }
}

function exportDraftParaAnnexure() {
    if (window.pywebview && pywebview.api && typeof pywebview.api.export_para_annexure_dossier === 'function') {
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        pywebview.api.export_para_annexure_dossier(maskFlag).then(function(res) {
            if (res && res.success) {
                if (typeof showToast === 'function') showToast("✅ Exported " + res.count + " irregular vouchers to Annexure!", "success");
                if (typeof showExportDoneDialog === 'function') showExportDoneDialog("Draft_Para_Annexure.xlsx", res.path, "Statement of Irregular Vouchers");
            } else if (res && !res.cancelled) {
                if (typeof showToast === 'function') showToast("Export notice: " + (res.error || "No confirmed records found"), "warning");
            }
        }).catch(function(err) {
            if (typeof showToast === 'function') showToast("Export error: " + err, "error");
        });
    }
}

function copyInspectorData() {
    if (!currentInspectedRow) return;
    var jsonStr = JSON.stringify(currentInspectedRow, null, 2);
    if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(jsonStr).then(function() {
            if (typeof showToast === 'function') showToast('Voucher details copied to clipboard!', 'success');
        }).catch(function() {
            if (typeof showToast === 'function') showToast('Clipboard write failed', 'error');
        });
    }
}

function filterBySelectedAccount() {
    var accEl = document.getElementById('insp-acc');
    var acc = (accEl && accEl.textContent && accEl.textContent.trim() !== '-' && accEl.textContent.trim() !== '') 
        ? accEl.textContent.trim() 
        : '';

    if (!acc && currentInspectedRow) {
        acc = _resolveAttr(currentInspectedRow, ['Account_Number', 'Account_No', 'account_no', 'Account Number', 'Bank Account No', 'Account No', 'ACCOUNT_NO', 'account', '_group_key'], '');
    }

    if (!acc || acc === '-') {
        if (typeof showToast === 'function') showToast('No account number on this record', 'warning');
        return;
    }

    var searchInput = document.getElementById('flag-table-search');
    if (searchInput) {
        searchInput.value = acc;
        if (typeof filterFlagTable === 'function') filterFlagTable(acc);
        if (typeof showToast === 'function') showToast('Filtered table by account: ' + acc, 'info');
        closeInspector();
    }
}

// ==========================================
// SYSTEM RESOURCE MONITOR WIDGET
// ==========================================
var _sysResourceMonitorTimer = null;

function initSystemResourceMonitor() {
    if (_sysResourceMonitorTimer) {
        clearInterval(_sysResourceMonitorTimer);
        _sysResourceMonitorTimer = null;
    }
    // Initial fetch immediately
    updateSystemResourceWidget();
    // Poll every 4 seconds while Flag Panel is active
    _sysResourceMonitorTimer = setInterval(function() {
        var widget = document.getElementById('sys-resource-widget');
        if (!widget) {
            // Widget not in DOM anymore, stop polling
            clearInterval(_sysResourceMonitorTimer);
            _sysResourceMonitorTimer = null;
            return;
        }
        updateSystemResourceWidget();
    }, 4000);
}

function updateSystemResourceWidget(isManualClick) {
    var widget = document.getElementById('sys-resource-widget');
    if (!widget) return;

    if (isManualClick) {
        widget.style.opacity = '0.6';
    }

    var fetchMetrics = null;
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_system_resource_metrics === 'function') {
        fetchMetrics = window.pywebview.api.get_system_resource_metrics();
    } else {
        // Fallback fetch if running in local web mode
        fetchMetrics = fetch('/api/system_resource_metrics').then(function(r) { return r.json(); });
    }

    Promise.resolve(fetchMetrics).then(function(res) {
        if (isManualClick) widget.style.opacity = '1';
        if (!res || (!res.success && res.status !== 'success')) return;

        var cpuVal = document.getElementById('res-cpu-val');
        var ramVal = document.getElementById('res-ram-val');
        var ramDetail = document.getElementById('res-ram-detail');
        var diskVal = document.getElementById('res-disk-val');
        var diskLabel = document.getElementById('res-disk-label');

        if (cpuVal) {
            var cpu = res.cpu_percent || 0;
            cpuVal.textContent = cpu + '%';
            cpuVal.style.color = cpu > 85 ? '#ef4444' : (cpu > 65 ? '#f59e0b' : 'var(--text-primary)');
        }

        if (ramVal) {
            var ram = res.ram_percent || 0;
            ramVal.textContent = ram + '%';
            ramVal.style.color = ram > 85 ? '#ef4444' : (ram > 70 ? '#38bdf8' : 'var(--text-primary)');
        }

        if (ramDetail) {
            ramDetail.textContent = '(' + (res.ram_used_gb || 0) + '/' + (res.ram_total_gb || 0) + ' GB)';
        }

        if (diskVal) {
            var diskFree = res.disk_free_gb || 0;
            diskVal.textContent = diskFree + ' GB';
            diskVal.style.color = diskFree < 5 ? '#ef4444' : (diskFree < 15 ? '#f59e0b' : 'var(--text-primary)');
        }

        if (diskLabel && res.disk_drive) {
            diskLabel.textContent = 'Free (' + res.disk_drive + ')';
        }
    }).catch(function(err) {
        if (isManualClick) widget.style.opacity = '1';
        console.warn('System resource metrics fetch error:', err);
    });
}

window.openInspector = openInspector;
window.closeInspector = closeInspector;
window.toggleInspector = toggleInspector;
window.filterBySelectedAccount = filterBySelectedAccount;
window.copyInspectorData = copyInspectorData;
window.markFeedbackAction = markFeedbackAction;
window.exportDraftParaAnnexure = exportDraftParaAnnexure;
window.initSystemResourceMonitor = initSystemResourceMonitor;
window.updateSystemResourceWidget = updateSystemResourceWidget;

