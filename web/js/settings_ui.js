/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Settings Page + Per-Flag Settings Modal
   ═══════════════════════════════════════════════════════════════ */

var currentSettingsFlag = null;
var currentSettingsFields = [];

var _exclKeywords = []; // local working copy

function buildThemePickerHtml() {
    var html = '<div class="theme-picker" id="theme-picker" role="group" aria-label="Application theme">';
    for (var i = 0; i < THEME_ORDER.length; i++) {
        var id = THEME_ORDER[i];
        var def = THEME_DEFS[id];
        var sw = def.swatch || {};
        var swatchBg = sw.bg || '#18181b';
        var side = sw.side || swatchBg;
        var card = sw.card || swatchBg;
        var accent = sw.accent || '#2563eb';
        if (def.system) {
            swatchBg = 'linear-gradient(135deg, #f8fafc 50%, #09090b 50%)';
            side = 'transparent';
            card = 'linear-gradient(135deg, rgba(248,250,252,0.94) 50%, rgba(9,9,11,0.94) 50%)';
        }
        html += '<button type="button" class="theme-card" data-theme="' + id + '"' +
            ' onclick="changeTheme(\'' + id + '\')" aria-pressed="false"' +
            ' aria-label="' + def.label + ' (' + def.mode + ')"' +
            ' title="' + def.label + '">' +
            '<span class="theme-swatch" style="background:' + swatchBg + ';">' +
                '<span class="theme-swatch-side" style="background:' + side + ';"></span>' +
                '<span class="theme-swatch-card" style="background:' + card + ';">' +
                    '<span class="theme-swatch-accent" style="background:' + accent + ';"></span>' +
                '</span>' +
            '</span>' +
            '<span class="theme-card-label">' + def.label + '</span>' +
            '<span class="theme-card-mode">' + def.mode + '</span>' +
        '</button>';
    }
    html += '</div>';
    return html;
}

function initSettings() {
    var panel = document.getElementById('panel-settings');
    if (!panel) return;
    panel.innerHTML =
        '<div class="page-header">' +
            '<h1 class="page-title">Settings</h1>' +
            '<p class="page-subtitle">Configure application preferences</p>' +
        '</div>' +
        '<div style="max-width:680px;display:flex;flex-direction:column;gap:28px;">' +
            // ── Admin User Management (Web Server Edition) ──
            '<div class="settings-card admin-only" id="settings-admin-card" style="display:none; border:1px solid rgba(147, 51, 234, 0.4); background: linear-gradient(135deg, rgba(147, 51, 234, 0.08), rgba(37, 99, 235, 0.05)); border-radius:12px; padding:20px;">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
                    '<div style="display:flex;align-items:center;gap:8px;">' +
                        '👥 User Management &amp; Team Administration' +
                        '<span class="badge" style="background:#9333ea;color:#fff;font-size:0.7rem;padding:2px 8px;border-radius:10px;font-weight:700;">ADMIN</span>' +
                    '</div>' +
                    '<a href="/admin" class="btn btn-primary btn-sm" style="background:linear-gradient(135deg, #7c3aed, #2563eb); text-decoration:none;" target="_self">Open Admin Console ↗</a>' +
                '</div>' +
                '<p style="color:var(--text-muted);font-size:0.85rem;line-height:1.5;margin-bottom:12px;">' +
                    'Create and manage auditor accounts, assign administrator roles, reset passwords, inspect live presence, and manage workspace storage.' +
                '</p>' +
            '</div>' +

            // ── General ──
            '<div class="settings-card">' +
                '<div class="settings-card-title">⚙ General</div>' +
                '<div class="form-group">' +
                    '<label class="form-label">Theme</label>' +
                    buildThemePickerHtml() +
                    '<div style="font-size:0.78rem;color:var(--text-muted);margin-top:8px;line-height:1.5;">' +
                        'Press <strong>Ctrl + \\</strong> or <strong>F8</strong> to cycle. ' +
                        '<strong>System (Auto)</strong> follows your Windows light/dark setting.' +
                    '</div>' +
                '</div>' +
                '<div class="form-group">' +
                    '<label class="form-label">Username</label>' +
                    '<div class="form-row">' +
                        '<input type="text" id="setting-username" placeholder="Auditor Name" />' +
                        '<button class="btn btn-primary" onclick="saveUsernameFromSettings()" style="min-width:80px">Save</button>' +
                    '</div>' +
                '</div>' +
                '<div class="form-group">' +
                    '<label class="form-label">Download Storage Folder</label>' +
                    '<div class="form-row">' +
                        '<input type="text" id="setting-folder" placeholder="Select folder..." readonly />' +
                        '<button class="btn btn-secondary" onclick="browseFolder()" style="min-width:80px">Browse</button>' +
                    '</div>' +
                '</div>' +
                '<div class="form-group" style="margin-bottom:0;">' +
                    '<label class="form-label">Export Privacy (Default: OFF)</label>' +
                    (typeof renderExportMaskToggleHtml === 'function' ? renderExportMaskToggleHtml('modal') : '') +
                '</div>' +
            '</div>' +

            // ── Workstation License ──
            '<div class="settings-card" id="settings-license-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '🛡️ Workstation License & Security' +
                        '<span id="lic-status-badge" class="badge" style="background:#22c55e;color:#fff;font-size:0.75rem;padding:2px 8px;border-radius:12px;font-weight:600;">Active</span>' +
                    '</div>' +
                    '<button class="btn btn-secondary btn-sm" onclick="showLicenseActivationModalFromSettings()" style="padding:4px 10px;font-size:0.78rem;">Renew / Change Key</button>' +
                '</div>' +
                '<div style="display:flex;flex-direction:column;gap:10px;font-size:0.83rem;color:var(--text-secondary);">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>Workstation HWID:</span>' +
                        '<div style="display:flex;align-items:center;gap:10px;">' +
                            '<span id="lic-hwid-display" style="font-family:monospace;color:var(--text-primary);font-weight:600;">Loading...</span>' +
                            '<button id="copy-settings-hwid-btn" class="btn btn-secondary btn-sm" onclick="copySettingsHwid()" style="padding:2px 8px;font-size:0.75rem;cursor:pointer;">📋 Copy</button>' +
                        '</div>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>License Plan:</span>' +
                        '<span id="lic-plan-display" style="color:var(--text-primary);font-weight:600;">Loading...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;">' +
                        '<span>Expiry Date:</span>' +
                        '<span id="lic-expiry-display" style="color:var(--text-primary);font-weight:600;">Loading...</span>' +
                    '</div>' +
                '</div>' +
            '</div>' +

            // ── Adaptive Hardware & Performance Scaling ──
            '<div class="settings-card" id="settings-hardware-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '⚡ Adaptive Hardware &amp; Performance' +
                        '<span id="hw-tier-badge" class="badge" style="background:#10b981;color:#fff;font-size:0.75rem;padding:2px 8px;border-radius:12px;font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<button class="btn btn-secondary btn-sm" onclick="rescanHardwareProfile()" style="padding:4px 10px;font-size:0.78rem;" title="Re-detect host CPU and RAM resources">↺ Re-scan Hardware</button>' +
                '</div>' +
                '<p id="hw-desc-display" style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'Automatically detects host CPU cores and physical RAM to adaptively scale DuckDB analytical threads, parallel worker batches, and memory allocation.' +
                '</p>' +
                '<div style="display:flex;flex-direction:column;gap:10px;font-size:0.83rem;color:var(--text-secondary);">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>Detected CPU:</span>' +
                        '<span id="hw-cpu-display" style="color:var(--text-primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>System Memory (RAM):</span>' +
                        '<span id="hw-ram-display" style="color:var(--text-primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>Active Profile:</span>' +
                        '<span id="hw-mode-display" style="color:var(--primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>Parallel Check Workers:</span>' +
                        '<span id="hw-workers-display" style="color:var(--text-primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-color);padding-bottom:8px;">' +
                        '<span>DuckDB Analytical Limits:</span>' +
                        '<span id="hw-duckdb-display" style="color:var(--text-primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                        '<span>SQLite In-Memory Cache:</span>' +
                        '<span id="hw-cache-display" style="color:var(--text-primary);font-weight:600;">Detecting...</span>' +
                    '</div>' +
                '</div>' +
            '</div>' +

            // ── Exclusion Keywords ──
            '<div class="settings-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '🚫 Party Name Exclusion Keywords' +
                        '<span id="excl-count-badge" class="excl-count-badge">0</span>' +
                    '</div>' +
                    // Toggle Switch
                    '<label class="switch" style="display:inline-flex;align-items:center;cursor:pointer;user-select:none;font-size:0.82rem;font-weight:600;gap:8px;color:var(--text-secondary);">' +
                        '<input type="checkbox" id="excl-toggle" style="display:none;" onchange="updateExclToggleVisual(this.checked)" />' +
                        '<span class="switch-slider"></span>' +
                        '<span id="excl-toggle-label">Enabled</span>' +
                    '</label>' +
                '</div>' +
                '<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'If enabled, accounts matching any keyword below are excluded from every flag analysis. Matching is case-insensitive and partial.' +
                '</p>' +
                '<div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">' +
                    '<input type="text" id="excl-search-kw" placeholder="🔍 Filter/Search keywords below..." oninput="renderExclTags()" style="flex:1;font-size:0.82rem;padding:6px 12px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;color:var(--text-primary);" />' +
                '</div>' +
                '<div id="excl-tags-container" class="excl-tags-container"></div>' +
                '<div class="form-row" style="margin-top:12px;gap:8px;">' +
                    '<input type="text" id="excl-new-keyword" placeholder="Type a new keyword and press Enter…"' +
                        ' onkeydown="if(event.key===\'Enter\'){event.preventDefault();addExclKeyword();}" style="flex:1;" />' +
                    '<button class="btn btn-secondary" onclick="addExclKeyword()" style="min-width:80px">+ Add</button>' +
                '</div>' +
                '<div style="display:flex;gap:10px;margin-top:16px;flex-wrap:wrap;">' +
                    '<button class="btn btn-primary" onclick="saveExclKeywords()" id="excl-save-btn">💾 Save Keywords</button>' +
                    '<button class="btn btn-secondary" onclick="loadExclKeywords()">↺ Reload</button>' +
                    '<button class="btn btn-secondary" onclick="restoreAuditExclKeywords()" title="Reset to comprehensive institutional & government payee exclusion list">⟲ Reset to Audit List</button>' +
                '</div>' +
                '<div id="excl-status" style="margin-top:10px;font-size:0.8rem;color:var(--success);display:none;"></div>' +
            '</div>' +

            // ── Active Audit Checks Manager ──
            '<div class="settings-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;flex-wrap:wrap;gap:10px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '<span>📋 Active Audit Checks Manager</span>' +
                        '<span id="enabled-checks-count-badge" class="badge" style="background:var(--primary);color:#fff;font-size:0.75rem;padding:2px 8px;border-radius:12px;font-weight:600;">26/26 Active</span>' +
                    '</div>' +
                    '<div style="display:flex;gap:8px;align-items:center;">' +
                        '<button class="btn btn-secondary btn-sm" onclick="setAllChecksStatus(true)" style="padding:4px 10px;font-size:0.78rem;">✓ Enable All</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="setAllChecksStatus(false)" style="padding:4px 10px;font-size:0.78rem;">✕ Disable All</button>' +
                        '<button class="btn btn-secondary btn-sm" onclick="resetChecksToDefault()" style="padding:4px 10px;font-size:0.78rem;" title="Reset all checks to enabled">⟲ Reset</button>' +
                    '</div>' +
                '</div>' +
                '<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'Enable or disable specific audit checks as needed. Disabled checks are automatically skipped during <strong>"Run All Checks"</strong> and dimmed in the sidebar.' +
                '</p>' +
                '<div id="audit-checks-manager-container" style="display:flex;flex-direction:column;gap:14px;"></div>' +
            '</div>' +

            // ── Software Updates ──
            '<div class="settings-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '🚀 Software Updates' +
                        '<span class="badge" style="background:var(--bg-secondary);color:var(--primary);font-size:0.75rem;padding:2px 8px;border-radius:4px;font-weight:600;">v3.5.2 Pro<span class="dev-only"> (Dev)</span></span>' +
                    '</div>' +
                    '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">' +
                        '<button id="btn-repair-update" class="btn btn-secondary btn-sm" onclick="reinstallLatestBuild()" style="padding:6px 12px;font-size:0.8rem;" title="Re-download and reinstall the latest published build (fixes same-version updates or corrupted files)">🔄 Reinstall / Repair</button>' +
                        '<button id="btn-check-updates" class="btn btn-primary btn-sm" onclick="checkForUpdates(true)" style="padding:6px 14px;font-size:0.8rem;">Check for Updates</button>' +
                    '</div>' +
                '</div>' +
                '<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'Keep TI Studio Pro updated with the latest audit checks, bug fixes, and performance improvements.' +
                '</p>' +
                '<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;margin-bottom:12px;">' +
                    '<div>' +
                        '<div style="font-size:0.85rem;font-weight:600;color:var(--text-primary);">Check for updates automatically on startup</div>' +
                        '<div style="font-size:0.75rem;color:var(--text-muted);">Notifies you immediately when a new patch or release is available</div>' +
                    '</div>' +
                    '<label class="switch" style="display:inline-flex;align-items:center;cursor:pointer;user-select:none;font-size:0.82rem;font-weight:600;gap:8px;color:var(--text-secondary);">' +
                        '<input type="checkbox" id="setting-auto-update" style="display:none;" onchange="toggleAutoUpdateSetting(this.checked)" />' +
                        '<span class="switch-slider"></span>' +
                    '</label>' +
                '</div>' +
                '<div class="form-group" style="margin-top:10px;">' +
                    '<label class="form-label" style="font-size:0.8rem;color:var(--text-secondary);">Update Config / Gist URL (Optional)</label>' +
                    '<div class="form-row">' +
                        '<input type="text" id="setting-update-url" placeholder="https://gist.githubusercontent.com/.../raw/config.json" style="font-size:0.82rem;" />' +
                        '<button class="btn btn-secondary btn-sm" onclick="saveUpdateUrlFromSettings()" style="min-width:70px;">Save</button>' +
                    '</div>' +
                '</div>' +
                '<div id="update-check-status" style="font-size:0.82rem;display:none;padding:6px 2px;"></div>' +
            '</div>' +

            // ── Feedback & Bug Reporting ──
            '<div class="settings-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '🐛 User Feedback &amp; Bug Reporting' +
                    '</div>' +
                    '<button class="btn btn-secondary btn-sm" onclick="openBugReportModal()" style="padding:6px 14px;font-size:0.8rem;display:inline-flex;align-items:center;gap:6px;">' +
                        '<span>📝</span> Submit Bug / Feedback' +
                    '</button>' +
                '</div>' +
                '<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'Report software bugs, calculation discrepancies, or feature suggestions directly from the application. Supports screenshots, clipboard paste (Ctrl+V), and logs.' +
                '</p>' +
                '<div class="form-group">' +
                    '<label class="form-label" style="font-size:0.8rem;color:var(--text-secondary);">Google Apps Script Webhook URL (for Google Sheet / Drive integration)</label>' +
                    '<div class="form-row">' +
                        '<input type="text" id="setting-bug-webhook-url" placeholder="https://script.google.com/macros/s/.../exec" style="font-size:0.82rem;" />' +
                        '<button class="btn btn-secondary btn-sm" onclick="saveBugWebhookFromSettings()" style="min-width:70px;">Save</button>' +
                    '</div>' +
                '</div>' +
            '</div>' +

            // ── Keyboard Shortcuts ──
            '<div class="settings-card">' +
                '<div class="settings-card-title" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '⌨️ Keyboard Shortcuts' +
                    '</div>' +
                    '<button class="btn btn-secondary btn-sm" onclick="openShortcutsModal()" style="padding:6px 14px;font-size:0.8rem;display:inline-flex;align-items:center;gap:6px;">' +
                        '<span>⌨️</span> View All Shortcuts' +
                    '</button>' +
                '</div>' +
                '<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;line-height:1.6;">' +
                    'Boost your audit workflow efficiency with built-in hotkeys:' +
                '</p>' +
                '<div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(200px, 1fr));gap:10px;font-size:0.82rem;">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;"><span>Omni-Search</span><kbd style="background:rgba(255,255,255,0.1);padding:2px 6px;border-radius:4px;font-size:0.75rem;">Ctrl + K</kbd></div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;"><span>Developer Mode</span><kbd style="background:rgba(255,255,255,0.1);padding:2px 6px;border-radius:4px;font-size:0.75rem;">Ctrl + Shift + D</kbd></div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;"><span>Bug Report</span><kbd style="background:rgba(255,255,255,0.1);padding:2px 6px;border-radius:4px;font-size:0.75rem;">Ctrl + Shift + B</kbd></div>' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;"><span>Cycle Theme</span><kbd style="background:rgba(255,255,255,0.1);padding:2px 6px;border-radius:4px;font-size:0.75rem;">Ctrl + \\</kbd></div>' +
                '</div>' +
            '</div>' +

        '</div>';

    // Set current values after DOM render
    setTimeout(function() {
        if (typeof updateThemePicker === 'function') updateThemePicker(appSettings.theme || 'Dark');
        var un = document.getElementById('setting-username');
        if (un) un.value = appSettings.username || '';
        var fl = document.getElementById('setting-folder');
        if (fl) fl.value = appSettings.storage_root || appSettings.downloader_folder || '';
        if (window.pywebview && pywebview.api && typeof pywebview.api.get_settings === 'function') {
            pywebview.api.get_settings().then(function(liveCfg) {
                if (liveCfg && typeof liveCfg === 'object') {
                    if (liveCfg.username) {
                        appSettings.username = liveCfg.username;
                        if (un) un.value = liveCfg.username;
                    }
                    if (liveCfg.storage_root) appSettings.storage_root = liveCfg.storage_root;
                    if (liveCfg.downloader_folder) appSettings.downloader_folder = liveCfg.downloader_folder;
                    if (fl) fl.value = appSettings.storage_root || appSettings.downloader_folder || '';
                }
            }).catch(function() {});
        }
        var au = document.getElementById('setting-auto-update');
        if (au) au.checked = (appSettings.check_updates_on_startup !== false);
        var uu = document.getElementById('setting-update-url');
        if (uu) uu.value = appSettings.update_config_url || '';
        var bwh = document.getElementById('setting-bug-webhook-url');
        if (bwh) {
            bwh.value = appSettings.bug_report_webhook_url || '';
            if (window.pywebview && pywebview.api && pywebview.api.get_bug_report_config) {
                pywebview.api.get_bug_report_config().then(function(res) {
                    if (res && res.webhook_url && bwh) {
                        bwh.value = res.webhook_url;
                    }
                }).catch(function() {});
            }
        }
        loadExclKeywords();
        loadAuditChecksSettings();
        loadLicenseSettingsCard();
        loadHardwareSettingsCard();
    }, 50);
}

window.loadLicenseSettingsCard = async function() {
    try {
        if (!window.pywebview || !pywebview.api || !pywebview.api.get_license_info) return;
        var info = await pywebview.api.get_license_info();
        var badge = document.getElementById('lic-status-badge');
        var hwidEl = document.getElementById('lic-hwid-display');
        var planEl = document.getElementById('lic-plan-display');
        var expEl = document.getElementById('lic-expiry-display');
        
        if (hwidEl && info.hwid) hwidEl.textContent = info.hwid;
        if (planEl) planEl.textContent = info.plan_label || info.plan || 'Standard';
        if (expEl) {
            if (info.is_permanent) {
                expEl.textContent = 'Permanent / Lifetime';
                expEl.style.color = '#34d399';
            } else if (info.expires_date) {
                expEl.textContent = info.expires_date + (info.days_remaining >= 0 ? ' (' + info.days_remaining + ' days remaining)' : '');
                expEl.style.color = info.days_remaining <= 7 ? '#f87171' : 'var(--text-primary)';
            }
        }
        if (badge) {
            if (info.valid) {
                badge.textContent = info.is_permanent ? 'Lifetime Active' : 'Active';
                badge.style.background = '#10b981';
            } else {
                badge.textContent = info.reason === 'EXPIRED' ? 'Expired' : 'Not Activated';
                badge.style.background = '#ef4444';
            }
        }
    } catch(e) {}
};

window.loadHardwareSettingsCard = async function() {
    try {
        var prof = window.systemHardwareProfile;
        if (!prof && window.pywebview && pywebview.api && pywebview.api.get_hardware_profile) {
            prof = await pywebview.api.get_hardware_profile();
            window.systemHardwareProfile = prof;
        }
        if (!prof) return;

        var badge = document.getElementById('hw-tier-badge');
        var cpuEl = document.getElementById('hw-cpu-display');
        var ramEl = document.getElementById('hw-ram-display');
        var modeEl = document.getElementById('hw-mode-display');
        var workersEl = document.getElementById('hw-workers-display');
        var duckdbEl = document.getElementById('hw-duckdb-display');
        var cacheEl = document.getElementById('hw-cache-display');
        var descEl = document.getElementById('hw-desc-display');

        if (cpuEl) cpuEl.textContent = prof.cpu_count + ' Logical Cores detected';
        if (ramEl) {
            var availText = prof.available_ram_gb ? ' (' + prof.available_ram_gb + ' GB free)' : '';
            ramEl.textContent = prof.total_ram_gb + ' GB Total' + availText;
        }
        if (modeEl) modeEl.textContent = prof.tier_label || (prof.tier === 'high' ? 'Ultra Performance' : (prof.tier === 'mid' ? 'Turbo Mode' : 'Balanced Mode'));
        if (workersEl) workersEl.textContent = prof.max_batch_workers + ' Parallel Check Workers';
        if (duckdbEl) duckdbEl.textContent = prof.duckdb_memory_limit + ' Cap • ' + prof.duckdb_threads + ' Analytical Threads';
        if (cacheEl) cacheEl.textContent = Math.round((prof.sqlite_cache_kb || 64000) / 1024) + ' MB Dynamic Buffer';
        if (descEl) descEl.textContent = prof.tier_desc || '';

        if (badge) {
            if (prof.tier === 'high') {
                badge.textContent = 'Ultra Performance (' + prof.cpu_count + ' Cores)';
                badge.style.background = '#8b5cf6';
            } else if (prof.tier === 'mid') {
                badge.textContent = 'Turbo Mode (' + prof.cpu_count + ' Cores)';
                badge.style.background = '#10b981';
            } else {
                badge.textContent = 'Balanced Mode (' + prof.cpu_count + ' Cores)';
                badge.style.background = '#0284c7';
            }
        }
    } catch (e) {
        console.warn('[HardwareUI] Failed to load profile:', e);
    }
};

window.updateHardwareBadge = function() {
    loadHardwareSettingsCard();
};

window.rescanHardwareProfile = async function() {
    try {
        if (window.pywebview && pywebview.api && pywebview.api.get_hardware_profile) {
            window.systemHardwareProfile = await pywebview.api.get_hardware_profile();
            await loadHardwareSettingsCard();
            if (typeof showToast === 'function') {
                showToast('Hardware profile updated: ' + (window.systemHardwareProfile.tier_label || 'Adaptive Auto'), 'success');
            }
        }
    } catch(e) {
        console.error('Error rescanning hardware:', e);
    }
};

window.showLicenseActivationModalFromSettings = async function() {
    try {
        var info = {};
        if (window.pywebview && pywebview.api && pywebview.api.get_license_info) {
            info = await pywebview.api.get_license_info();
        }
        if (typeof handleLicenseActivationRequired === 'function') {
            handleLicenseActivationRequired(info);
        }
    } catch(e) {}
};

window.copySettingsHwid = function() {
    var el = document.getElementById('lic-hwid-display');
    if (!el) return;
    var hwid = el.textContent.trim();
    if (hwid && hwid !== 'Loading...') {
        navigator.clipboard.writeText(hwid).then(function() {
            var btn = document.getElementById('copy-settings-hwid-btn');
            if (btn) {
                btn.textContent = '✓ Copied!';
                btn.style.background = '#059669';
                setTimeout(function() {
                    btn.textContent = '📋 Copy';
                    btn.style.background = '';
                }, 2000);
            }
            if (typeof showToast === 'function') {
                showToast('Workstation HWID copied to clipboard!', 'info');
            }
        });
    }
};

function toggleAutoUpdateSetting(enabled) {
    if (typeof appSettings === 'undefined') appSettings = {};
    appSettings.check_updates_on_startup = enabled;
    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        pywebview.api.save_settings({ check_updates_on_startup: enabled });
        showToast("Auto-update preference saved.", "info");
    }
}

function saveUpdateUrlFromSettings() {
    var input = document.getElementById('setting-update-url');
    if (!input) return;
    if (typeof appSettings === 'undefined') appSettings = {};
    appSettings.update_config_url = input.value.trim();
    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        pywebview.api.save_settings({ update_config_url: appSettings.update_config_url });
        showToast("Update server URL saved.", "success");
    }
}

window.saveBugWebhookFromSettings = async function() {
    var input = document.getElementById('setting-bug-webhook-url');
    if (!input) return;
    var val = input.value.trim();
    if (typeof appSettings === 'undefined') appSettings = {};
    appSettings.bug_report_webhook_url = val;
    try {
        if (window.pywebview && pywebview.api && pywebview.api.save_bug_report_config) {
            await pywebview.api.save_bug_report_config(val);
        } else if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
            await pywebview.api.save_settings(appSettings);
        }
        if (typeof showToast === 'function') {
            showToast("Google Apps Script Webhook URL saved successfully.", "success");
        }
    } catch(err) {
        console.error("Failed to save bug webhook URL:", err);
        if (typeof showToast === 'function') {
            showToast("Failed to save webhook URL: " + err, "error");
        }
    }
};

// ── Exclusion Keywords Management ────────────────────────────────────────────

function updateExclToggleVisual(checked) {
    var lbl = document.getElementById('excl-toggle-label');
    var container = document.getElementById('excl-tags-container');
    if (lbl) {
        lbl.textContent = checked ? 'Enabled' : 'Disabled';
        lbl.style.color = checked ? 'var(--success)' : 'var(--text-muted)';
    }
    if (container) {
        container.style.opacity = checked ? '1' : '0.45';
        container.style.pointerEvents = checked ? 'auto' : 'none';
    }
}

async function loadExclKeywords() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.get_exclusion_keywords) {
        renderExclTags();
        return;
    }
    try {
        var res = await pywebview.api.get_exclusion_keywords();
        _exclKeywords = (res && Array.isArray(res.keywords)) ? res.keywords.slice() : [];
        
        var toggle = document.getElementById('excl-toggle');
        if (toggle) {
            toggle.checked = res && res.enabled !== false;
            updateExclToggleVisual(toggle.checked);
        }
        renderExclTags();
    } catch(e) {
        if (typeof showToast === 'function') {
            showToast('Failed to load exclusion keywords: ' + e, 'error');
        }
    }
}

function renderExclTags() {
    var container = document.getElementById('excl-tags-container');
    var badge = document.getElementById('excl-count-badge');
    if (!container) return;
    if (badge) badge.textContent = _exclKeywords.length;
    if (_exclKeywords.length === 0) {
        container.innerHTML = '<span style="color:var(--text-muted);font-size:0.82rem;">No keywords configured. All party names will pass through.</span>';
        return;
    }

    var filterInp = document.getElementById('excl-search-kw');
    var q = filterInp ? filterInp.value.trim().toUpperCase() : '';

    var filteredItems = [];
    _exclKeywords.forEach(function(kw, origIdx) {
        if (!q || kw.toUpperCase().indexOf(q) !== -1) {
            filteredItems.push({ kw: kw, origIdx: origIdx });
        }
    });

    if (filteredItems.length === 0) {
        container.innerHTML = '<span style="color:var(--text-muted);font-size:0.82rem;">No keywords match "' + _escHtml(q) + '" (' + _exclKeywords.length + ' total).</span>';
        return;
    }

    container.innerHTML = filteredItems.map(function(item) {
        return '<span class="excl-tag">' +
            _escHtml(item.kw) +
            '<button class="excl-tag-del" onclick="removeExclKeyword(' + item.origIdx + ')" title="Remove">✕</button>' +
        '</span>';
    }).join('');
}

function addExclKeyword() {
    var inp = document.getElementById('excl-new-keyword');
    if (!inp) return;
    var val = inp.value.trim().toUpperCase();
    if (!val) return;
    if (_exclKeywords.map(function(k){return k.toUpperCase();}).indexOf(val) !== -1) {
        showToast('Keyword already exists', 'error');
        return;
    }
    _exclKeywords.push(inp.value.trim());
    inp.value = '';
    renderExclTags();
}

function removeExclKeyword(idx) {
    _exclKeywords.splice(idx, 1);
    renderExclTags();
}

async function restoreAuditExclKeywords() {
    if (!(await showConfirmDialog('Reset Exclusion Keywords', 'Reset party exclusion keywords to the comprehensive institutional & government payee list (255+ audit verified keywords)?', 'Reset', '#dc2626'))) return;
    try {
        var res = await pywebview.api.reset_exclusion_keywords();
        if (res && res.keywords) {
            _exclKeywords = res.keywords.slice();
            renderExclTags();
            var toggle = document.getElementById('excl-toggle');
            if (toggle) {
                toggle.checked = true;
                updateExclToggleVisual(true);
            }
            showToast('Reset to Audit Recommended exclusion list (' + _exclKeywords.length + ' keywords)', 'success');
        }
    } catch(e) {
        showToast('Error resetting exclusions: ' + e, 'error');
    }
}

async function saveExclKeywords() {
    var btn = document.getElementById('excl-save-btn');
    var status = document.getElementById('excl-status');
    var toggle = document.getElementById('excl-toggle');
    var enabled = toggle ? toggle.checked : true;
    
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    try {
        var res = await pywebview.api.save_exclusion_keywords(_exclKeywords, enabled);
        if (res && res.error) {
            showToast('Save failed: ' + res.error, 'error');
        } else {
            _exclKeywords = res.keywords || _exclKeywords;
            renderExclTags();
            if (toggle) {
                toggle.checked = res.enabled !== false;
                updateExclToggleVisual(toggle.checked);
            }
            if (status) {
                var keywordWord = res.count === 1 ? ' keyword' : ' keywords';
                var statusText = '✓ Exclusions ' + (res.enabled ? 'Enabled' : 'Disabled') + ' (' + (res.count || 0) + keywordWord + '). Re-run flag to apply.';
                status.textContent = statusText;
                status.style.display = 'block';
                setTimeout(function(){ status.style.display = 'none'; }, 5000);
            }
            showToast('Exclusion settings saved!', 'success');
        }
    } catch(e) {
        showToast('Error saving: ' + e, 'error');
    } finally {
        if (btn) { btn.disabled = false; btn.textContent = '💾 Save Keywords'; }
    }
}


function changeTheme(value) {
    var id = (typeof normalizeThemeId === 'function') ? normalizeThemeId(value) : (value || 'Dark');
    appSettings.theme = id;

    if (typeof applyTheme === 'function') {
        // applyTheme also refreshes the theme picker, dashboard charts and any
        // open analytics canvas so colours update immediately.
        applyTheme(id);
    } else {
        document.body.classList.remove('theme-dark', 'theme-light', 'theme-paper');
        if (id === 'Light') {
            document.body.classList.add('theme-light');
        } else if (id === 'Paper') {
            document.body.classList.add('theme-light', 'theme-paper');
        } else {
            document.body.classList.add('theme-dark');
        }
    }

    if (typeof updateThemePicker === 'function') updateThemePicker(id);

    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        pywebview.api.save_settings({ theme: id });
    }
}

async function saveUsernameFromSettings() {
    var name = document.getElementById('setting-username').value.trim();
    if (!name) return;
    appSettings.username = name;
    try {
        var res = await pywebview.api.save_username(name);
        if (res && res.error) {
            showToast('Failed to save username: ' + res.error, 'error');
            return;
        }
        if (res && res.storage_root) appSettings.storage_root = res.storage_root;
        if (res && res.downloader_folder) appSettings.downloader_folder = res.downloader_folder;
        var fl = document.getElementById('setting-folder');
        if (fl && (appSettings.storage_root || appSettings.downloader_folder)) {
            fl.value = appSettings.storage_root || appSettings.downloader_folder;
        }
    } catch(e) {}
    var el = document.getElementById('sidebar-username');
    if (el) el.textContent = name;
    showToast('Username saved!', 'success');
}

async function browseFolder() {
    try {
        var folder = await pywebview.api.select_folder();
        if (folder) {
            if (window.pywebview && pywebview.api && typeof pywebview.api.set_storage_root === 'function') {
                var res = await pywebview.api.set_storage_root(folder);
                if (res && res.error) {
                    showToast('Folder update failed: ' + res.error, 'error');
                    return;
                }
                if (res && res.storage_root) {
                    appSettings.storage_root = res.storage_root;
                    appSettings.downloader_folder = res.downloader_folder;
                    var fl = document.getElementById('setting-folder');
                    if (fl) fl.value = res.storage_root;
                    if (typeof refreshVoudIframeConfig === 'function') refreshVoudIframeConfig();
                    showToast('Storage folder updated: ' + res.storage_root, 'success');
                }
            } else {
                var fl = document.getElementById('setting-folder');
                if (fl) fl.value = folder;
                appSettings.storage_root = folder;
                appSettings.downloader_folder = folder;
                if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
                    await pywebview.api.save_settings({ storage_root: folder, downloader_folder: folder });
                }
                showToast('Storage folder updated!', 'success');
            }
        }
    } catch(e) {
        console.error('Error in browseFolder:', e);
    }
}

// ── Per-Flag Settings Modal ──────────────────────────────────
var _currentExcludeBillTypes = [];

function renderFsBtTags() {
    var container = document.getElementById('fs-bt-tags-container');
    if (!container) return;
    if (_currentExcludeBillTypes.length === 0) {
        container.innerHTML = '<span style="color:var(--text-muted); font-size:0.8rem; font-style:italic;">No custom bill types excluded. (Pay Bill is excluded by default).</span>';
        return;
    }
    var html = '';
    _currentExcludeBillTypes.forEach(function(bt, idx) {
        html += '<span class="excl-tag" style="background:rgba(239,68,68,0.15); color:#f87171; border:1px solid rgba(239,68,68,0.3); padding:3px 8px; border-radius:14px; font-size:0.78rem; display:inline-flex; align-items:center; gap:5px; margin:2px 4px 2px 0;">' +
            _escHtml(bt) +
            '<button type="button" onclick="removeFsBtTag(' + idx + ')" style="background:none; border:none; color:inherit; cursor:pointer; font-weight:bold; font-size:0.85rem; padding:0 2px; line-height:1;">✕</button>' +
        '</span>';
    });
    container.innerHTML = html;
}

function addFsBtTag(name) {
    if (!name) return;
    var cleaned = name.trim();
    if (!cleaned) return;
    var upper = cleaned.toUpperCase();
    var exists = _currentExcludeBillTypes.some(function(x) { return x.toUpperCase() === upper; });
    if (!exists) {
        _currentExcludeBillTypes.push(cleaned);
        renderFsBtTags();
    }
}

function removeFsBtTag(idx) {
    if (idx >= 0 && idx < _currentExcludeBillTypes.length) {
        _currentExcludeBillTypes.splice(idx, 1);
        renderFsBtTags();
    }
}

function addCustomFsBtTag() {
    var inp = document.getElementById('fs-bt-custom-inp');
    if (inp && inp.value) {
        addFsBtTag(inp.value);
        inp.value = '';
    }
}

async function fsQuickAddParty() {
    var inp = document.getElementById('fs-new-party-inp');
    var statusEl = document.getElementById('fs-party-status');
    var badgeEl = document.getElementById('fs-excl-badge');
    if (!inp || !inp.value.trim()) return;
    var val = inp.value.trim();

    try {
        var res = await pywebview.api.append_party_exclusions([val], currentSettingsFlag);
        if (res && res.success) {
            inp.value = '';
            if (badgeEl && res.total_count) {
                badgeEl.textContent = res.total_count;
            }
            if (statusEl) {
                statusEl.textContent = '✓ Added "' + val + '" to exclusion database! Total: ' + res.total_count;
                statusEl.style.display = 'block';
                statusEl.style.color = 'var(--success)';
                setTimeout(function() { if (statusEl) statusEl.style.display = 'none'; }, 4000);
            }
            showToast('Added "' + val + '" to exclusion database', 'success');
            if (typeof _exclKeywords !== 'undefined' && Array.isArray(_exclKeywords)) {
                if (_exclKeywords.indexOf(val) === -1) _exclKeywords.push(val);
                renderExclTags();
            }
        } else {
            showToast('Error: ' + (res ? res.error : 'Unknown error'), 'error');
        }
    } catch(e) {
        showToast('Failed to add party: ' + e, 'error');
    }
}

// ── Multi-Select Field State & Helpers ─────────────────────────
var _currentMultiSelects = {};

function renderFsMultiSelectTags(key) {
    var tagContainer = document.getElementById('fs-ms-tags-' + key);
    var badge = document.getElementById('fs-ms-badge-' + key);
    if (!tagContainer) return;
    var list = _currentMultiSelects[key] || [];
    if (badge) badge.textContent = list.length + ' selected';

    if (list.length === 0) {
        tagContainer.innerHTML = '<span style="font-size:0.75rem; color:var(--text-muted); padding:2px 6px; font-style:italic;">All included (no filter active)</span>';
        return;
    }

    var html = '';
    list.forEach(function(val) {
        html += '<span style="display:inline-flex; align-items:center; gap:4px; font-size:0.75rem; padding:2px 7px; border-radius:12px; background:rgba(59,130,246,0.15); border:1px solid rgba(59,130,246,0.3); color:var(--accent); font-weight:600;">' +
            _escHtml(val) +
            '<span style="cursor:pointer; margin-left:3px; font-weight:bold; color:var(--text-muted);" onclick="toggleFsMultiSelectOpt(\'' + key + '\', \'' + _escHtml(val) + '\', false)">&times;</span>' +
        '</span>';
    });
    tagContainer.innerHTML = html;
}

function toggleFsMultiSelectOpt(key, val, checked) {
    if (!_currentMultiSelects[key]) _currentMultiSelects[key] = [];
    var strVal = String(val);
    var idx = _currentMultiSelects[key].indexOf(strVal);
    if (checked && idx === -1) {
        _currentMultiSelects[key].push(strVal);
    } else if (!checked && idx !== -1) {
        _currentMultiSelects[key].splice(idx, 1);
    }
    var listEl = document.getElementById('fs-ms-list-' + key);
    if (listEl) {
        var cb = listEl.querySelector('input[type="checkbox"][value="' + strVal.replace(/"/g, '\\"') + '"]');
        if (cb) cb.checked = !!checked;
    }
    renderFsMultiSelectTags(key);
}

function filterFsMultiSelect(key) {
    var input = document.getElementById('fs-ms-search-' + key);
    var listEl = document.getElementById('fs-ms-list-' + key);
    if (!input || !listEl) return;
    var q = input.value.trim().toLowerCase();
    var items = listEl.querySelectorAll('.fs-ms-item');
    items.forEach(function(item) {
        var v = item.getAttribute('data-val') || '';
        var l = item.getAttribute('data-lbl') || '';
        if (!q || v.indexOf(q) !== -1 || l.indexOf(q) !== -1) {
            item.style.display = 'flex';
        } else {
            item.style.display = 'none';
        }
    });
}

function setAllFsMultiSelect(key, selectAll) {
    if (!selectAll) {
        _currentMultiSelects[key] = [];
        var listEl = document.getElementById('fs-ms-list-' + key);
        if (listEl) {
            var cbs = listEl.querySelectorAll('input[type="checkbox"]');
            cbs.forEach(function(cb) { cb.checked = false; });
        }
    }
    renderFsMultiSelectTags(key);
}

async function openFlagSettings(flagNum) {
    currentSettingsFlag = flagNum;
    document.getElementById('flag-settings-title').textContent = 'Flag ' + flagNum + ' Settings';

    try {
        var data = await pywebview.api.get_flag_settings(flagNum);
        currentSettingsFields = data.fields || [];

        var html = '';
        var lastSection = null;
        currentSettingsFields.forEach(function(field) {
            if (field.section && field.section !== lastSection) {
                lastSection = field.section;
                html += '<div style="margin: 18px 0 10px 0; padding-top: 10px; border-top: 1px solid var(--border-color); font-size: 0.85rem; font-weight: 700; color: var(--accent); display:flex; align-items:center; gap:6px;">🎛 ' + _escHtml(field.section) + '</div>';
            }
            html += '<div class="form-group">';
            html += '<label class="form-label">' + _escHtml(field.label) + '</label>';

            switch (field.type) {
                case 'slider':
                    html += '<div style="display:flex;align-items:center;gap:12px;">' +
                        '<input type="range" id="fs-' + field.key + '" min="' + field.min + '" max="' + field.max + '" step="' + field.step + '" value="' + field.value + '" oninput="document.getElementById(\'fs-' + field.key + '-val\').textContent=this.value" style="flex:1" />' +
                        '<span id="fs-' + field.key + '-val" style="min-width:40px;text-align:right;font-weight:600;color:var(--accent);">' + field.value + '</span>' +
                    '</div>';
                    break;
                case 'number':
                    html += '<input type="number" id="fs-' + field.key + '" value="' + field.value + '" min="' + (field.min || 0) + '" max="' + (field.max || 999999) + '" step="' + (field.step || 1) + '" />';
                    break;
                case 'select':
                    html += '<select id="fs-' + field.key + '" style="width:100%;">';
                    (field.options || []).forEach(function(opt) {
                        var selected = (opt.value == field.value) ? ' selected' : '';
                        html += '<option value="' + _escHtml(opt.value) + '"' + selected + '>' + _escHtml(opt.label) + '</option>';
                    });
                    html += '</select>';
                    break;
                case 'multi_select':
                    if (!_currentMultiSelects) _currentMultiSelects = {};
                    var curVals = [];
                    if (field.value) {
                        if (Array.isArray(field.value)) curVals = field.value.map(String);
                        else if (typeof field.value === 'string' && field.value.trim()) curVals = field.value.split(',').map(function(s){return s.trim();}).filter(Boolean);
                    }
                    _currentMultiSelects[field.key] = curVals;
                    var msOptions = field.options || [];

                    html += '<div style="background:rgba(255,255,255,0.02); border:1px solid var(--border-color); border-radius:8px; padding:12px; margin-top:4px;">' +
                        '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">' +
                            '<span style="font-size:0.78rem; color:var(--text-muted);">' +
                                'Select one or more (leave empty to include all):' +
                            '</span>' +
                            '<div style="display:flex; gap:6px;">' +
                                '<button type="button" class="btn btn-sm btn-secondary" onclick="setAllFsMultiSelect(\'' + field.key + '\', false)" style="padding:1px 6px; font-size:0.72rem;">Clear All</button>' +
                                '<span id="fs-ms-badge-' + field.key + '" class="badge" style="font-size:0.72rem; padding:2px 6px; background:var(--bg-tertiary); color:var(--accent);">' +
                                    curVals.length + ' selected' +
                                '</span>' +
                            '</div>' +
                        '</div>' +
                        '<div id="fs-ms-tags-' + field.key + '" style="min-height:28px; padding:4px; border:1px solid var(--border-color); border-radius:6px; background:var(--bg-card); margin-bottom:8px; display:flex; flex-wrap:wrap; gap:4px;"></div>' +
                        '<input type="text" id="fs-ms-search-' + field.key + '" placeholder="🔍 Search options..." oninput="filterFsMultiSelect(\'' + field.key + '\')" style="width:100%; font-size:0.8rem; padding:5px 8px; margin-bottom:6px; border-radius:4px; border:1px solid var(--border-color); background:var(--bg-card); color:var(--text-primary);" />' +
                        '<div id="fs-ms-list-' + field.key + '" style="max-height:140px; overflow-y:auto; border:1px solid var(--border-color); border-radius:6px; padding:6px; background:var(--bg-primary); display:flex; flex-direction:column; gap:2px;">';

                    msOptions.forEach(function(opt) {
                        var optValStr = String(opt.value);
                        var isChecked = curVals.indexOf(optValStr) !== -1;
                        html += '<label class="fs-ms-item" data-val="' + _escHtml(optValStr.toLowerCase()) + '" data-lbl="' + _escHtml(String(opt.label).toLowerCase()) + '" style="display:flex; align-items:center; gap:8px; font-size:0.8rem; padding:3px 6px; border-radius:4px; cursor:pointer; user-select:none; color:var(--text-primary);">' +
                            '<input type="checkbox" value="' + _escHtml(optValStr) + '" ' + (isChecked ? 'checked' : '') + ' onchange="toggleFsMultiSelectOpt(\'' + field.key + '\', \'' + _escHtml(optValStr) + '\', this.checked)" />' +
                            '<span>' + _escHtml(opt.label) + '</span>' +
                        '</label>';
                    });

                    html += '</div></div>';
                    break;
                case 'bill_type_tags':
                    _currentExcludeBillTypes = [];
                    if (field.value) {
                        if (Array.isArray(field.value)) {
                            _currentExcludeBillTypes = field.value.slice();
                        } else if (typeof field.value === 'string') {
                            _currentExcludeBillTypes = field.value.split(',').map(function(s){return s.trim();}).filter(Boolean);
                        }
                    }
                    html += '<div style="background:rgba(255,255,255,0.02); border:1px solid var(--border-color); border-radius:8px; padding:12px; margin-top:4px;">' +
                        '<div style="font-size:0.78rem; color:var(--text-muted); margin-bottom:8px;">' +
                            'Click suggestion chips to exclude, or type custom bill type below:' +
                        '</div>' +
                        '<div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px;">' +
                            ['Grant', 'MPTC 66', 'Works', 'Contingent', 'FVC', 'Medical', 'Scholarship', 'Loan', 'Refund'].map(function(chip) {
                                return '<button type="button" class="btn btn-sm" onclick="addFsBtTag(\'' + chip + '\')" style="padding:2px 8px; font-size:0.75rem; border-radius:12px; background:var(--bg-tertiary); border:1px solid var(--border-color); color:var(--text-secondary); cursor:pointer;">+ ' + chip + '</button>';
                            }).join('') +
                        '</div>' +
                        '<div id="fs-bt-tags-container" style="min-height:36px; padding:6px; border:1px solid var(--border-color); border-radius:6px; background:var(--bg-card); margin-bottom:10px;"></div>' +
                        '<div class="form-row" style="gap:8px;">' +
                            '<input type="text" id="fs-bt-custom-inp" placeholder="Type custom bill type (e.g. grant, mptc66)..." onkeydown="if(event.key===\'Enter\'){event.preventDefault();addCustomFsBtTag();}" style="flex:1; font-size:0.82rem;" />' +
                            '<button type="button" class="btn btn-secondary" onclick="addCustomFsBtTag()" style="min-width:65px; font-size:0.82rem;">+ Add</button>' +
                        '</div>' +
                        '<div style="font-size:0.74rem; color:var(--text-muted); margin-top:8px;">' +
                            'ℹ️ Note: Standard <strong>Pay Bill (वेतन बिल)</strong> is already excluded by default.' +
                        '</div>' +
                    '</div>';
                    break;
                default:
                    html += '<input type="text" id="fs-' + field.key + '" value="' + (field.value || '') + '" />';
            }
            html += '</div>';
        });

        // ── Party Exclusion Quick-Add Section in Settings Modal ──
        var exclCount = data.global_exclusion_count || 0;
        html += '<div class="settings-card" style="margin-top:16px; padding:14px; background:rgba(255,255,255,0.03); border:1px solid var(--border-color); border-radius:8px;">' +
            '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">' +
                '<span style="font-weight:600; font-size:0.85rem; display:flex; align-items:center; gap:6px;">' +
                    '🚫 Append to Party Exclusion List' +
                    '<span id="fs-excl-badge" class="excl-count-badge" style="font-size:0.75rem;">' + exclCount + '</span>' +
                '</span>' +
            '</div>' +
            '<p style="font-size:0.78rem; color:var(--text-muted); margin-bottom:10px; line-height:1.4;">' +
                'Add party names or keywords directly to the global database. Accounts matching these keywords will be excluded across all audit checks.' +
            '</p>' +
            '<div class="form-row" style="gap:8px;">' +
                '<input type="text" id="fs-new-party-inp" placeholder="Type party name or keyword to exclude..." onkeydown="if(event.key===\'Enter\'){event.preventDefault();fsQuickAddParty();}" style="flex:1; font-size:0.82rem;" />' +
                '<button type="button" class="btn btn-secondary" onclick="fsQuickAddParty()" style="min-width:70px; font-size:0.82rem;">+ Add</button>' +
            '</div>' +
            '<div id="fs-party-status" style="margin-top:8px; font-size:0.78rem; color:var(--success); display:none;"></div>' +
        '</div>';

        if (currentSettingsFields.length === 0) {
            html = '<p class="text-muted">No configurable settings for this flag.</p>';
        }

        document.getElementById('flag-settings-body').innerHTML = html;
        renderFsBtTags();
        currentSettingsFields.forEach(function(f) {
            if (f.type === 'multi_select') {
                renderFsMultiSelectTags(f.key);
            }
        });
        document.getElementById('flag-settings-modal').style.display = 'flex';
    } catch(e) {
        showToast('Failed to load settings: ' + e, 'error');
    }
}

function closeFlagSettings() {
    document.getElementById('flag-settings-modal').style.display = 'none';
}

async function saveFlagSettings() {
    var values = {};
    currentSettingsFields.forEach(function(field) {
        if (field.type === 'bill_type_tags') {
            values[field.key] = _currentExcludeBillTypes.join(', ');
            return;
        }
        if (field.type === 'multi_select') {
            values[field.key] = _currentMultiSelects[field.key] || [];
            return;
        }
        var el = document.getElementById('fs-' + field.key);
        if (el) {
            if (field.type === 'number' || field.type === 'slider') {
                var parsedVal = parseFloat(el.value);
                values[field.key] = isNaN(parsedVal) ? '' : parsedVal;
            } else {
                values[field.key] = el.value;
            }
        }
    });

    try {
        await pywebview.api.save_flag_settings(currentSettingsFlag, values);
        closeFlagSettings();
        if (typeof mergeResult !== 'undefined' && mergeResult && mergeResult.total_rows > 0) {
            showToast('Settings saved! Re-running analysis...', 'success');
            delete analysisResults[currentSettingsFlag];
            loadFlag(currentSettingsFlag);
        } else {
            showToast('Settings saved. (Note: No database loaded. Please select files and click Merge & Process to run checks.)', 'info');
        }
    } catch(e) {
        showToast('Failed to save: ' + e, 'error');
    }
}

// ── Active Audit Checks Manager Functions ────────────────────────────────────

var AUDIT_CHECK_GROUPS = [
    {
        name: "🏢 Vendor & Contingent Audits",
        checks: [
            { id: 1, name: "1. Single Acc, Multi Beneficiary", desc: "Single bank account credited to multiple distinct payee names" },
            { id: 2, name: "2. Single Acc, Multi Party Codes", desc: "Same bank account mapped across different party / vendor codes" },
            { id: 3, name: "3. Single Account-Multi Payments", desc: "Frequent multiple payment disbursements transferred to the same account" },
            { id: 4, name: "4. Duplicate Amount Across Bills", desc: "Identical gross payment amounts across vouchers (duplicate/split billing)" },
            { id: 5, name: "5. Multiple Bills in Same Account", desc: "Multiple sanctioned bills belonging to different bill types credited to same account" },
            { id: 6, name: "6. Splitting of Bills", desc: "Potential splitting of bills below statutory thresholds or tender limits on FVC bills" }
        ]
    },
    {
        name: "👥 Salary & Establishment Audits",
        checks: [
            { id: 7, name: "7. Multiple DPF/GPF Bills", desc: "Multiple provident fund advances/drawals for the same employee" },
            { id: 8, name: "8. TA Bill Anomalies", desc: "Multiple or overlapping traveling allowance claims & excessive mileage" },
            { id: 9, name: "9. Medical Bill Anomalies", desc: "Frequent or high-value medical reimbursement claims for same beneficiary" },
            { id: 10, name: "10. Pay Bills (Diff. Name)", desc: "Discrepancies & spelling variations in employee names across pay bills" },
            { id: 11, name: "11. Pay Bills (Multiple Payments)", desc: "Multiple salary disbursements to the same employee in a single month" },
            { id: 12, name: "12. High Value Pay Bills", desc: "Salary payments exceeding normal cadre ceilings or abnormal monthly surges" },
            { id: 13, name: "13. Pay Bills (Double Payments)", desc: "Exact duplicate salary amounts disbursed to same account under separate tokens" },
            { id: 14, name: "14. Pay Bill (Multi Party Code)", desc: "Salary credits routed through conflicting employee master codes" },
            { id: 15, name: "15. Pay Bill (Multi DDO)", desc: "Salary drawn simultaneously from multiple DDOs for same employee" }
        ]
    },
    {
        name: "📑 Multi-Voucher & Duplicate Payment Audits",
        checks: [
            { id: 16, name: "16. Same Payment in Different Vouchers", desc: "Matching payment amounts and accounts processed under different vouchers" },
            { id: 17, name: "17. Multi Vouchers (Same Beneficiaries)", desc: "Vouchers sharing exact same payee accounts & disbursement amounts" }
        ]
    },
    {
        name: "📊 VLC & Scheme Head Audits (VLC Linked)",
        checks: [
            { id: 18, name: "18. Detail Head (VLC - Higher Amount)", desc: "Disproportionately high expenditure under specific detail heads" },
            { id: 19, name: "19. Scheme Head (VLC - Higher Amount)", desc: "Excessive expenditure concentration or abnormal surges in scheme heads" },
            { id: 20, name: "20. Dynamic DDO Anomaly (Z-Score & IQR)", desc: "Statistical outlier detection exceeding 3 standard deviations or 1.5× IQR" }
        ]
    },
    {
        name: "⚖️ Forensic & Regulatory Audits (GFR Rules)",
        checks: [
            { id: 21, name: "21. March Rush Spending Spikes (GFR 290)", desc: "Abnormal expenditure surges in last week of March to avoid fund lapse" },
            { id: 22, name: "22. Ghost Employee Cross-Audit", desc: "Government employees receiving non-salary disbursements under other DDOs" },
            { id: 23, name: "23. Near-Duplicate Amount (Permutations)", desc: "Trailing zero 10x/100x inflation, prepended digits, and consecutive 4-digit permutations" }
        ]
    },
    {
        name: "📑 Advanced VLC Reconciliations",
        checks: [
            { id: 32, name: "32. FVC Labour & Wages Payments", desc: "FVC Labour/Wages (Detail Head 02 / Mazdoor narration) without proper sanction" },
            { id: 33, name: "33. MH 2245 Disaster Relief / Aapda", desc: "Major Head 2245 disaster relief scheme audit, detecting multi-DDO claims" },
            { id: 34, name: "34. VLC vs POL Amount Reconciliation", desc: "Reconciliation of treasury voucher amounts against POL bank disbursements" }
        ]
    }
];

function renderAuditChecksManager() {
    var container = document.getElementById('audit-checks-manager-container');
    var badge = document.getElementById('enabled-checks-count-badge');
    if (!container) return;
    
    if (typeof appSettings === 'undefined') appSettings = {};
    if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
    
    var totalChecks = 0;
    var totalActive = 0;
    var html = '';
    
    AUDIT_CHECK_GROUPS.forEach(function(group) {
        var groupActive = 0;
        var groupTotal = group.checks.length;
        totalChecks += groupTotal;
        
        var groupItemsHtml = group.checks.map(function(c) {
            var isEnabled;
            if (appSettings.enabled_checks && appSettings.enabled_checks[String(c.id)] !== undefined) {
                isEnabled = appSettings.enabled_checks[String(c.id)] !== false;
            } else {
                isEnabled = (c.id !== 21 && c.id !== 22 && String(c.id) !== '21' && String(c.id) !== '22');
            }
            if (isEnabled) {
                groupActive++;
                totalActive++;
            }
            return '<div style="background:var(--bg-card);border:1px solid var(--border-color);border-radius:6px;padding:9px 12px;display:flex;align-items:center;justify-content:space-between;gap:12px;transition:all 0.2s ease;' + (isEnabled ? '' : 'opacity:0.6;') + '">' +
                '<div style="min-width:0;flex:1;">' +
                    '<div style="font-size:0.82rem;font-weight:600;color:var(--text-primary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' +
                        _escHtml(c.name) +
                    '</div>' +
                    '<div style="font-size:0.72rem;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px;" title="' + _escHtml(c.desc) + '">' +
                        _escHtml(c.desc) +
                    '</div>' +
                '</div>' +
                '<label class="switch" style="display:inline-flex;align-items:center;cursor:pointer;user-select:none;flex-shrink:0;">' +
                    '<input type="checkbox" id="check-toggle-' + c.id + '" style="display:none;" onchange="toggleAuditCheckSetting(' + c.id + ', this.checked)" ' + (isEnabled ? 'checked' : '') + ' />' +
                    '<span class="switch-slider"></span>' +
                '</label>' +
            '</div>';
        }).join('');
        
        html += '<div style="background:var(--bg-secondary);border:1px solid var(--border-color);border-radius:8px;padding:12px 14px;">' +
            '<div style="font-weight:600;font-size:0.84rem;color:var(--text-primary);margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;">' +
                '<span>' + _escHtml(group.name) + '</span>' +
                '<span style="font-size:0.75rem;color:var(--text-muted);font-weight:500;">' + groupActive + '/' + groupTotal + ' Active</span>' +
            '</div>' +
            '<div style="display:grid;grid-template-columns:repeat(auto-fill, minmax(280px, 1fr));gap:8px;">' +
                groupItemsHtml +
            '</div>' +
        '</div>';
    });
    
    container.innerHTML = html;
    if (badge) {
        badge.textContent = totalActive + '/' + totalChecks + ' Active';
        badge.style.background = (totalActive === totalChecks) ? 'var(--primary)' : ((totalActive === 0) ? '#ef4444' : '#f59e0b');
    }
}

async function loadAuditChecksSettings() {
    if (window.pywebview && pywebview.api && pywebview.api.get_enabled_checks) {
        try {
            var statusMap = await pywebview.api.get_enabled_checks();
            if (statusMap && typeof statusMap === 'object' && !statusMap.error) {
                if (typeof appSettings === 'undefined') appSettings = {};
                if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
                for (var k in statusMap) {
                    appSettings.enabled_checks[String(k)] = Boolean(statusMap[k]);
                }
            }
        } catch(e) {
            console.error("Error loading enabled checks:", e);
        }
    }
    renderAuditChecksManager();
}

async function toggleAuditCheckSetting(flagNum, enabled) {
    if (typeof appSettings === 'undefined') appSettings = {};
    if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
    appSettings.enabled_checks[String(flagNum)] = Boolean(enabled);
    
    renderAuditChecksManager();
    
    if (window.pywebview && pywebview.api && pywebview.api.save_enabled_checks) {
        try {
            await pywebview.api.save_enabled_checks(appSettings.enabled_checks);
        } catch(e) {
            console.error("Error saving enabled checks:", e);
        }
    }
    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        try {
            await pywebview.api.save_settings({ enabled_checks: appSettings.enabled_checks });
        } catch(e) {}
    }
    
    if (typeof renderFlagItemsList === 'function') {
        renderFlagItemsList();
    }
    var checkName = (typeof FLAG_NAMES !== 'undefined' && FLAG_NAMES[flagNum]) ? FLAG_NAMES[flagNum] : ('Check ' + flagNum);
    showToast((enabled ? 'Enabled: ' : 'Disabled: ') + checkName, enabled ? 'success' : 'info');
}

async function setAllChecksStatus(enabled) {
    if (typeof appSettings === 'undefined') appSettings = {};
    if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
    
    AUDIT_CHECK_GROUPS.forEach(function(g) {
        g.checks.forEach(function(c) {
            appSettings.enabled_checks[String(c.id)] = Boolean(enabled);
        });
    });
    
    renderAuditChecksManager();
    
    if (window.pywebview && pywebview.api && pywebview.api.save_enabled_checks) {
        try {
            await pywebview.api.save_enabled_checks(appSettings.enabled_checks);
        } catch(e) {}
    }
    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        try {
            await pywebview.api.save_settings({ enabled_checks: appSettings.enabled_checks });
        } catch(e) {}
    }
    if (typeof renderFlagItemsList === 'function') {
        renderFlagItemsList();
    }
    showToast((enabled ? 'All checks enabled.' : 'All checks disabled.'), 'info');
}

async function resetChecksToDefault() {
    if (typeof appSettings === 'undefined') appSettings = {};
    if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
    
    AUDIT_CHECK_GROUPS.forEach(function(g) {
        g.checks.forEach(function(c) {
            var isDefOff = (c.id === 21 || c.id === 22 || String(c.id) === '21' || String(c.id) === '22');
            appSettings.enabled_checks[String(c.id)] = !isDefOff;
        });
    });
    
    renderAuditChecksManager();
    
    if (window.pywebview && pywebview.api && pywebview.api.save_enabled_checks) {
        try {
            await pywebview.api.save_enabled_checks(appSettings.enabled_checks);
        } catch(e) {}
    }
    if (window.pywebview && pywebview.api && pywebview.api.save_settings) {
        try {
            await pywebview.api.save_settings({ enabled_checks: appSettings.enabled_checks });
        } catch(e) {}
    }
    if (typeof renderFlagItemsList === 'function') {
        renderFlagItemsList();
    }
    showToast('Reset checks to default settings (Flags 21 & 22 OFF).', 'info');
}

// Auto-initialize settings UI if panel-settings exists
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initSettings);
} else {
    initSettings();
}


