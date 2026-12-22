/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro v3.2 — Omni-Search Bar (Ctrl + K) & Global Entity Dossier
   Provides instant entity search across POL, VLC, and PayRoll datasets
   with 360-degree forensic Dossier inspection.
   ═══════════════════════════════════════════════════════════════ */

var _omniSearchDebounceTimer = null;
var _omniLastQuery = "";
var _omniActiveFilter = "all";
var _omniResults = null;
var _omniSelectedEntity = null;
var _omniSearchSeq = 0;

// Global Ctrl + K listener
document.addEventListener('keydown', function(e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        openOmniSearch();
    } else if (e.key === 'Escape') {
        var modal = document.getElementById('omni-search-modal');
        if (modal && modal.style.display !== 'none') {
            closeOmniSearch();
        }
    }
});

function openOmniSearch() {
    var modal = document.getElementById('omni-search-modal');
    if (!modal) {
        _createOmniSearchModal();
        modal = document.getElementById('omni-search-modal');
    }
    if (modal) {
        modal.style.display = 'flex';
        var input = document.getElementById('omni-search-input');
        if (input) {
            input.focus();
            input.select();
        }
    }
}

function closeOmniSearch() {
    var modal = document.getElementById('omni-search-modal');
    if (modal) {
        modal.style.display = 'none';
    }
}

function openOmniSearchWithQuery(query, filterType) {
    openOmniSearch();
    var input = document.getElementById('omni-search-input');
    if (input) {
        input.value = query || '';
        if (filterType) {
            var btn = document.querySelector('.omni-filter-pill[data-type="' + filterType + '"]');
            if (btn) setOmniFilter(filterType, btn);
        }
        handleOmniSearchInput(query || '');
    }
}
window.openOmniSearchWithQuery = openOmniSearchWithQuery;

function _createOmniSearchModal() {
    var modal = document.createElement('div');
    modal.id = 'omni-search-modal';
    modal.className = 'modal-overlay';
    modal.style.display = 'none';
    modal.style.zIndex = '999998';
    modal.innerHTML = `
        <div class="modal-content" style="width: 880px; max-width: 95vw; height: 600px; max-height: 90vh; display: flex; flex-direction: column; padding: 0; overflow: hidden; background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 12px; box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);">
            <!-- Header with Search Input -->
            <div style="padding: 16px 20px; border-bottom: 1px solid var(--border-color, #334155); display: flex; align-items: center; gap: 12px; background: var(--bg-secondary, #0f172a);">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--primary, #3b82f6)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                    <circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line>
                </svg>
                <input type="text" id="omni-search-input" placeholder="Search Account, Beneficiary, Voucher, DDO, or Major/Minor/Object Head..." 
                    style="flex: 1; background: transparent; border: none; outline: none; font-size: 1.05rem; color: var(--text-primary, #f8fafc); font-family: inherit;"
                    oninput="handleOmniSearchInput(this.value)" />
                <div style="display: flex; gap: 6px; align-items: center;">
                    <span id="omni-search-status" style="font-size: 0.8rem; color: var(--text-muted, #94a3b8); margin-right: 6px;"></span>
                    <kbd style="background: var(--bg-card, #1e293b); color: var(--text-muted, #94a3b8); border: 1px solid var(--border-color, #334155); padding: 2px 6px; border-radius: 4px; font-size: 0.75rem;">ESC</kbd>
                    <button class="btn-icon" onclick="closeOmniSearch()" style="background: none; border: none; color: var(--text-muted, #94a3b8); cursor: pointer; font-size: 1.1rem; padding: 4px;">✕</button>
                </div>
            </div>

            <!-- Filter Pills -->
            <div style="padding: 8px 20px; border-bottom: 1px solid var(--border-color, #334155); display: flex; gap: 8px; background: rgba(15, 23, 42, 0.5); overflow-x: auto;">
                <button class="omni-filter-pill active" data-type="all" onclick="setOmniFilter('all', this)">All Results</button>
                <button class="omni-filter-pill" data-type="heads" onclick="setOmniFilter('heads', this)">🏛️ Accounting Heads</button>
                <button class="omni-filter-pill" data-type="account" onclick="setOmniFilter('account', this)">Bank Accounts</button>
                <button class="omni-filter-pill" data-type="name" onclick="setOmniFilter('name', this)">Beneficiaries</button>
                <button class="omni-filter-pill" data-type="voucher" onclick="setOmniFilter('voucher', this)">Vouchers</button>
                <button class="omni-filter-pill" data-type="utr" onclick="setOmniFilter('utr', this)">UTRs</button>
                <button class="omni-filter-pill" data-type="ddo" onclick="setOmniFilter('ddo', this)">DDOs</button>
            </div>

            <!-- Body (Split: Results List & 360 Dossier) -->
            <div style="flex: 1; display: flex; min-height: 0; overflow: hidden;">
                <!-- Left: Results List -->
                <div id="omni-results-pane" style="flex: 1; border-right: 1px solid var(--border-color, #334155); overflow-y: auto; padding: 12px;">
                    <div id="omni-results-placeholder" style="text-align: center; padding: 60px 20px; color: var(--text-muted, #94a3b8);">
                        <div style="font-size: 2.5rem; margin-bottom: 12px; opacity: 0.6;">🔍</div>
                        <div style="font-size: 1rem; font-weight: 600; color: var(--text-primary, #f8fafc); margin-bottom: 4px;">Instant Global Dossier Search</div>
                        <div style="font-size: 0.85rem; max-width: 320px; margin: 0 auto;">Type an account number, beneficiary name, voucher number, UTR, or DDO to inspect.</div>
                    </div>
                    <div id="omni-results-list" style="display: none; display: flex; flex-direction: column; gap: 6px;"></div>
                </div>

                <!-- Right: 360 Dossier Pane -->
                <div id="omni-dossier-pane" style="flex: 1.2; overflow-y: auto; padding: 20px; background: rgba(15, 23, 42, 0.3);">
                    <div id="omni-dossier-placeholder" style="text-align: center; padding: 80px 20px; color: var(--text-muted, #94a3b8);">
                        <div style="font-size: 2.2rem; margin-bottom: 12px; opacity: 0.5;">📋</div>
                        <div style="font-weight: 600; color: var(--text-primary, #f8fafc); margin-bottom: 4px;">Entity Dossier</div>
                        <div style="font-size: 0.85rem;">Select an entity on the left to view cross-dataset transactions, DDO links, and audit history.</div>
                    </div>
                    <div id="omni-dossier-content" style="display: none;"></div>
                </div>
            </div>
        </div>
    `;
    document.body.appendChild(modal);

    // Add CSS styles for filter pills and result items if not present
    if (!document.getElementById('omni-search-custom-css')) {
        var style = document.createElement('style');
        style.id = 'omni-search-custom-css';
        style.textContent = `
            .omni-filter-pill {
                background: var(--bg-card, #1e293b);
                color: var(--text-secondary, #cbd5e1);
                border: 1px solid var(--border-color, #334155);
                border-radius: 20px;
                padding: 3px 12px;
                font-size: 0.75rem;
                cursor: pointer;
                transition: all 0.15s;
            }
            .omni-filter-pill:hover {
                background: rgba(59, 130, 246, 0.1);
                color: var(--primary, #3b82f6);
            }
            .omni-filter-pill.active {
                background: var(--primary, #3b82f6);
                color: #ffffff;
                border-color: var(--primary, #3b82f6);
                font-weight: 600;
            }
            .omni-result-item {
                display: flex;
                flex-direction: column;
                padding: 10px 14px;
                background: var(--bg-card, #1e293b);
                border: 1px solid var(--border-color, #334155);
                border-radius: 8px;
                cursor: pointer;
                transition: all 0.15s;
            }
            .omni-result-item:hover {
                border-color: var(--primary, #3b82f6);
                background: rgba(59, 130, 246, 0.05);
            }
            .omni-result-item.selected {
                border-color: var(--primary, #3b82f6);
                background: rgba(59, 130, 246, 0.15);
                box-shadow: 0 0 0 1px var(--primary, #3b82f6);
            }
            .omni-badge {
                display: inline-block;
                padding: 2px 6px;
                border-radius: 4px;
                font-size: 0.68rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            .omni-badge-account { background: rgba(59, 130, 246, 0.2); color: #60a5fa; }
            .omni-badge-name { background: rgba(16, 185, 129, 0.2); color: #34d399; }
            .omni-badge-voucher { background: rgba(245, 158, 11, 0.2); color: #fbbf24; }
            .omni-badge-utr { background: rgba(168, 85, 247, 0.2); color: #c084fc; }
            .omni-badge-ddo { background: rgba(239, 68, 68, 0.2); color: #f87171; }
            .omni-badge-head { background: rgba(14, 165, 233, 0.2); color: #38bdf8; border: 1px solid rgba(14, 165, 233, 0.4); }
        `;
        document.head.appendChild(style);
    }
}

function setOmniFilter(type, btn) {
    _omniActiveFilter = type;
    var pills = document.querySelectorAll('.omni-filter-pill');
    pills.forEach(function(p) { p.classList.remove('active'); });
    if (btn) btn.classList.add('active');

    // If query is active, re-query or filter results
    if (_omniLastQuery && _omniLastQuery.length >= 2) {
        var q = _omniLastQuery;
        _omniLastQuery = "";
        handleOmniSearchInput(q);
    } else {
        _renderOmniResultsList();
    }
}

function handleOmniSearchInput(query) {
    query = (query || "").trim();
    if (query === _omniLastQuery) return;
    _omniLastQuery = query;

    clearTimeout(_omniSearchDebounceTimer);
    var statusEl = document.getElementById('omni-search-status');

    if (query.length < 2) {
        if (statusEl) statusEl.textContent = "";
        document.getElementById('omni-results-placeholder').style.display = 'block';
        document.getElementById('omni-results-placeholder').innerHTML = `
            <div style="font-size: 2.5rem; margin-bottom: 12px; opacity: 0.6;">🔍</div>
            <div style="font-size: 1rem; font-weight: 600; color: var(--text-primary, #f8fafc); margin-bottom: 4px;">Instant Global Dossier Search</div>
            <div style="font-size: 0.85rem; max-width: 320px; margin: 0 auto;">Type an account number, beneficiary name, voucher number, UTR, DDO, or Major/Minor/Object head.</div>
        `;
        document.getElementById('omni-results-list').style.display = 'none';
        document.getElementById('omni-dossier-placeholder').style.display = 'block';
        document.getElementById('omni-dossier-content').style.display = 'none';
        _omniResults = null;
        return;
    }

    if (statusEl) statusEl.textContent = "Searching...";

    // Provide active searching placeholder so user never sees stale 'Not Found'
    var placeholder = document.getElementById('omni-results-placeholder');
    var list = document.getElementById('omni-results-list');
    if (placeholder && list && list.style.display === 'none') {
        placeholder.style.display = 'block';
        placeholder.innerHTML = `
            <div style="font-size: 2rem; margin-bottom: 8px;">⏳</div>
            <div style="font-weight: 600; color: var(--text-primary, #f8fafc);">Searching Datasets & Heads Directory...</div>
            <div style="font-size: 0.8rem; color: var(--text-muted, #94a3b8); margin-top: 4px;">Searching records across POL, VLC, PayRoll, and MP Accounting Directory for "${query}"...</div>
        `;
    }

    var currentSeq = ++_omniSearchSeq;

    _omniSearchDebounceTimer = setTimeout(async function() {
        try {
            if (window.pywebview && pywebview.api) {
                var promises = [];
                var shouldFetchHeads = (_omniActiveFilter === 'all' || _omniActiveFilter === 'heads');
                var shouldFetchEntities = (_omniActiveFilter !== 'heads');

                if (shouldFetchHeads && pywebview.api.search_accounting_heads) {
                    promises.push(pywebview.api.search_accounting_heads(query));
                } else {
                    promises.push(Promise.resolve({ results: [] }));
                }

                if (shouldFetchEntities && pywebview.api.search_entity) {
                    promises.push(pywebview.api.search_entity(query));
                } else {
                    promises.push(Promise.resolve({ results: [] }));
                }

                var resultsArr = await Promise.all(promises);
                var headRes = resultsArr[0];
                var entityRes = resultsArr[1];

                if (currentSeq !== _omniSearchSeq) return; // Stale query, discard

                var headItems = (headRes && headRes.results) ? headRes.results.map(function(h) {
                    return Object.assign({}, h, {
                        type: 'head',
                        is_accounting_head: true,
                        key: h.code || '',
                        party_name: h.name || h.full_title || ''
                    });
                }) : [];

                var entityItems = (entityRes && entityRes.results) ? entityRes.results : [];
                var combinedItems = headItems.concat(entityItems);

                var totalCount = combinedItems.length;
                if (statusEl) {
                    var timeStr = (entityRes && entityRes.elapsed_seconds) ? (' (' + entityRes.elapsed_seconds + 's)') : '';
                    statusEl.textContent = totalCount + ' matches' + timeStr;
                }

                _omniResults = {
                    query: query,
                    total_matches: totalCount,
                    results: combinedItems,
                    audit_flags_triggered: (entityRes && entityRes.audit_flags_triggered) ? entityRes.audit_flags_triggered : []
                };
                _renderOmniResultsList();
            }
        } catch(e) {
            if (currentSeq !== _omniSearchSeq) return;
            if (statusEl) statusEl.textContent = "Search error";
            console.error("Omni search error:", e);
        }
    }, 280);
}

function _renderOmniResultsList() {
    var container = document.getElementById('omni-results-list');
    var placeholder = document.getElementById('omni-results-placeholder');
    if (!container || !placeholder) return;

    if (!_omniResults || !_omniResults.results || _omniResults.results.length === 0) {
        placeholder.style.display = 'block';
        placeholder.innerHTML = `
            <div style="font-size: 2rem; margin-bottom: 8px;">🚫</div>
            <div style="font-weight: 600; color: var(--text-primary, #f8fafc);">No Matching Entities Found</div>
            <div style="font-size: 0.8rem; color: var(--text-muted, #94a3b8); margin-top: 4px;">No records matched "${_omniLastQuery}" in payments or payroll data.</div>
        `;
        container.style.display = 'none';
        return;
    }

    var items = _omniResults.results;
    if (_omniActiveFilter !== 'all') {
        items = items.filter(function(item) {
            var t = (item.type || '').toLowerCase();
            if (_omniActiveFilter === 'heads') {
                return t === 'head' || t === 'heads' || item.is_accounting_head;
            }
            return t === _omniActiveFilter;
        });
    }

    if (items.length === 0) {
        var filterLabel = _omniActiveFilter === 'heads' ? 'accounting head' : _omniActiveFilter;
        placeholder.style.display = 'block';
        placeholder.innerHTML = `<div style="color: var(--text-muted, #94a3b8); padding: 40px 0;">No ${filterLabel} matches found for "${_omniLastQuery}"</div>`;
        container.style.display = 'none';
        return;
    }

    placeholder.style.display = 'none';
    container.style.display = 'flex';

    var html = '';
    items.forEach(function(item, idx) {
        var isHead = item.is_accounting_head || item.type === 'head' || item.type === 'heads';
        var badgeClass = isHead ? 'omni-badge-head' : ('omni-badge-' + (item.type || 'account'));
        var badgeText = isHead ? (item.category || 'Head') : item.type;
        var amtFmt = item.total_amount ? ('₹' + Number(item.total_amount).toLocaleString('en-IN', { maximumFractionDigits: 2 })) : '';
        html += `
            <div class="omni-result-item" onclick="selectOmniEntity(${idx}, this)">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 4px;">
                    <span class="omni-badge ${badgeClass}">${badgeText}</span>
                    <div style="display: flex; align-items: center; gap: 6px;">
                        ${amtFmt ? `<span style="font-weight: 700; color: var(--primary, #3b82f6); font-size: 0.9rem;">${amtFmt}</span>` : ''}
                        ${!isHead ? `
                        <button onclick="event.stopPropagation(); exportOmniEntityByIndex(${idx})" title="Export details to Excel" style="background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.35); color: #34d399; border-radius: 4px; padding: 2px 6px; font-size: 0.72rem; cursor: pointer; display: flex; align-items: center; gap: 2px;">
                            📥
                        </button>` : `
                        <span style="font-size: 0.72rem; color: #38bdf8; font-weight: 600;">Directory</span>`}
                    </div>
                </div>
                <div style="font-weight: 600; color: var(--text-primary, #f8fafc); font-size: 0.9rem; word-break: break-all;">${_escHtml(item.key || item.code || item.value || '')}</div>
                <div style="display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--text-muted, #94a3b8); margin-top: 4px;">
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 240px;">${_escHtml(item.party_name || item.name || '')}</span>
                    <span>${isHead ? _escHtml(item.category || '') : (item.ddo_count ? (item.ddo_count + ' DDOs') : (item.count ? (item.count + ' txns') : ''))}</span>
                </div>
            </div>
        `;
    });

    container.innerHTML = html;

    // Auto-select first result
    if (items.length > 0) {
        var firstEl = container.querySelector('.omni-result-item');
        selectOmniEntity(0, firstEl);
    }
}

function selectOmniEntity(index, element) {
    if (!_omniResults || !_omniResults.results) return;
    
    var items = _omniResults.results;
    if (_omniActiveFilter !== 'all') {
        items = items.filter(function(item) {
            var t = (item.type || '').toLowerCase();
            if (_omniActiveFilter === 'heads') {
                return t === 'head' || t === 'heads' || item.is_accounting_head;
            }
            return t === _omniActiveFilter;
        });
    }

    var item = items[index];
    if (!item) return;

    _omniSelectedEntity = item;

    // Highlight selected item
    var allItems = document.querySelectorAll('.omni-result-item');
    allItems.forEach(function(el) { el.classList.remove('selected'); });
    if (element) element.classList.add('selected');

    _renderOmniDossier(item);
}

function _renderOmniDossier(entity) {
    var placeholder = document.getElementById('omni-dossier-placeholder');
    var content = document.getElementById('omni-dossier-content');
    if (!placeholder || !content) return;

    placeholder.style.display = 'none';
    content.style.display = 'block';

    var isHead = entity.is_accounting_head || entity.type === 'head' || entity.type === 'heads';
    if (isHead) {
        var code = entity.code || entity.key || '';
        var cat = entity.category || 'Accounting Head';
        var name = entity.name || entity.party_name || '';
        var fullTitle = entity.full_title || name;
        var details = entity.details || '';
        var majorCode = entity.major_code || (code.length >= 4 ? code.slice(0, 4) : '');

        content.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; padding-top: 2px; gap: 12px;">
                <div style="flex: 1; min-width: 0;">
                    <span class="omni-badge omni-badge-head" style="margin-bottom: 6px;">🏛️ ${cat}</span>
                    <h3 style="margin: 4px 0 2px 0; font-size: 1.25rem; color: #38bdf8; font-weight: 700; word-break: break-all; line-height: 1.3;">Head Code: ${_escHtml(code)}</h3>
                    <div style="font-size: 0.92rem; color: var(--text-primary, #f8fafc); font-weight: 600; margin-top: 4px;">${_escHtml(name)}</div>
                </div>
                <div style="text-align: right; flex-shrink: 0; min-width: 130px; padding: 6px 10px; background: rgba(14, 165, 233, 0.1); border-radius: 6px; border: 1px solid rgba(14, 165, 233, 0.3);">
                    <div style="font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.5px; color: #7dd3fc; margin-bottom: 2px;">Directory Status</div>
                    <div style="font-size: 0.95rem; font-weight: 700; color: #38bdf8;">MP Reference</div>
                </div>
            </div>

            <!-- Classification Cards Grid -->
            <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 16px;">
                <div style="background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 10px 12px;">
                    <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">Major Classification</div>
                    <div style="font-size: 1rem; font-weight: 700; color: var(--text-primary, #f8fafc);">${majorCode ? ('MH ' + majorCode) : 'Standard'}</div>
                </div>
                <div style="background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 10px 12px;">
                    <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">Category</div>
                    <div style="font-size: 1rem; font-weight: 700; color: #38bdf8;">${cat}</div>
                </div>
            </div>

            <!-- Hierarchy & Description Card -->
            <div style="background: rgba(30, 41, 59, 0.5); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 14px; margin-bottom: 16px;">
                <div style="font-size: 0.78rem; font-weight: 700; color: #cbd5e1; margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px;">Hierarchy & Classification Path</div>
                <div style="font-size: 0.88rem; color: #f1f5f9; line-height: 1.5; background: rgba(15, 23, 42, 0.4); border-radius: 6px; padding: 10px; border: 1px solid rgba(255,255,255,0.05);">
                    ${_escHtml(details || fullTitle)}
                </div>
            </div>

            <!-- Audit Guidance Card -->
            <div style="background: rgba(59, 130, 246, 0.08); border: 1px solid rgba(59, 130, 246, 0.25); border-radius: 8px; padding: 12px; margin-bottom: 20px;">
                <div style="font-size: 0.78rem; font-weight: 700; color: #60a5fa; margin-bottom: 4px; display: flex; align-items: center; gap: 6px;">
                    <span>ℹ️</span> Auditor Usage Note
                </div>
                <div style="font-size: 0.82rem; color: var(--text-secondary, #cbd5e1); line-height: 1.4;">
                    Use the <strong>Filter Active Table by Head</strong> button below to filter all POL transactions in the active Analyser grid for Major Head <strong>${majorCode || code}</strong>.
                </div>
            </div>

            <!-- Actions -->
            <div style="display: flex; gap: 10px; margin-top: 18px;">
                <button class="btn btn-primary btn-sm" onclick="filterTableByAccountingHead('${_escHtml(code)}')" style="flex: 1.5; justify-content: center; display: flex; align-items: center; gap: 6px; font-weight: 600;">
                    🔍 Filter Active Table by Head (${_escHtml(code)})
                </button>
                <button class="btn btn-secondary btn-sm" onclick="navigator.clipboard.writeText('${_escHtml(code)}'); if (typeof showToast==='function') showToast('Copied head code: ${_escHtml(code)}', 'info');" style="flex: 1; justify-content: center; display: flex; align-items: center; gap: 4px;">
                    📋 Copy Code
                </button>
                <button class="btn btn-secondary btn-sm" onclick="closeOmniSearch()" style="justify-content: center;">
                    Close
                </button>
            </div>
        `;
        return;
    }

    var amtFmt = entity.total_amount ? ('₹' + Number(entity.total_amount).toLocaleString('en-IN', { maximumFractionDigits: 2 })) : '₹0.00';
    var ddos = entity.ddo_list || (entity.ddo ? [entity.ddo] : []);
    var accounts = entity.account_list || (entity.type === 'account' ? [entity.key] : []);
    var vouchers = entity.vouchers || [];
    var triggeredFlags = entity.audit_flags_triggered || (_omniResults && _omniResults.audit_flags_triggered) || [];

    var ddosHtml = ddos.map(function(d) {
        return `<span style="background: rgba(148, 163, 184, 0.1); border: 1px solid var(--border-color, #334155); padding: 2px 8px; border-radius: 4px; font-size: 0.78rem;">${_escHtml(d)}</span>`;
    }).join(' ') || '<span class="text-muted">None recorded</span>';

    var accountsHtml = accounts.map(function(a) {
        return `<span style="font-family: monospace; background: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.3); color: #93c5fd; padding: 2px 8px; border-radius: 4px; font-size: 0.8rem;">${_escHtml(a)}</span>`;
    }).join(' ') || '<span class="text-muted">None recorded</span>';

    var flagsHtml = '';
    if (triggeredFlags && triggeredFlags.length > 0) {
        flagsHtml = `
            <div style="margin-bottom: 16px; background: rgba(239, 68, 68, 0.07); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 8px; padding: 10px 12px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div style="font-size: 0.78rem; font-weight: 700; color: #f87171; display: flex; align-items: center; gap: 5px;">
                        <span>🚨</span> Triggered Audit Red Flags (${triggeredFlags.length})
                    </div>
                    <span style="font-size: 0.7rem; color: #fca5a5; font-weight: 600;">High Audit Risk</span>
                </div>
                <div style="display: flex; flex-wrap: wrap; gap: 5px;">
                    ${triggeredFlags.map(function(f) {
                        var fLabel = typeof f === 'number' ? ('Check ' + f) : String(f);
                        return '<span style="background: rgba(239, 68, 68, 0.2); border: 1px solid rgba(239, 68, 68, 0.45); color: #fecaca; padding: 2px 7px; border-radius: 4px; font-size: 0.72rem; font-weight: 600;">' + fLabel + '</span>';
                    }).join('')}
                </div>
            </div>
        `;
    }

    content.innerHTML = `
        <!-- Header with protected bounds to eliminate clipping -->
        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; padding-top: 2px; gap: 12px;">
            <div style="flex: 1; min-width: 0;">
                <span class="omni-badge omni-badge-${entity.type}" style="margin-bottom: 6px;">${entity.type}</span>
                <h3 style="margin: 4px 0 2px 0; font-size: 1.25rem; color: var(--text-primary, #f8fafc); font-weight: 700; word-break: break-all; line-height: 1.3;">${_escHtml(entity.key || entity.value || '')}</h3>
                <div style="font-size: 0.85rem; color: var(--text-secondary, #cbd5e1);">${_escHtml(entity.party_name || entity.designation || '')}</div>
            </div>
            <div style="text-align: right; flex-shrink: 0; min-width: 140px; padding: 4px 8px; background: rgba(30, 41, 59, 0.4); border-radius: 6px; border: 1px solid rgba(255,255,255,0.06);">
                <div style="font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">Total Disbursed</div>
                <div style="font-size: 1.25rem; font-weight: 800; color: #60a5fa; line-height: 1.2;">${amtFmt}</div>
            </div>
        </div>

        <!-- Metrics Grid -->
        <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 16px;">
            <div style="background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">Transactions</div>
                <div style="font-size: 1.1rem; font-weight: 700; color: var(--text-primary, #f8fafc);">${entity.count || vouchers.length || 1}</div>
            </div>
            <div style="background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">DDO Entities</div>
                <div style="font-size: 1.1rem; font-weight: 700; color: var(--text-primary, #f8fafc);">${ddos.length || 1}</div>
            </div>
            <div style="background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-bottom: 2px;">Cross-Module</div>
                <div style="font-size: 0.95rem; font-weight: 700; color: ${entity.in_payroll ? '#34d399' : '#94a3b8'};">
                    ${entity.in_payroll ? '✓ POL + PayRoll' : 'POL Only'}
                </div>
            </div>
        </div>

        <!-- Triggered Red Flags -->
        ${flagsHtml}

        <!-- Linked DDOs -->
        <div style="margin-bottom: 14px;">
            <div style="font-size: 0.78rem; font-weight: 600; color: var(--text-secondary, #cbd5e1); margin-bottom: 6px;">Associated DDOs (${ddos.length}):</div>
            <div style="display: flex; flex-wrap: wrap; gap: 6px;">${ddosHtml}</div>
        </div>

        <!-- Linked Accounts -->
        <div style="margin-bottom: 16px;">
            <div style="font-size: 0.78rem; font-weight: 600; color: var(--text-secondary, #cbd5e1); margin-bottom: 6px;">Bank Accounts Linked:</div>
            <div style="display: flex; flex-wrap: wrap; gap: 6px;">${accountsHtml}</div>
        </div>

        <!-- Recent Transactions / Vouchers snippet -->
        ${vouchers.length > 0 ? `
            <div style="margin-bottom: 16px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div style="font-size: 0.78rem; font-weight: 600; color: var(--text-secondary, #cbd5e1);">
                        Associated Vouchers (showing ${vouchers.length} of ${entity.count || vouchers.length}):
                    </div>
                    <span style="font-size: 0.72rem; color: #38bdf8; font-weight: 500;">All exported in Excel</span>
                </div>
                <div style="max-height: 140px; overflow-y: auto; background: var(--bg-card, #1e293b); border: 1px solid var(--border-color, #334155); border-radius: 6px; padding: 6px 10px; font-size: 0.8rem;">
                    ${vouchers.map(v => `<div style="display: flex; justify-content: space-between; padding: 3px 0; border-bottom: 1px solid rgba(255,255,255,0.04);">
                        <span style="font-family: monospace; font-size: 0.78rem;">${_escHtml(v.voucher_no || v.voucher || '')}</span>
                        <span style="color: var(--primary, #3b82f6); font-weight: 600;">₹${Number(v.amount || 0).toLocaleString('en-IN')}</span>
                    </div>`).join('')}
                </div>
                <div style="font-size: 0.72rem; color: var(--text-muted, #94a3b8); margin-top: 5px; display: flex; align-items: center; gap: 5px;">
                    <span>💡</span> Click <strong>Export Details</strong> below to export all ${entity.count || vouchers.length} transactions with complete voucher dates, VLC classification heads, and UTRs.
                </div>
            </div>
        ` : ''}

        <!-- Actions -->
        <div style="display: flex; gap: 10px; margin-top: 18px; flex-wrap: wrap; align-items: center;">
            ${typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('pill') : ''}
            <button class="btn btn-success btn-sm" onclick="exportCurrentOmniEntity()" style="flex: 1.2; justify-content: center; display: flex; align-items: center; gap: 6px; font-weight: 600; background: #059669; border-color: #059669; color: #ffffff;">
                📥 Export Details (Excel)
            </button>
            <button class="btn btn-primary btn-sm" onclick="filterEntityInAudit('${_escHtml(entity.key || entity.value || '')}')" style="flex: 1; justify-content: center;">
                🔍 View in Audit Grid
            </button>
            <button class="btn btn-secondary btn-sm" onclick="closeOmniSearch()" style="justify-content: center;">
                Close
            </button>
        </div>
    `;
}

async function exportCurrentOmniEntity() {
    if (!_omniSelectedEntity || _omniSelectedEntity.is_accounting_head) return;
    await _doExportOmniEntity(_omniSelectedEntity);
}

async function exportOmniEntityByIndex(idx) {
    if (!_omniResults || !_omniResults.results) return;
    var items = _omniResults.results;
    if (_omniActiveFilter !== 'all') {
        items = items.filter(function(item) {
            var t = (item.type || '').toLowerCase();
            if (_omniActiveFilter === 'heads') {
                return t === 'head' || t === 'heads' || item.is_accounting_head;
            }
            return t === _omniActiveFilter;
        });
    }
    var item = items[idx];
    if (item && !item.is_accounting_head) {
        await _doExportOmniEntity(item);
    }
}

async function _doExportOmniEntity(entity) {
    if (!window.pywebview || !pywebview.api || !pywebview.api.export_entity_details) {
        if (typeof showToast === 'function') showToast('Export engine not available', 'error');
        return;
    }
    try {
        if (typeof showExportSpinner === 'function') {
            showExportSpinner('Exporting dossier for ' + (entity.key || entity.value || '') + '…');
        }
        var maskFlag = typeof getExportMaskSensitive === 'function' ? getExportMaskSensitive() : false;
        var res = await pywebview.api.export_entity_details(
            entity.type || 'account',
            entity.key || entity.value || '',
            entity.party_name || '',
            null,
            maskFlag
        );
        if (res && res.cancelled) {
            if (typeof hideExportSpinner === 'function') hideExportSpinner();
        }
    } catch(e) {
        console.error("Export entity error:", e);
        if (typeof hideExportSpinner === 'function') hideExportSpinner();
        if (typeof showToast === 'function') showToast('Export failed: ' + e, 'error');
    }
}

function filterEntityInAudit(keyValue) {
    closeOmniSearch();
    if (typeof navigate === 'function') {
        navigate('analyser');
    }
    if (typeof navigateAnalyser === 'function') {
        navigateAnalyser('flags');
    }
    // Pre-fill filter table search input
    setTimeout(function() {
        var searchInp = document.getElementById('flag-table-search');
        if (searchInp) {
            searchInp.value = keyValue;
            if (typeof filterFlagTable === 'function') {
                filterFlagTable(keyValue);
            }
        }
    }, 400);
}

window.filterTableByAccountingHead = function(code) {
    closeOmniSearch();
    if (typeof navigate === 'function') {
        navigate('analyser');
    }
    if (typeof setAnalyserStep === 'function') {
        setAnalyserStep(1);
    }
    setTimeout(function() {
        var mhInput = document.getElementById('preview-filter-mh');
        var searchInput = document.getElementById('preview-table-search');
        var mhMatch = (code || '').match(/^\d{4}/);
        if (mhInput && mhMatch) {
            mhInput.value = mhMatch[0];
        } else if (searchInput) {
            searchInput.value = code;
        }
        if (typeof applyPreviewFilters === 'function') {
            applyPreviewFilters();
        }
        if (typeof showToast === 'function') {
            showToast('Filtered preview table by Accounting Head: ' + code, 'info');
        }
    }, 350);
};

window.handleWorkstationBlocked = function(reason) {
    // Remove any existing lockdown modal
    var existing = document.getElementById('workstation-lockdown-overlay');
    if (existing) existing.remove();

    var overlay = document.createElement('div');
    overlay.id = 'workstation-lockdown-overlay';
    overlay.style.cssText = `
        position: fixed;
        top: 0; left: 0; right: 0; bottom: 0;
        background: rgba(10, 10, 15, 0.96);
        backdrop-filter: blur(12px);
        z-index: 999999999;
        display: flex;
        align-items: center;
        justify-content: center;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        color: #f8fafc;
    `;

    overlay.innerHTML = `
        <div style="max-width: 520px; width: 90%; background: #1e1e2d; border: 2px solid #ef4444; border-radius: 14px; padding: 32px 28px; text-align: center; box-shadow: 0 25px 60px rgba(239, 68, 68, 0.25);">
            <div style="width: 68px; height: 68px; border-radius: 50%; background: rgba(239, 68, 68, 0.15); border: 2px solid #ef4444; display: flex; align-items: center; justify-content: center; margin: 0 auto 18px auto; font-size: 2rem;">
                🔒
            </div>
            <h2 style="font-size: 1.4rem; font-weight: 800; color: #f87171; margin: 0 0 10px 0; letter-spacing: 0.5px;">WORKSTATION ACCESS SUSPENDED</h2>
            <div style="font-size: 0.92rem; color: #cbd5e1; line-height: 1.5; margin-bottom: 20px; background: rgba(0,0,0,0.3); border-radius: 8px; padding: 12px 14px; border: 1px solid rgba(255,255,255,0.06);">
                ${_escHtml(reason || 'This workstation has been blocked by the Administrator.')}
            </div>
            <div style="font-size: 0.8rem; color: #94a3b8; margin-bottom: 24px; line-height: 1.4;">
                If you believe this is an error, contact your administrator with your Workstation Hardware ID:
                <div id="lockdown-hwid-display" style="margin-top: 8px; font-family: monospace; font-size: 0.85rem; background: #0f172a; padding: 8px 12px; border-radius: 6px; border: 1px solid #334155; color: #38bdf8; word-break: break-all; user-select: all;">
                    Fetching Hardware ID...
                </div>
            </div>
            <div style="display: flex; gap: 12px; justify-content: center;">
                <button onclick="navigator.clipboard.writeText(document.getElementById('lockdown-hwid-display').textContent.trim()); showToast('Hardware ID copied to clipboard.', 'success');" style="padding: 10px 18px; border-radius: 6px; background: #334155; color: #ffffff; border: none; font-weight: 600; cursor: pointer; font-size: 0.85rem;">
                    📋 Copy Hardware ID
                </button>
                <button onclick="if(window.pywebview && pywebview.api && pywebview.api.close_app) { pywebview.api.close_app(); } else { window.close(); }" style="padding: 10px 22px; border-radius: 6px; background: #dc2626; color: #ffffff; border: none; font-weight: 700; cursor: pointer; font-size: 0.85rem;">
                    Exit Application
                </button>
            </div>
        </div>
    `;

    document.body.appendChild(overlay);

    if (window.pywebview && pywebview.api && pywebview.api.get_machine_hwid) {
        pywebview.api.get_machine_hwid().then(function(hwid) {
            var hwidEl = document.getElementById('lockdown-hwid-display');
            if (hwidEl && hwid) hwidEl.textContent = hwid;
        }).catch(function() {});
    }
};

