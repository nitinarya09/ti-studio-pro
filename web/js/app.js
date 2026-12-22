/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Router & Navigation
   Panel switching, theme toggle, global state, initialization
   ═══════════════════════════════════════════════════════════════ */

// ── Global State ─────────────────────────────────────────────
var currentPanel = 'home';
var appSettings = {};
var selectedFiles = [];
var mergeResult = null;
var currentFlag = null;
var analysisResults = {};
var currentTreasuryName = '';
var sidebarCollapsed = false;

var selectedPayrollFiles = [];
var payrollMergeResult = null;
window.isDevMode = false;

function getExportMaskSensitive() {
    return Boolean(typeof appSettings !== 'undefined' && appSettings && appSettings.mask_sensitive_export);
}

function syncExportMaskCheckboxes(val) {
    var checked = Boolean(val);
    document.querySelectorAll('.mask-sensitive-export-checkbox').forEach(function(cb) {
        if (cb.checked !== checked) cb.checked = checked;
    });
}

function setExportMaskSensitive(enabled, silent) {
    var flag = Boolean(enabled);
    if (typeof appSettings !== 'object' || !appSettings) appSettings = {};
    appSettings.mask_sensitive_export = flag;
    syncExportMaskCheckboxes(flag);
    if (window.pywebview && pywebview.api && typeof pywebview.api.save_settings === 'function') {
        try {
            pywebview.api.save_settings({ mask_sensitive_export: flag });
        } catch (e) {}
    }
    if (!silent && typeof showToast === 'function') {
        showToast(
            flag
                ? 'Export masking ON: Account & Aadhaar numbers will be masked on export.'
                : 'Export masking OFF: Raw Account numbers will be exported.',
            'info'
        );
    }
}

function renderExportMaskToggleHtml(variant, extraClass) {
    var checkedAttr = getExportMaskSensitive() ? ' checked' : '';
    var titleAttr = 'title="Mask first 2 and last 2 digits of Bank Account Numbers (XX45890012XX) and Aadhaar Numbers in exported files (Default: OFF)"';
    if (variant === 'dropdown') {
        return '<label class="export-mask-toggle-row ' + (extraClass || '') + '" onclick="event.stopPropagation();" ' + titleAttr + '>' +
            '<span>🛡️ Mask Account / Aadhaar (Default: OFF)</span>' +
            '<input type="checkbox" class="mask-sensitive-export-checkbox" onchange="setExportMaskSensitive(this.checked)"' + checkedAttr + ' />' +
        '</label>';
    }
    if (variant === 'modal') {
        return '<div class="export-mask-modal-box ' + (extraClass || '') + '">' +
            '<input type="checkbox" class="mask-sensitive-export-checkbox" onchange="setExportMaskSensitive(this.checked)" style="cursor:pointer;width:16px;height:16px;accent-color:var(--accent);" ' + checkedAttr + ' />' +
            '<label onclick="var c=this.previousElementSibling;c.checked=!c.checked;setExportMaskSensitive(c.checked);" style="cursor:pointer;font-size:0.83rem;color:var(--text-primary);margin:0;user-select:none;">' +
                '<span>🛡️ Mask sensitive data (Account Number &amp; Aadhaar) — Default: OFF</span>' +
                '<span style="display:block;font-size:0.74rem;color:var(--text-muted);">Off by default. Enable to mask the first 2 and last 2 digits (e.g. XX45890012XX) in exported files only.</span>' +
            '</label>' +
        '</div>';
    }
    return '<label class="export-mask-pill ' + (extraClass || '') + '" onclick="event.stopPropagation();" ' + titleAttr + '>' +
        '<input type="checkbox" class="mask-sensitive-export-checkbox" onchange="setExportMaskSensitive(this.checked)"' + checkedAttr + ' />' +
        '<span>🛡️ Mask A/c (Default: OFF)</span>' +
    '</label>';
}

window.getExportMaskSensitive = getExportMaskSensitive;
window.setExportMaskSensitive = setExportMaskSensitive;
window.syncExportMaskCheckboxes = syncExportMaskCheckboxes;
window.renderExportMaskToggleHtml = renderExportMaskToggleHtml;

// ── Theme registry ───────────────────────────────────────────
// Every theme declares a base class (theme-dark/theme-light) plus an optional
// variant class. Light-only CSS rules therefore cover all light variants.
var THEME_ORDER = ['Dark', 'Midnight', 'Nord', 'Light', 'Paper', 'Contrast', 'System'];

var THEME_DEFS = {
    Dark: {
        label: 'Obsidian Dark', mode: 'Dark', base: 'theme-dark', cls: 'theme-dark',
        swatch: { bg: '#09090b', side: '#09090b', card: '#18181b', accent: '#3b82f6' }
    },
    Midnight: {
        label: 'Midnight Blue', mode: 'Dark', base: 'theme-dark', cls: 'theme-midnight',
        swatch: { bg: '#070b14', side: '#060a11', card: '#0f172a', accent: '#38bdf8' }
    },
    Nord: {
        label: 'Nordic Slate', mode: 'Dark', base: 'theme-dark', cls: 'theme-nord',
        swatch: { bg: '#2e3440', side: '#2b303b', card: '#3b4252', accent: '#88c0d0' }
    },
    Light: {
        label: 'Daylight', mode: 'Light', base: 'theme-light', cls: 'theme-light',
        swatch: { bg: '#f8fafc', side: '#ffffff', card: '#ffffff', accent: '#2563eb' }
    },
    Paper: {
        label: 'Warm Paper', mode: 'Light', base: 'theme-light', cls: 'theme-paper',
        swatch: { bg: '#f3ebd9', side: '#efe4cc', card: '#fffaf0', accent: '#a3531b' }
    },
    Contrast: {
        label: 'High Contrast', mode: 'Dark', base: 'theme-dark', cls: 'theme-contrast',
        swatch: { bg: '#000000', side: '#000000', card: '#0d0d0d', accent: '#ffd400' }
    },
    System: {
        label: 'System (Auto)', mode: 'Auto', base: 'theme-dark', cls: 'theme-dark',
        system: true, swatch: { bg: '#f8fafc', side: '#ffffff', card: '#0f172a', accent: '#2563eb' }
    }
};

var _systemThemeMedia = null;

function normalizeThemeId(value) {
    if (value === undefined || value === null || value === '') return 'Dark';
    var key = String(value).trim().toLowerCase();
    var aliases = {
        'dark': 'Dark', 'obsidian': 'Dark', 'obsidian dark': 'Dark',
        'midnight': 'Midnight', 'midnight blue': 'Midnight', 'navy': 'Midnight',
        'nord': 'Nord', 'nordic': 'Nord', 'nordic slate': 'Nord', 'nordic slate dark': 'Nord',
        'light': 'Light', 'daylight': 'Light', 'day': 'Light',
        'paper': 'Paper', 'warm paper': 'Paper', 'sepia': 'Paper',
        'contrast': 'Contrast', 'high contrast': 'Contrast', 'high-contrast': 'Contrast',
        'system': 'System', 'system (auto)': 'System', 'auto': 'System'
    };
    if (aliases[key]) return aliases[key];
    for (var i = 0; i < THEME_ORDER.length; i++) {
        if (THEME_ORDER[i].toLowerCase() === key) return THEME_ORDER[i];
    }
    return 'Dark';
}

function resolveThemeId(value) {
    var id = normalizeThemeId(value);
    if (id === 'System') {
        var prefersDark = true;
        try {
            if (window.matchMedia) {
                prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
            }
        } catch (e) {}
        return prefersDark ? 'Dark' : 'Light';
    }
    return id;
}

function updateThemePicker(selected) {
    var active = normalizeThemeId(selected || (typeof appSettings !== 'undefined' ? appSettings.theme : 'Dark'));
    var buttons = document.querySelectorAll('.theme-card[data-theme]');
    for (var i = 0; i < buttons.length; i++) {
        var on = buttons[i].getAttribute('data-theme') === active;
        buttons[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    }
}

function _refreshThemeViews() {
    // Rebuild Chart.js dashboard charts so their CSS-variable colours match.
    try {
        if (document.getElementById('chart-bar') && typeof renderDashboard === 'function') {
            renderDashboard();
        }
    } catch (e) {}
    // The analytics modal draws on canvas; repaint it if it is open.
    try {
        var am = document.getElementById('analyticsModal');
        if (am && am.style.display === 'flex' && typeof renderAnalytics === 'function' &&
                typeof cachedAnalyticsData !== 'undefined' && cachedAnalyticsData) {
            renderAnalytics(cachedAnalyticsData);
        }
    } catch (e) {}
}

function applyTheme(value) {
    var selected = normalizeThemeId(value);
    var resolved = resolveThemeId(selected);
    var def = THEME_DEFS[resolved] || THEME_DEFS.Dark;
    var body = document.body;
    body.classList.remove('theme-dark', 'theme-light', 'theme-midnight', 'theme-nord', 'theme-paper', 'theme-contrast');
    body.classList.add(def.base);
    if (def.cls && def.cls !== def.base) body.classList.add(def.cls);
    body.setAttribute('data-theme', resolved);
    updateThemePicker(selected);
    _refreshThemeViews();
    return resolved;
}

function initSystemThemeWatcher() {
    if (!window.matchMedia) return;
    try {
        _systemThemeMedia = window.matchMedia('(prefers-color-scheme: dark)');
        var handler = function() {
            if (normalizeThemeId(appSettings.theme) === 'System') applyTheme('System');
        };
        if (_systemThemeMedia.addEventListener) _systemThemeMedia.addEventListener('change', handler);
        else if (_systemThemeMedia.addListener) _systemThemeMedia.addListener(handler);
    } catch (e) {}
}

initSystemThemeWatcher();

// ── Sidebar & Workspace Status ───────────────────────────────
function toggleSidebar(e) {
    if (e) e.stopPropagation();
    var sidebar = document.getElementById('sidebar');
    var toggleBtn = document.querySelector('#sidebar-toggle .toggle-icon');
    
    sidebarCollapsed = !sidebarCollapsed;
    
    if (sidebarCollapsed) {
        sidebar.classList.add('collapsed');
        if (toggleBtn) toggleBtn.textContent = '▶';
    } else {
        sidebar.classList.remove('collapsed');
        if (toggleBtn) toggleBtn.textContent = '◀';
    }
    window.dispatchEvent(new Event('resize'));
}

function openTreasuryModal() {
    var modal = document.getElementById('treasury-modal');
    if (modal) {
        modal.style.display = 'flex';
        var tInput = document.getElementById('treasury-input');
        if (tInput) {
            tInput.value = currentTreasuryName || '';
            tInput.focus();
            if (tInput.select) tInput.select();
        }
    }
}

function updateWorkspaceStatus() {
    var statusPill = document.getElementById('workspace-status-pill');
    if (statusPill) {
        if (currentTreasuryName) {
            statusPill.textContent = '🏛️ ' + currentTreasuryName;
            statusPill.style.color = '#3b82f6';
            statusPill.style.background = 'rgba(59, 130, 246, 0.1)';
            statusPill.style.borderColor = 'rgba(59, 130, 246, 0.2)';
            statusPill.title = 'Active Treasury: ' + currentTreasuryName + ' (Click to Switch)';
        } else {
            statusPill.textContent = 'Ready';
            statusPill.style.color = 'var(--success)';
            statusPill.style.background = 'rgba(16, 185, 129, 0.1)';
            statusPill.style.borderColor = 'rgba(16, 185, 129, 0.2)';
            statusPill.title = 'Click to Select Treasury Workspace';
        }
    }

    // Synchronize Checks Sidebar Treasury Pill & Username (Active Treasury at bottom of sidebar)
    var flagPill = document.getElementById('flag-sidebar-treasury-pill');
    if (flagPill) {
        var flagName = flagPill.querySelector('.flag-treasury-name');
        if (currentTreasuryName) {
            flagPill.style.display = 'inline-flex';
            if (flagName) flagName.textContent = currentTreasuryName;
            flagPill.title = 'Active Treasury: ' + currentTreasuryName + ' (Click to Switch)';
        } else {
            if (flagName) flagName.textContent = 'Ready';
            flagPill.title = 'Click to Select Treasury Workspace';
        }
    }
    var flagUser = document.getElementById('flag-sidebar-username');
    if (flagUser) {
        var u = (window.appSettings && window.appSettings.username) || 'Auditor';
        flagUser.textContent = u;
    }

    var topTitle = document.getElementById('topbar-title');
    if (topTitle && (activeTab === 'analyser' || !activeTab)) {
        topTitle.textContent = 'POL Analyser';
    }
}

// ── Called by Python on Load ─────────────────────────────────
function onSettingsLoaded(settings) {
    appSettings = settings || {};
    currentTreasuryName = ''; // Always start with blank treasury name on launch
    updateWorkspaceStatus();
    var uname = appSettings.username || '';
    var el = document.getElementById('sidebar-username');
    if (el) el.textContent = uname || 'Auditor';
    appSettings.theme = normalizeThemeId(appSettings.theme);
    applyTheme(appSettings.theme);
    appSettings.mask_sensitive_export = Boolean(appSettings.mask_sensitive_export);
    syncExportMaskCheckboxes(appSettings.mask_sensitive_export);

    // Always trigger auditor verification modal on every startup with blank input
    var modal = document.getElementById('username-modal');
    if (modal) {
        var input = document.getElementById('username-input');
        if (input) {
            input.value = '';
            input.style.border = '';
            input.placeholder = 'Enter your name';
        }
        modal.style.display = 'flex';
    }

    // Initialize auto-updater
    if (typeof initUpdater === 'function') {
        initUpdater();
    }

    // Sync enabled checks from backend
    if (window.pywebview && pywebview.api && pywebview.api.get_enabled_checks) {
        pywebview.api.get_enabled_checks().then(function(checks) {
            if (checks && typeof checks === 'object' && !checks.error) {
                if (!appSettings.enabled_checks) appSettings.enabled_checks = {};
                for (var k in checks) {
                    appSettings.enabled_checks[String(k)] = Boolean(checks[k]);
                }
                if (typeof renderFlagItemsList === 'function') {
                    renderFlagItemsList();
                }
            }
        }).catch(function() {});
    }
}

// ── Username Submission ──────────────────────────────────────
async function submitUsername() {
    var input = document.getElementById('username-input');
    var name = (input.value || '').trim();
    if (!name) {
        if (input) {
            input.style.border = '1.5px solid var(--danger)';
            input.placeholder = 'Username is required!';
        }
        return;
    }
    try {
        var res = await pywebview.api.save_username(name);
        if (res && res.username) {
            appSettings.username = res.username;
            appSettings.downloader_folder = res.downloader_folder;
            if (res.storage_root) {
                appSettings.storage_root = res.storage_root;
            }
            currentTreasuryName = ''; // Reset treasury name so prompt appears for POL Analyser
            updateWorkspaceStatus();
            var el = document.getElementById('sidebar-username');
            if (el) el.textContent = res.username;
            
            // Update settings UI if open
            var folderEl = document.getElementById('setting-folder');
            if (folderEl) folderEl.value = appSettings.storage_root || res.storage_root || res.downloader_folder;
            
            document.getElementById('username-modal').style.display = 'none';
            showToast('Workspace verified: ' + res.username, 'success');
        } else {
            showToast('Verification failed' + (res && res.error ? ': ' + res.error : ''), 'error');
        }
    } catch(e) {
        showToast('Error verifying: ' + e, 'error');
    }
}

// ── Layout Mode Toggle (sidebar vs topbar) ───────────────────
function setLayoutMode(mode, title) {
    var container = document.getElementById('app-container');
    var sidebar = document.getElementById('sidebar');
    var topbar = document.getElementById('topbar');
    var topTitle = document.getElementById('topbar-title');
    var resetBtn = document.getElementById('reset-btn');
    var payrollResetBtn = document.getElementById('payroll-reset-btn');

    if (mode === 'fullscreen') {
        sidebar.style.display = 'none';
        topbar.style.display = 'flex';
        container.classList.add('fullscreen');
        if (topTitle && title) {
            topTitle.textContent = (title === 'POL Analyser' && currentTreasuryName) ? 'POL Analyser — ' + currentTreasuryName : title;
        }
        if (title === 'POL Analyser') {
            if (resetBtn) resetBtn.style.display = 'inline-flex';
            if (payrollResetBtn) payrollResetBtn.style.display = 'none';
        } else if (title === 'PayRoll Analyser') {
            if (resetBtn) resetBtn.style.display = 'none';
            if (payrollResetBtn) payrollResetBtn.style.display = 'inline-flex';
        } else {
            if (resetBtn) resetBtn.style.display = 'none';
            if (payrollResetBtn) payrollResetBtn.style.display = 'none';
        }
    } else {
        sidebar.style.display = '';
        topbar.style.display = 'none';
        container.classList.remove('fullscreen');
        if (resetBtn) resetBtn.style.display = 'none';
        if (payrollResetBtn) payrollResetBtn.style.display = 'none';
    }
    if (typeof renderTabs === 'function') renderTabs();
}

// ── Panel Navigation ─────────────────────────────────────────
function navigate(panelName) {
    // Hide treasury modal if switching away from analyser
    var tModal = document.getElementById('treasury-modal');
    if (tModal && panelName !== 'analyser') {
        tModal.style.display = 'none';
    }

    if (panelName === 'analyser' && !currentTreasuryName) {
        var modal = document.getElementById('treasury-modal');
        if (modal) {
            modal.style.display = 'flex';
            var tInput = document.getElementById('treasury-input');
            if (tInput) {
                tInput.value = '';
                tInput.focus();
            }
        }
        return;
    }

    // Guard downloader panels in non-developer mode
    if (!window.isDevMode && ['downloader', 'payroll_downloader', 'voucher_downloader', 'epay_downloader'].indexOf(panelName) !== -1) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }

    document.querySelectorAll('.panel').forEach(function(p) { p.classList.remove('active'); });
    document.querySelectorAll('.nav-btn').forEach(function(b) { b.classList.remove('active'); });

    // Ensure redundant appTabs stay hidden
    var _appTabs = document.getElementById('app-tabs');
    var _closeBtn = document.getElementById('close-btn');
    if (_appTabs) _appTabs.style.display = 'none';
    if (_closeBtn) _closeBtn.style.display = window.isWebMode ? 'none' : '';

    var targetPanel;
    switch (panelName) {
        case 'home':
            setLayoutMode('sidebar');
            targetPanel = 'panel-home';
            document.getElementById('nav-home').classList.add('active');
            break;
        case 'analyser':
            setLayoutMode('fullscreen', 'POL Analyser');
            targetPanel = mergeResult ? 'panel-analyser-flags' : 'panel-analyser-files';
            break;
        case 'payroll':
            setLayoutMode('fullscreen', 'PayRoll Analyser');
            targetPanel = payrollMergeResult ? 'panel-payroll-preview' : 'panel-payroll-files';
            var navPayroll = document.getElementById('nav-payroll');
            if (navPayroll) navPayroll.classList.add('active');
            break;
        case 'cross-recon':
            setLayoutMode('fullscreen', 'POL ⇄ PayBill Cross-Reconciliation');
            targetPanel = 'panel-cross-recon';
            var navCross = document.getElementById('nav-cross-recon');
            if (navCross) navCross.classList.add('active');
            if (typeof initCrossReconView === 'function') initCrossReconView();
            break;
        case 'downloader':
            setLayoutMode('fullscreen', 'POL Downloader');
            targetPanel = 'panel-downloader';
            var navDl = document.getElementById('nav-downloader');
            if (navDl) navDl.classList.add('active');
            break;
        case 'payroll_downloader':
            setLayoutMode('fullscreen', 'Payroll Downloader');
            targetPanel = 'panel-payroll-downloader';
            var navPld = document.getElementById('nav-payroll-downloader');
            if (navPld) navPld.classList.add('active');
            if (typeof initPayrollDownloader === 'function') initPayrollDownloader();
            break;
        case 'voucher_downloader':
            setLayoutMode('fullscreen', 'POL Analyser');
            targetPanel = 'panel-voucher-downloader';
            refreshVoudIframeConfig();
            break;
        case 'epay_downloader':
            setLayoutMode('fullscreen', 'POL Analyser');
            targetPanel = 'panel-epay-downloader';
            break;
        case 'epay_analyser':
            setLayoutMode('fullscreen', 'POL Analyser');
            targetPanel = 'panel-epay-analyser';
            break;
        case 'settings':
            setLayoutMode('sidebar');
            targetPanel = 'panel-settings';
            document.getElementById('nav-settings').classList.add('active');
            if (typeof initSettings === 'function') {
                initSettings();
            }
            break;
        default:
            setLayoutMode('sidebar');
            targetPanel = 'panel-home';
    }
    var el = document.getElementById(targetPanel);
    if (el) el.classList.add('active');
    currentPanel = panelName;

    // Sync Stepper
    if (['analyser', 'voucher_downloader', 'epay_downloader', 'epay_analyser'].indexOf(panelName) !== -1) {
        if (panelName === 'analyser') {
            var step = mergeResult ? 'flags' : 'files';
            updateStepper(step);
        } else if (panelName === 'epay_downloader') {
            updateStepper('epay_status');
        } else if (panelName === 'epay_analyser') {
            updateStepper('epay_analysis');
        } else if (panelName === 'voucher_downloader') {
            updateStepper('voucher_download');
        }
        var pStepper = document.getElementById('payroll-stepper');
        if (pStepper) pStepper.style.display = 'none';
    } else if (panelName === 'payroll') {
        var stepper = document.getElementById('analyser-stepper');
        if (stepper) stepper.style.display = 'none';
        var pStepper = document.getElementById('payroll-stepper');
        if (pStepper) pStepper.style.display = 'flex';
        var step = payrollMergeResult ? 'preview' : 'files';
        updatePayrollStepper(step);
        var saveBtn = document.getElementById('payroll-save-session-btn');
        var restoreBtn = document.getElementById('payroll-restore-session-btn');
        if (saveBtn) saveBtn.style.display = (step === 'preview' || step === 'analysis') ? 'inline-flex' : 'none';
        if (restoreBtn) restoreBtn.style.display = 'inline-flex';
    } else {
        var stepper = document.getElementById('analyser-stepper');
        if (stepper) stepper.style.display = 'none';
        var pStepper = document.getElementById('payroll-stepper');
        if (pStepper) pStepper.style.display = 'none';
        var saveBtn = document.getElementById('payroll-save-session-btn');
        var restoreBtn = document.getElementById('payroll-restore-session-btn');
        if (saveBtn) saveBtn.style.display = 'none';
        if (restoreBtn) restoreBtn.style.display = 'none';
    }

    // Save to settings
    if (window.pywebview && pywebview.api) {
        pywebview.api.save_session_state({ "last_active_tab": panelName });
    }

    // Ensure authenticated session controls are synced on every view transition
    if (typeof window.injectUserHeader === 'function') {
        window.injectUserHeader(window.currentUserProfile);
    }
}

function updateStepper(step) {
    var stepper = document.getElementById('analyser-stepper');
    if (!stepper) return;
    
    stepper.style.display = 'flex';
    
    var steps = ['files', 'preview', 'flags', 'epay_status', 'epay_analysis', 'voucher_download'];
    
    steps.forEach(function(s) {
        var cls = s === 'epay_status' ? 'epay-status' : (s === 'epay_analysis' ? 'epay-analysis' : (s === 'voucher_download' ? 'voucher-download' : s));
        var el = stepper.querySelector('.step-' + cls);
        if (el) {
            el.classList.remove('active', 'completed');
            if (steps.indexOf(s) < steps.indexOf(step)) {
                el.classList.add('completed');
            } else if (s === step) {
                el.classList.add('active');
            }
        }
    });
}

function navigateAnalyser(step) {
    document.querySelectorAll('.panel').forEach(function(p) { p.classList.remove('active'); });
    setLayoutMode('fullscreen', 'POL Analyser');
    var el = document.getElementById('panel-analyser-' + step);
    if (el) el.classList.add('active');
    updateStepper(step);
    if (step === 'preview' && typeof checkAndAutoLoadPreview === 'function') {
        checkAndAutoLoadPreview();
    }
    if (step === 'flags') {
        updateWorkspaceStatus();
    }
}

function navigatePayroll(step) {
    document.querySelectorAll('.panel').forEach(function(p) { p.classList.remove('active'); });
    setLayoutMode('fullscreen', 'PayRoll Analyser');
    var el = document.getElementById('panel-payroll-' + step);
    if (el) el.classList.add('active');
    updatePayrollStepper(step);

    var saveBtn = document.getElementById('payroll-save-session-btn');
    var restoreBtn = document.getElementById('payroll-restore-session-btn');
    if (saveBtn) saveBtn.style.display = (step === 'preview' || step === 'analysis') ? 'inline-flex' : 'none';
    if (restoreBtn) restoreBtn.style.display = 'inline-flex';

    if (step === 'analysis' && typeof initPayrollAnalysis === 'function') {
        initPayrollAnalysis();
    }
}

function updatePayrollStepper(step) {
    var stepper = document.getElementById('payroll-stepper');
    if (!stepper) return;
    
    stepper.style.display = 'flex';
    
    var steps = ['files', 'preview', 'analysis'];
    steps.forEach(function(s) {
        var classMap = {
            'files': '.step-payroll-files',
            'preview': '.step-payroll-preview',
            'analysis': '.step-payroll-analysis'
        };
        var stepEl = stepper.querySelector(classMap[s]);
        if (stepEl) {
            stepEl.classList.remove('active', 'completed');
            if (steps.indexOf(s) < steps.indexOf(step)) {
                stepEl.classList.add('completed');
            } else if (s === step) {
                stepEl.classList.add('active');
            }
        }
    });
}

async function resetPayrollAnalyser() {
    if (typeof showConfirmDialog === 'function') {
        const ok = await showConfirmDialog("Reset PayRoll Analyser", "Are you sure you want to reset the PayRoll Analyser? This will clear selected files and delete the database.", "Reset PayRoll", "#dc2626");
        if (!ok) return;
    } else {
        if (!confirm("Are you sure you want to reset the PayRoll Analyser? This will clear selected files and delete the database.")) {
            return;
        }
    }
    try {
        if (window.pywebview && pywebview.api) {
            await pywebview.api.reset_payroll_analyser();
        }
        selectedPayrollFiles = [];
        payrollMergeResult = null;
        renderPayrollFileList();
        
        // Keep reset button visible on payroll panel
        
        navigatePayroll('files');
        showToast('PayRoll Analyser reset completed', 'success');
    } catch (e) {
        showToast('Error resetting payroll: ' + e, 'error');
    }
}

// ── Export Menu Toggle ───────────────────────────────────────
function toggleExportMenu(event) {
    event.stopPropagation();
    var menu = document.getElementById('export-menu');
    if (menu.style.display === 'none' || !menu.style.display) {
        var rect = event.target.getBoundingClientRect();
        menu.style.top = (rect.bottom + 4) + 'px';
        menu.style.left = rect.left + 'px';
        menu.style.display = 'block';
    } else {
        menu.style.display = 'none';
    }
}

document.addEventListener('click', function(e) {
    var menu = document.getElementById('export-menu');
    if (menu && !e.target.closest('#export-menu') && !e.target.closest('.export-btn')) {
        menu.style.display = 'none';
    }
    var pmenu = document.getElementById('payroll-export-menu');
    if (pmenu && !e.target.closest('#payroll-export-menu') && !e.target.closest('.export-btn')) {
        pmenu.style.display = 'none';
    }
    var pcmenu = document.getElementById('payroll-check-export-menu');
    if (pcmenu && !e.target.closest('#payroll-check-export-menu') && !e.target.closest('.payroll-export-btn')) {
        pcmenu.style.display = 'none';
    }
});

// ── Initialization ─────────────────────────────────────────────
var _appInitialized = false;
window.addEventListener('pywebviewready', async function() {
    if (_appInitialized) return;
    _appInitialized = true;
    if (document.readyState === 'loading') {
        await new Promise(function(resolve) {
            document.addEventListener('DOMContentLoaded', resolve, { once: true });
        });
    }
    try {
        if (window.pywebview && pywebview.api && pywebview.api.get_hardware_profile) {
            window.systemHardwareProfile = await pywebview.api.get_hardware_profile();
            console.log("[HardwareProfile] Active profile:", window.systemHardwareProfile);
            if (typeof updateHardwareBadge === 'function') updateHardwareBadge();
        }
    } catch(e) {
        console.warn("[HardwareProfile] Init notice:", e);
    }
    if (typeof initHome === 'function') initHome();
    if (typeof initAnalyser === 'function') initAnalyser();
    if (typeof initPayroll === 'function') initPayroll();
    if (typeof initDownloader === 'function') initDownloader();
    if (typeof initSettings === 'function') initSettings();
    if (typeof window.injectUserHeader === 'function') {
        window.injectUserHeader(window.currentUserProfile);
    }
    // App launches as a fresh session cleanly on Home panel
});

// ── Tabs Management (Rely entirely on preexisting Stepper 1..6) ──────
var activeTab = 'analyser';
var openTabs = ['analyser'];

function renderTabs() {
    var container = document.getElementById('app-tabs');
    if (container) {
        container.innerHTML = '';
        container.style.display = 'none';
    }
}

function refreshVoudIframeConfig() {
    try {
        var iframe = document.getElementById('voud-iframe');
        if (iframe && iframe.contentWindow && typeof iframe.contentWindow.loadVoudConfig === 'function') {
            iframe.contentWindow.loadVoudConfig();
        }
    } catch (e) {}
}

function switchTab(tabName) {
    if (!window.isDevMode && ['epay_downloader', 'voucher_downloader'].indexOf(tabName) !== -1) {
        if (typeof openDevPinModal === 'function') openDevPinModal();
        return;
    }

    if (openTabs.indexOf(tabName) === -1) {
        openTabs.push(tabName);
    }
    activeTab = tabName;
    
    document.querySelectorAll('.panel').forEach(function(p) { p.classList.remove('active'); });
    
    var titleEl = document.getElementById('topbar-title');
    if (titleEl) titleEl.textContent = 'POL Analyser';
    
    var stepper = document.getElementById('analyser-stepper');
    if (stepper) stepper.style.display = 'flex';
    
    if (tabName === 'analyser') {
        var targetStep = 'files';
        if (mergeResult) {
            targetStep = 'flags';
        } else if (selectedFiles.length > 0) {
            targetStep = 'preview';
        }
        var el = document.getElementById('panel-analyser-' + targetStep);
        if (el) el.classList.add('active');
        updateStepper(targetStep);
    } else {
        var el;
        if (tabName === 'voucher_downloader') {
            el = document.getElementById('panel-voucher-downloader');
            if (typeof fillVchCredentials === 'function') {
                fillVchCredentials();
            }
            refreshVoudIframeConfig();
            updateStepper('voucher_download');
        } else if (tabName === 'epay_downloader') {
            el = document.getElementById('panel-epay-downloader');
            updateStepper('epay_status');
        } else if (tabName === 'epay_analyser') {
            el = document.getElementById('panel-epay-analyser');
            updateStepper('epay_analysis');
            var container = document.getElementById('epay-analyser-table-container');
            if (container && (!container.children.length || container.innerText.trim() === '')) {
                if (typeof startEpayAnalysis === 'function' && currentFlag) {
                    setTimeout(function() { startEpayAnalysis(); }, 50);
                }
            }
        }
        if (el) el.classList.add('active');
    }
    
    renderTabs();

    // Save to settings
    if (window.pywebview && pywebview.api) {
        pywebview.api.save_session_state({ "last_active_tab": tabName });
    }
}

function closeTab(tabName, event) {
    if (event) event.stopPropagation();
    
    var idx = openTabs.indexOf(tabName);
    if (idx !== -1) {
        openTabs.splice(idx, 1);
    }
    
    if (tabName === 'voucher_downloader') {
        if (typeof stopVchDownload === 'function') {
            stopVchDownload();
        }
    }
    if (tabName === 'epay_downloader') {
        if (typeof stopEpayDownload === 'function') {
            stopEpayDownload();
        }
    }
    
    if (activeTab === tabName) {
        activeTab = 'analyser';
    }
    
    switchTab(activeTab);
}

// ── Frontend Workspace Isolation Helper ───────────────────────
function clearActiveWorkspaceData() {
    selectedFiles = [];
    selectedVlcFile = null;
    mergeResult = null;
    currentFlag = null;
    analysisResults = {};
    
    // Clear Preview table
    var pBody = document.getElementById('preview-table-body');
    if (pBody) pBody.innerHTML = '';
    var pHeader = document.getElementById('preview-table-header');
    if (pHeader) pHeader.innerHTML = '';
    var pTotal = document.getElementById('preview-total-count');
    if (pTotal) pTotal.textContent = '0';
    var pFiltered = document.getElementById('preview-filtered-count');
    if (pFiltered) pFiltered.textContent = '0';
    var pTable = document.getElementById('preview-table-container');
    if (pTable) pTable.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-muted);">No database loaded. Please select and merge payment files in Step 1.</div>';
    
    // Retract selection dock if present
    if (typeof retractSelectionDockOnReset === 'function') {
        retractSelectionDockOnReset();
    }
    
    // Reset flags list and counters
    if (typeof renderFlagItemsList === 'function') {
        renderFlagItemsList();
    }
    
    // Reset step 1 file list
    if (typeof initAnalyserFiles === 'function') {
        initAnalyserFiles();
    }
}

async function resetAnalyser() {
    var confirmMsg = "Are you sure you want to close the active analysis workspace and return to Home? (Your merged treasury database is safely preserved on the server and can be reloaded anytime).";
    if (typeof showConfirmDialog === 'function') {
        const ok = await showConfirmDialog("Close Workspace", confirmMsg, "Close & Return Home", "#4f46e5");
        if (!ok) return;
    } else {
        if (!confirm(confirmMsg)) return;
    }
    
    showProgress('⏳ Closing active workspace...');
    try {
        var res = await pywebview.api.reset_analyser();
        hideProgress();
        if (res && res.error) {
            showToast('Reset failed: ' + res.error, 'error');
            return;
        }
        
        // Reset JS state and UI
        clearActiveWorkspaceData();
        
        // Reset Tabs
        openTabs = [];
        activeTab = '';
        
        // Reset JS state for Treasury
        currentTreasuryName = '';
        updateWorkspaceStatus();

        // Close and navigate back to Home
        navigate('home');
        showToast('Active workspace closed. Merged database is safely saved.', 'success');
    } catch(e) {
        hideProgress();
        showToast('Error closing workspace: ' + e, 'error');
    }
}

var pendingTreasuryName = '';

async function submitTreasuryName() {
    var input = document.getElementById('treasury-input');
    var name = input.value.trim();
    if (!name) {
        showToast('Please enter a valid Treasury Name', 'error');
        return;
    }
    
    // Validate folder name characters
    if (/[\/\\:\*\?"<>\|]/.test(name)) {
        showToast('Treasury Name contains invalid folder characters', 'error');
        return;
    }

    showProgress('⏳ Setting up treasury directory...');
    try {
        var res = await Promise.race([
            pywebview.api.set_treasury_name(name),
            new Promise(function(resolve) {
                setTimeout(function() { resolve({ status: 'success', warning: 'background_save' }); }, 8000);
            })
        ]);
        if (res && res.error) {
            hideProgress();
            showToast('Setup failed: ' + res.error, 'error');
            return;
        }
        if (typeof appSettings === 'undefined') appSettings = {};
        appSettings.current_treasury = name;
        if (res && res.storage_root) appSettings.storage_root = res.storage_root;
        if (res && res.path) appSettings.downloader_folder = res.path;
        var flT = document.getElementById('setting-folder');
        if (flT && (appSettings.storage_root || appSettings.downloader_folder)) {
            flT.value = appSettings.storage_root || appSettings.downloader_folder;
        }
        
        pendingTreasuryName = name;
        
        // Check if previous session exists for this user and treasury
        var sCheck = await Promise.race([
            pywebview.api.check_treasury_session(name),
            new Promise(function(resolve) {
                setTimeout(function() { resolve({ has_session: false }); }, 5000);
            })
        ]);
        hideProgress();
        
        var tModal = document.getElementById('treasury-modal');
        if (tModal) tModal.style.display = 'none';
        
        if (sCheck && sCheck.has_session) {
            var txtEl = document.getElementById('restore-session-text');
            var uName = sCheck.username || (appSettings && appSettings.username) || 'Auditor';
            if (txtEl) {
                txtEl.innerHTML = 'A previously saved session was found for Auditor <strong>' + uName + '</strong> on Treasury <strong>' + name + '</strong>' + (sCheck.last_updated ? ' (Saved: ' + sCheck.last_updated + ')' : '') + '.<br><br>Would you like to restore your saved session or start a new session?';
            }
            var rModal = document.getElementById('restore-session-modal');
            if (rModal) rModal.style.display = 'flex';
        } else {
            clearActiveWorkspaceData();
            var initRes = await pywebview.api.init_new_treasury_session(name);
            if (initRes && initRes.storage_root) appSettings.storage_root = initRes.storage_root;
            if (initRes && initRes.downloader_folder) appSettings.downloader_folder = initRes.downloader_folder;
            currentTreasuryName = name;
            updateWorkspaceStatus();
            refreshVoudIframeConfig();
            navigate('analyser');
            showToast('New workspace session initialized for ' + name, 'success');
        }
    } catch(e) {
        hideProgress();
        var tModalCatch = document.getElementById('treasury-modal');
        if (tModalCatch) tModalCatch.style.display = 'none';
        showToast('Error setting treasury: ' + e, 'error');
    }
}

function closeTreasuryModal() {
    var modal = document.getElementById('treasury-modal');
    if (modal) {
        modal.style.display = 'none';
    }
    var tInput = document.getElementById('treasury-input');
    if (tInput) {
        tInput.value = '';
    }
}

async function confirmRestoreSession() {
    var rModal = document.getElementById('restore-session-modal');
    if (rModal) rModal.style.display = 'none';
    
    showProgress('⏳ Restoring saved session (database & settings)...');
    try {
        var tName = pendingTreasuryName || currentTreasuryName;
        clearActiveWorkspaceData();
        var res = await pywebview.api.restore_treasury_session(tName);
        
        if (res && res.error) {
            showToast('Restore failed: ' + res.error, 'error');
            return;
        }
        if (typeof appSettings === 'undefined') appSettings = {};
        appSettings.current_treasury = tName;
        if (res && res.storage_root) appSettings.storage_root = res.storage_root;
        if (res && res.downloader_folder) appSettings.downloader_folder = res.downloader_folder;
        var flR = document.getElementById('setting-folder');
        if (flR && (appSettings.storage_root || appSettings.downloader_folder)) {
            flR.value = appSettings.storage_root || appSettings.downloader_folder;
        }
        refreshVoudIframeConfig();

        currentTreasuryName = tName;
        updateWorkspaceStatus();
        
        var sData = res.session || {};
        if (sData.last_selected_files && Array.isArray(sData.last_selected_files)) {
            selectedFiles = sData.last_selected_files;
            if (typeof renderFileList === 'function') renderFileList();
        }
        
        if (res.db_info && res.db_info.row_count > 0) {
            showProgress('⏳ Restoring database and preview data (1/3)...');
            var previewData = await pywebview.api.get_preview_data();
            var restoredRows = (previewData && (previewData.rows || previewData.preview)) || [];
            mergeResult = {
                total_rows: (previewData && previewData.total_rows) || res.db_info.row_count,
                columns: (previewData && previewData.columns) || res.db_info.columns,
                rows: restoredRows,
                preview: restoredRows,
                vlc_stats: (previewData && previewData.vlc_stats) || (res.db_info && res.db_info.vlc_stats) || null
            };
            if (typeof initPreviewTable === 'function') initPreviewTable(mergeResult);
            if (typeof preFetchBillTypes === 'function') preFetchBillTypes();
        } else {
            mergeResult = null;
            var pTable = document.getElementById('preview-table-container');
            if (pTable) pTable.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-muted);">No database loaded for Treasury ' + tName + '. Please go to Step 1 to merge files.</div>';
        }
        
        if (res.flags_data && typeof res.flags_data === 'object' && Object.keys(res.flags_data).length > 0) {
            showProgress('⏳ Restoring audit flags and session state (2/3)...');
            analysisResults = res.flags_data;
            if (typeof renderFlagItemsList === 'function') renderFlagItemsList();
        } else {
            analysisResults = {};
            if (typeof renderFlagItemsList === 'function') renderFlagItemsList();
        }
        
        // Reset tabs and ensure primary analyser tab is initialized
        openTabs = ['analyser'];
        activeTab = 'analyser';
        
        // Always navigate to POL Analyser workspace first
        navigate('analyser');
        
        if (mergeResult && mergeResult.total_rows > 0) {
            if (sData.last_active_flag) {
                showProgress('⏳ Loading active flag data (3/3)...');
                currentFlag = sData.last_active_flag;
                navigateAnalyser('flags');
                if (typeof loadFlag === 'function') {
                    await loadFlag(currentFlag);
                }
            } else {
                navigateAnalyser('preview');
            }
            showToast('Session restored successfully for Treasury ' + tName + ' (' + (mergeResult.total_rows || 0).toLocaleString() + ' records)!', 'success');
        } else if (selectedFiles.length > 0) {
            navigateAnalyser('files');
            showToast('Session restored for Treasury ' + tName + ' (' + selectedFiles.length + ' files). Click Merge & Process to build preview.', 'info');
        } else {
            navigateAnalyser('files');
            showToast('Session restored for Treasury ' + tName + '.', 'info');
        }

        // Restore secondary tab if applicable and allowed
        var savedTab = sData.last_active_tab || 'analyser';
        if (savedTab === 'epay_analyser') {
            switchTab('epay_analyser');
        } else if ((savedTab === 'epay_downloader' || savedTab === 'voucher_downloader') && window.isDevMode) {
            switchTab(savedTab);
        }
    } catch(e) {
        showToast('Error restoring session: ' + e, 'error');
    } finally {
        hideProgress();
    }
}

async function confirmNewSession() {
    var rModal = document.getElementById('restore-session-modal');
    if (rModal) rModal.style.display = 'none';
    
    showProgress('⏳ Initializing new session...');
    try {
        var tName = pendingTreasuryName || currentTreasuryName;
        clearActiveWorkspaceData();
        await pywebview.api.init_new_treasury_session(tName);
        hideProgress();
        
        currentTreasuryName = tName;
        updateWorkspaceStatus();
        
        if (typeof initAnalyserFiles === 'function') initAnalyserFiles();
        
        navigate('analyser');
        showToast('Started new session for Treasury ' + tName + '.', 'success');
    } catch(e) {
        hideProgress();
        showToast('Error starting new session: ' + e, 'error');
    }
}

// --- Duplicate Voucher Detection Handlers ---
function onDuplicateDetectionProgress(data) {
    if (typeof showProgress === 'function') {
        showProgress('Duplicate Voucher Detection: ' + (data.message || 'Processing...'));
    }
}

function onDuplicateDetectionComplete(result) {
    if (typeof hideProgress === 'function') hideProgress();
    if (!result) return;
    
    var matches = result.matches || [];
    var summary = result.summary || {};
    var reportPath = result.report_path || '';
    var primaryGroupsCount = summary.primary_groups_count || 0;
    
    if (matches.length > 0) {
        showToast('Duplicate Voucher Detection Complete: Identified ' + primaryGroupsCount + ' high-risk duplicate group(s).', 'warning');
        showAlertDialog('Duplicate Voucher Detection Completed',
            'Identified ' + primaryGroupsCount + ' high-risk duplicate group(s).\n\nAudit report generated at:\n' + reportPath);
    } else {
        showToast('Duplicate Voucher Detection Complete: No duplicate files detected across ' + (summary.scanned_groups || 0) + ' scanned group(s).', 'success');
        showAlertDialog('Duplicate Voucher Detection Completed',
            'No duplicate files detected across ' + (summary.scanned_groups || 0) + ' scanned voucher group(s).\n\nAudit report saved at:\n' + reportPath);
    }
}

function onDuplicateDetectionError(data) {
    if (typeof hideProgress === 'function') hideProgress();
    showToast('Duplicate Voucher Detection Error: ' + (data.message || 'An error occurred.'), 'error');
}

function closeApplication() {
    if (window.pywebview && pywebview.api) {
        pywebview.api.close_app();
    }
}

// ── Global Keyboard Shortcuts ────────────────────────────────────────────────
var _lastDevShortcutTime = 0;

function handleGlobalKeydown(e) {
    if (!e) return;

    var tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
    var isInput = (tag === 'input' || tag === 'textarea' || tag === 'select' || (e.target && e.target.isContentEditable));

    // Developer Mode: Ctrl + Shift + D (also supports Ctrl + Alt + D, Alt + Shift + D, or F2)
    var isDKey = (
        e.code === 'KeyD' ||
        e.key === 'D' ||
        e.key === 'd' ||
        (typeof e.key === 'string' && e.key.toLowerCase() === 'd') ||
        e.keyCode === 68 ||
        e.which === 68
    );
    var hasDevModifiers = (
        ((e.ctrlKey || e.metaKey) && e.shiftKey) ||
        ((e.ctrlKey || e.metaKey) && e.altKey) ||
        (e.altKey && e.shiftKey)
    );
    var isF2 = (!isInput && (e.key === 'F2' || e.code === 'F2' || e.keyCode === 113));

    if ((isDKey && hasDevModifiers) || isF2) {
        if (e.target && e.target.id === 'dev-pin-input') return;
        var now = Date.now();
        if (now - _lastDevShortcutTime < 350) return;
        _lastDevShortcutTime = now;
        e.preventDefault();
        e.stopPropagation();
        toggleDevModeShortcut();
        return;
    }

    // Dismiss modals & Inspector: Escape
    if (e.key === 'Escape' || e.key === 'Esc' || e.keyCode === 27) {
        var tModal = document.getElementById('treasury-modal');
        if (tModal && tModal.style.display !== 'none') {
            closeTreasuryModal();
            return;
        }
        var insp = document.getElementById('split-pane-inspector');
        if (insp && insp.classList.contains('open')) {
            if (typeof closeInspector === 'function') closeInspector();
            return;
        }
        var skModal = document.getElementById('skipped-modal');
        if (skModal && skModal.style.display !== 'none') {
            if (typeof closeSkippedModal === 'function') closeSkippedModal();
            else skModal.style.display = 'none';
            return;
        }
        var pInspModal = document.getElementById('payroll-inspector-modal');
        if (pInspModal && pInspModal.style.display !== 'none') {
            if (typeof closePayrollInspector === 'function') closePayrollInspector();
            else pInspModal.style.display = 'none';
            return;
        }
        var pSetModal = document.getElementById('payroll-flag-settings-modal');
        if (pSetModal && pSetModal.style.display !== 'none') {
            if (typeof closePayrollFlagSettings === 'function') closePayrollFlagSettings();
            else pSetModal.style.display = 'none';
            return;
        }
        var pSaveModal = document.getElementById('payroll-save-session-modal');
        if (pSaveModal && pSaveModal.style.display !== 'none') {
            if (typeof closePayrollSaveSessionModal === 'function') closePayrollSaveSessionModal();
            else pSaveModal.style.display = 'none';
            return;
        }
        var pRestModal = document.getElementById('payroll-restore-session-modal');
        if (pRestModal && pRestModal.style.display !== 'none') {
            if (typeof closePayrollRestoreSessionModal === 'function') closePayrollRestoreSessionModal();
            else pRestModal.style.display = 'none';
            return;
        }
        var scModal = document.getElementById('shortcuts-modal');
        if (scModal && scModal.style.display !== 'none') {
            closeShortcutsModal();
            return;
        }
        var pinModal = document.getElementById('dev-pin-modal');
        if (pinModal && pinModal.style.display !== 'none') {
            closeDevPinModal();
            return;
        }
        var activeModal = document.getElementById('dev-active-modal');
        if (activeModal && activeModal.style.display !== 'none') {
            closeDevActiveModal();
            return;
        }
        stopRunningTasksOnEsc();
    }

    // Theme Cycling: Ctrl + \ or F8
    if ((e.ctrlKey && (e.key === '\\' || e.code === 'Backslash')) || e.key === 'F8' || e.keyCode === 119) {
        e.preventDefault();
        cycleTheme();
    }

    // Shortcuts Cheatsheet: ? (Shift + /) or Ctrl + /
    if (!isInput && (e.key === '?' || (e.ctrlKey && e.key === '/'))) {
        e.preventDefault();
        toggleShortcutsModal();
    }

    // Split-Pane Inspector: Space (when not focused in an input)
    if (!isInput && (e.key === ' ' || e.code === 'Space' || e.keyCode === 32)) {
        e.preventDefault();
        if (typeof toggleInspector === 'function') {
            toggleInspector();
        }
    }
}

// Bind keyboard handlers only once on window (capture phase)
window.addEventListener('keydown', handleGlobalKeydown, true);

function toggleShortcutsModal() {
    var modal = document.getElementById('shortcuts-modal');
    if (!modal) return;
    modal.style.display = (modal.style.display === 'none' || !modal.style.display) ? 'flex' : 'none';
}

function openShortcutsModal() {
    var modal = document.getElementById('shortcuts-modal');
    if (modal) modal.style.display = 'flex';
}

function closeShortcutsModal() {
    var modal = document.getElementById('shortcuts-modal');
    if (modal) modal.style.display = 'none';
}

function cycleTheme() {
    var current = normalizeThemeId(appSettings.theme);
    var curIdx = THEME_ORDER.indexOf(current);
    if (curIdx === -1) curIdx = 0;
    var nextTheme = THEME_ORDER[(curIdx + 1) % THEME_ORDER.length];
    if (typeof changeTheme === 'function') {
        changeTheme(nextTheme);
    } else {
        appSettings.theme = nextTheme;
        applyTheme(nextTheme);
    }
    if (typeof showToast === 'function') {
        var def = THEME_DEFS[nextTheme] || { label: nextTheme };
        showToast('🎨 ' + def.label, 'info', 1600);
    }
}

async function stopRunningTasksOnEsc() {
    var overlay = document.getElementById('progress-overlay');
    var isOverlayVisible = overlay && overlay.style.display !== 'none' && overlay.style.display !== '';
    if (!isOverlayVisible) {
        return; // Avoid IPC storms if no task is actively running
    }
    
    var stopped = false;
    if (window.pywebview && pywebview.api) {
        var cancelPromises = [];
        var apiCalls = [
            'stop_duplicate_detection', 'stop_epay_analysis', 'stop_epay_download',
            'stop_voucher_download', 'stop_pol_download', 'cancel_merge', 'cancel_payroll_merge'
        ];
        for (var i = 0; i < apiCalls.length; i++) {
            var fnName = apiCalls[i];
            if (typeof pywebview.api[fnName] === 'function') {
                try {
                    cancelPromises.push(pywebview.api[fnName]());
                } catch(e) {}
            }
        }
        if (cancelPromises.length > 0) {
            try {
                await Promise.allSettled(cancelPromises);
                stopped = true;
            } catch(e) {}
        }
    }

    if (isOverlayVisible || stopped) {
        if (typeof hideProgress === 'function') hideProgress();
        if (typeof showToast === 'function') showToast('Execution Stopped by User', 'warning');
    }
}

// ── Developer Mode Controller (PIN: 1991) ────────────────────────────────────
function toggleDevModeShortcut() {
    if (window.isDevMode) {
        openDevActiveModal();
    } else {
        openDevPinModal();
    }
}

function openDevPinModal() {
    var modal = document.getElementById('dev-pin-modal');
    var input = document.getElementById('dev-pin-input');
    var error = document.getElementById('dev-pin-error');
    if (!modal) return;
    if (error) {
        error.textContent = '';
        error.style.opacity = '0';
    }
    if (input) {
        input.value = '';
        input.classList.remove('dev-pin-shake');
    }
    modal.style.display = 'flex';
    setTimeout(function() {
        if (input) input.focus();
    }, 100);
}

function closeDevPinModal() {
    var modal = document.getElementById('dev-pin-modal');
    if (modal) modal.style.display = 'none';
}

function verifyDevPin() {
    var input = document.getElementById('dev-pin-input');
    var error = document.getElementById('dev-pin-error');
    var val = input ? input.value.trim() : '';

    if (val === '1991') {
        window.isDevMode = true;
        document.body.classList.add('dev-mode-active');
        closeDevPinModal();
        updateDevModeUI();
        if (typeof showToast === 'function') {
            showToast('✨ Developer Mode Unlocked (Downloaders Enabled)', 'success');
        }
    } else {
        if (error) {
            error.textContent = '❌ Invalid PIN. Access Denied.';
            error.style.opacity = '1';
        }
        if (input) {
            input.value = '';
            input.classList.remove('dev-pin-shake');
            void input.offsetWidth; // Force reflow for animation replay
            input.classList.add('dev-pin-shake');
            input.focus();
        }
    }
}

function openDevActiveModal() {
    var modal = document.getElementById('dev-active-modal');
    if (modal) modal.style.display = 'flex';
}

function closeDevActiveModal() {
    var modal = document.getElementById('dev-active-modal');
    if (modal) modal.style.display = 'none';
}

function lockDevMode() {
    window.isDevMode = false;
    document.body.classList.remove('dev-mode-active');
    closeDevActiveModal();
    updateDevModeUI();

    // Close any downloader tabs
    ['voucher_downloader', 'epay_downloader'].forEach(function(t) {
        var idx = openTabs.indexOf(t);
        if (idx !== -1) openTabs.splice(idx, 1);
    });

    // If currently on standalone downloader panel or active tab was dev-only, redirect safely
    if (currentPanel === 'downloader' || currentPanel === 'payroll_downloader') {
        navigate('home');
    } else if (['voucher_downloader', 'epay_downloader'].indexOf(activeTab) !== -1) {
        activeTab = 'analyser';
        switchTab('analyser');
    }

    if (typeof renderTabs === 'function') renderTabs();

    if (typeof showToast === 'function') {
        showToast('🔒 Developer Mode Locked (Downloaders Hidden)', 'info');
    }
}

function updateDevModeUI() {
    // Update sidebar version labels
    var versionEls = document.querySelectorAll('.version, .sidebar-brand .badge');
    versionEls.forEach(function(el) {
        if (window.isDevMode) {
            el.title = '✨ Developer Mode Active';
            el.style.color = '#10b981';
            el.style.fontWeight = '700';
        } else {
            el.title = 'TI Studio v3.5.2 Pro';
            el.style.color = '';
            el.style.fontWeight = '';
        }
    });
}

window.voudPushLog = function(payload) {
    try {
        var ifr = document.getElementById('voud-iframe');
        if (ifr && ifr.contentWindow && typeof ifr.contentWindow.append_log === 'function') {
            var msg = (payload && typeof payload === 'object') ? (payload.message || '') : String(payload || '');
            var tag = (payload && typeof payload === 'object' && payload.tag) ? payload.tag : 'info';
            ifr.contentWindow.append_log(msg, tag);
        }
    } catch(e) {}
};

window.voudUpdateProgress = function(payload) {
    try {
        var ifr = document.getElementById('voud-iframe');
        if (ifr && ifr.contentWindow && typeof ifr.contentWindow.update_progress === 'function' && payload) {
            ifr.contentWindow.update_progress(payload.current || 0, payload.total || 0, payload.success || 0, payload.fail || 0);
        }
    } catch(e) {}
};

window.voudSetRunning = function(payload) {
    try {
        var ifr = document.getElementById('voud-iframe');
        if (ifr && ifr.contentWindow && typeof ifr.contentWindow.set_running_state === 'function') {
            var running = (payload && typeof payload === 'object') ? !!payload.running : !!payload;
            ifr.contentWindow.set_running_state(running);
        }
    } catch(e) {}
};

// Keyboard accessibility delegation for custom [role="button"] cards/rows & Escape modal close
document.addEventListener('keydown', function(e) {
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && e.target.getAttribute('role') === 'button') {
        if (e.target.tagName !== 'BUTTON' && e.target.tagName !== 'A' && e.target.tagName !== 'INPUT') {
            e.preventDefault();
            e.target.click();
        }
    } else if (e.key === 'Escape') {
        document.querySelectorAll('.modal-overlay').forEach(function(m) {
            if (m.style.display && m.style.display !== 'none' && m.id !== 'username-modal') {
                m.style.display = 'none';
            }
        });
    }
});

function attachIframeKeyListeners() {
    var ifr = document.getElementById('voud-iframe');
    if (ifr) {
        try {
            ifr.addEventListener('load', function() {
                try {
                    ifr.contentWindow.addEventListener('keydown', handleGlobalKeydown, true);
                    ifr.contentDocument.addEventListener('keydown', handleGlobalKeydown, true);
                } catch(e) {}
            });
            if (ifr.contentWindow && ifr.contentDocument) {
                try {
                    ifr.contentWindow.addEventListener('keydown', handleGlobalKeydown, true);
                    ifr.contentDocument.addEventListener('keydown', handleGlobalKeydown, true);
                } catch(e) {}
            }
        } catch(e) {}
    }
}

// Ensure key listeners and initial UI state on startup
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() {
        attachIframeKeyListeners();
        updateDevModeUI();
    });
} else {
    attachIframeKeyListeners();
    updateDevModeUI();
}

window.openTelemetryDashboard = function() {
    if (window.pywebview && pywebview.api && pywebview.api.open_telemetry_dashboard) {
        pywebview.api.open_telemetry_dashboard().then(function(res) {
            if (res && res.error && typeof showToast === 'function') {
                showToast(res.error, 'error');
            }
        }).catch(function() {
            window.open('telemetry_dashboard.html', '_blank');
        });
    } else {
        window.open('telemetry_dashboard.html', '_blank');
    }
};


