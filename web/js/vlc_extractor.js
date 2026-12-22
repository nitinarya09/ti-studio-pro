// ==============================================================================
// TI Studio Pro v3.4 — VLC Oracle 19c Cloud Database Extractor Controller
// Direct SQL Developer Integration over ZScaler Secure Tunnel (Read-Only)
// ==============================================================================

var vlcPresetsCache = [
    {
        "id": "p6_treasury_year_range",
        "name": "Treasury & Multi-Year Range Extract (Default)",
        "description": "Extracts vouchers for a specific Treasury Code across multiple Financial Years (high-throughput stream).",
        "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM BETWEEN {fy_from} AND {fy_to}",
        "default_params": {"try_cd": "REW", "fy_from": 2024, "fy_to": 2026},
        "param_meta": [
            {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "REW", "placeholder": "e.g. REW, GWL, BAL, BPL"},
            {"key": "fy_from", "label": "From Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"},
            {"key": "fy_to", "label": "To Financial Year", "type": "number", "default": 2026, "placeholder": "e.g. 2026"}
        ]
    },
    {
        "id": "p6_treasury_period_month",
        "name": "Treasury, Year & Month Scope Extract",
        "description": "Extracts vouchers for a specific Treasury Code across Financial Years and specific Month range (e.g. Months 1 to 12).",
        "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM BETWEEN {fy_from} AND {fy_to}\n  AND MONTH_IN BETWEEN {month_from} AND {month_to}",
        "default_params": {"try_cd": "REW", "fy_from": 2024, "fy_to": 2026, "month_from": 1, "month_to": 12},
        "param_meta": [
            {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "REW", "placeholder": "e.g. REW, GWL, BAL"},
            {"key": "fy_from", "label": "From Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"},
            {"key": "fy_to", "label": "To Year", "type": "number", "default": 2026, "placeholder": "e.g. 2026"},
            {"key": "month_from", "label": "From Month (1-12)", "type": "number", "default": 1, "placeholder": "1"},
            {"key": "month_to", "label": "To Month (1-12)", "type": "number", "default": 12, "placeholder": "12"}
        ]
    },
    {
        "id": "p8_inspection_cross_year",
        "name": "Audit Inspection Period (Cross-Year Calendar Scope: e.g. Nov 2025 – May 2026)",
        "description": "Extracts vouchers for an audit inspection period spanning across calendar years (e.g. Nov–Dec 2025 & Jan–May 2026).",
        "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND (\n        (YEAR_IN = {yr1} AND MONTH_IN BETWEEN {m1_from} AND {m1_to})\n     OR (YEAR_IN = {yr2} AND MONTH_IN BETWEEN {m2_from} AND {m2_to})\n  )",
        "default_params": {"try_cd": "CHA", "yr1": 2025, "m1_from": 11, "m1_to": 12, "yr2": 2026, "m2_from": 1, "m2_to": 5},
        "param_meta": [
            {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "CHA", "placeholder": "e.g. CHA, REW, GWL"},
            {"key": "yr1", "label": "Prior Year (Calendar)", "type": "number", "default": 2025, "placeholder": "2025"},
            {"key": "m1_from", "label": "Prior Year From Month (1-12)", "type": "number", "default": 11, "placeholder": "11"},
            {"key": "m1_to", "label": "Prior Year To Month (1-12)", "type": "number", "default": 12, "placeholder": "12"},
            {"key": "yr2", "label": "Audit Year (Calendar)", "type": "number", "default": 2026, "placeholder": "2026"},
            {"key": "m2_from", "label": "Audit Year From Month (1-12)", "type": "number", "default": 1, "placeholder": "1"},
            {"key": "m2_to", "label": "Audit Year To Month (1-12)", "type": "number", "default": 5, "placeholder": "5"}
        ]
    },
    {
        "id": "p6_treasury_specific",
        "name": "Single Treasury Extract (Inspection Scope)",
        "description": "Extracts all vouchers for a single target Treasury Code (e.g. GWL, BAL, SAG, BPL).",
        "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM = {fy}",
        "default_params": {"try_cd": "GWL", "fy": 2024},
        "param_meta": [
            {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "GWL", "placeholder": "e.g. GWL, BAL, BPL, SAG, UJN, REW"},
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p1_full_fy",
        "name": "Complete Financial Year Extract (Statewide)",
        "description": "Extracts entire statewide COMPAY data for selected Financial Year (April to March).",
        "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy}",
        "default_params": {"fy": 2024},
        "param_meta": [
            {"key": "fy", "label": "Financial Year (April-March)", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p2_dept_all_heads",
        "name": "Department All Heads Extract (e.g. Dept 25 Tribal)",
        "description": "Extracts all voucher classifications for a specific Department Code across the selected FY.",
        "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND SUBSTR(DDO_CD, 4, 2) = '{dept}'",
        "default_params": {"fy": 2024, "dept": "25"},
        "param_meta": [
            {"key": "dept", "label": "Department Code (2-digit)", "type": "text", "default": "25", "placeholder": "e.g. 25 Tribal, 10 Education"},
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p3_dept_dh11_salaries",
        "name": "Establishment Salaries Only (Detail Head 11)",
        "description": "Extracts establishment salary vouchers (DHCD = '11') for cross-reconciliation with PayBills.",
        "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND SUBSTR(DDO_CD, 4, 2) = '{dept}' AND DHCD = '11'",
        "default_params": {"fy": 2024, "dept": "25"},
        "param_meta": [
            {"key": "dept", "label": "Department Code (2-digit)", "type": "text", "default": "25", "placeholder": "e.g. 25 Tribal"},
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p4_check_32_labour",
        "name": "Check 32 Enrichment: FVC Labour / Wages (Detail Head 02)",
        "description": "Extracts Detail Head 02 (Wages) vouchers to enrich POL payments lacking Mazdoor/Wages narration.",
        "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND TRIM(DHCD) IN ('02', '2', '002')",
        "default_params": {"fy": 2024},
        "param_meta": [
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p5_check_33_aapda",
        "name": "Check 33 Enrichment: MH 2245 Disaster / Aapda Relief",
        "description": "Extracts Major Head 2245 scheme codes (SHCD) and detail heads for disaster relief audit coverage.",
        "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND MHCD = '2245'",
        "default_params": {"fy": 2024},
        "param_meta": [
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    },
    {
        "id": "p7_major_head_generic",
        "name": "Target Major Head Extract (e.g. MH 2029, 2049, 2055)",
        "description": "Extracts all vouchers for any custom 4-digit Major Head across the selected FY.",
        "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE YEAR_FROM = {fy}\n  AND MHCD = '{mhcd}'\nORDER BY YEAR_FROM, MONTH_IN, VOU_NO",
        "default_params": {"mhcd": "2029", "fy": 2024},
        "param_meta": [
            {"key": "mhcd", "label": "Major Head (4-digit)", "type": "text", "default": "2029", "placeholder": "e.g. 2029, 2049, 2055, 2210, 2401"},
            {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
        ]
    }
];
var isVlcExtracting = false;

function openVlcDbModal() {
    var modal = document.getElementById('vlc-db-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'vlc-db-modal';
        modal.className = 'modal-backdrop';
        modal.style.cssText = 'position:fixed; top:0; left:0; width:100vw; height:100vh; background:rgba(0,0,0,0.7); z-index:10001; display:flex; align-items:center; justify-content:center; padding:20px;';
        document.body.appendChild(modal);
    }

    modal.innerHTML = 
        '<div style="background:var(--bg-card, #1e293b); border:1px solid var(--border-color, #334155); border-radius:12px; width:100%; max-width:820px; max-height:92vh; display:flex; flex-direction:column; box-shadow:0 25px 50px -12px rgba(0,0,0,0.5); overflow:hidden; color:var(--text-primary, #f8fafc);">' +
            // Header
            '<div style="padding:16px 22px; border-bottom:1px solid var(--border-color, #334155); display:flex; align-items:center; justify-content:space-between; background:var(--bg-secondary, #0f172a);">' +
                '<div style="display:flex; align-items:center; gap:10px;">' +
                    '<div style="width:36px; height:36px; border-radius:8px; background:rgba(59,130,246,0.15); display:flex; align-items:center; justify-content:center; font-size:1.3rem; color:#38bdf8;">🗄️</div>' +
                    '<div>' +
                        '<h3 style="margin:0; font-size:1.1rem; font-weight:700; color:var(--text-primary, #f8fafc);">Oracle 19c Cloud VLC Extractor</h3>' +
                        '<div style="font-size:0.78rem; color:var(--text-muted, #94a3b8); margin-top:2px;">Direct Database Querying · ZScaler Tunnel · Read-Only (SELECT Only)</div>' +
                    '</div>' +
                '</div>' +
                '<button onclick="closeVlcDbModal()" style="background:none; border:none; font-size:1.4rem; color:var(--text-muted, #94a3b8); cursor:pointer;">&times;</button>' +
            '</div>' +

            // Body
            '<div style="padding:20px 24px; overflow-y:auto; display:flex; flex-direction:column; gap:16px; flex:1;">' +
                // Server & Connection Banner
                '<div style="background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:8px; padding:12px 16px; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">' +
                    '<div style="display:flex; flex-direction:column; gap:2px; font-size:0.82rem;">' +
                        '<div><strong style="color:var(--text-secondary, #cbd5e1);">Server:</strong> <code id="vlc-server-display" style="color:#38bdf8;">172.27.78.147:1521/agwa.snprdvcnmadhdaf...</code></div>' +
                        '<div><strong style="color:var(--text-secondary, #cbd5e1);">User / Table:</strong> <code id="vlc-schema-display" style="color:#a78bfa;">mpag / MPAG.TRY_TT0_COMPAY</code></div>' +
                    '</div>' +
                    '<div style="display:flex; align-items:center; gap:8px;">' +
                        '<span id="vlc-conn-status" style="font-size:0.8rem; font-weight:600; padding:4px 10px; border-radius:12px; background:rgba(148,163,184,0.15); color:#94a3b8;">Untested</span>' +
                        '<button id="vlc-test-conn-btn" class="btn btn-secondary btn-sm" onclick="testVlcDbConnection()" style="padding:5px 12px; font-size:0.8rem;">' +
                            '🔌 Ping Cloud DB' +
                        '</button>' +
                        '<button id="vlc-cfg-toggle-btn" class="btn btn-secondary btn-sm" onclick="toggleVlcConfigPanel()" style="padding:5px 12px; font-size:0.8rem; border-color:#38bdf850; color:#38bdf8;">' +
                            '⚙️ Connection Settings' +
                        '</button>' +
                    '</div>' +
                '</div>' +

                // Config Drawer / Form (Collapsible)
                '<div id="vlc-config-panel" style="display:none; background:#0b1120; border:1px solid rgba(56,189,248,0.3); border-radius:8px; padding:16px 18px; flex-direction:column; gap:12px;">' +
                    '<div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #1e293b; padding-bottom:8px;">' +
                        '<div style="font-size:0.85rem; font-weight:700; color:#38bdf8; display:flex; align-items:center; gap:6px;">' +
                            '<span>⚙️</span> Oracle Database Connection Parameters (Per-Office Configuration)' +
                        '</div>' +
                        '<button onclick="toggleVlcConfigPanel(false)" style="background:none; border:none; color:#94a3b8; font-size:1.1rem; cursor:pointer;">&times;</button>' +
                    '</div>' +
                    '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:12px;">' +
                        '<div>' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Host / IP Address</label>' +
                            '<input id="vlc-cfg-host" class="form-control" placeholder="e.g. 172.27.78.147" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                        '<div>' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Port</label>' +
                            '<input id="vlc-cfg-port" class="form-control" type="number" placeholder="1521" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                        '<div style="grid-column: 1 / -1;">' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Service Name / SID</label>' +
                            '<input id="vlc-cfg-service" class="form-control" placeholder="e.g. agwa.snprdvcnmadhdaf.vcnprdmadhya0bd.oraclevcn.com" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                        '<div>' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Database User</label>' +
                            '<input id="vlc-cfg-user" class="form-control" placeholder="mpag" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                        '<div>' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Password</label>' +
                            '<input id="vlc-cfg-password" type="password" class="form-control" placeholder="••••••••" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                        '<div style="grid-column: 1 / -1;">' +
                            '<label style="display:block; font-size:0.75rem; font-weight:600; color:#cbd5e1; margin-bottom:4px;">Default Table / View</label>' +
                            '<input id="vlc-cfg-table" class="form-control" placeholder="MPAG.TRY_TT0_COMPAY" style="font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid #334155; border-radius:4px; color:#38bdf8; width:100%;">' +
                        '</div>' +
                    '</div>' +
                    '<div style="display:flex; justify-content:flex-end; gap:10px; margin-top:6px;">' +
                        '<button class="btn btn-secondary btn-sm" onclick="toggleVlcConfigPanel(false)" style="padding:5px 14px; font-size:0.8rem;">Cancel</button>' +
                        '<button class="btn btn-primary btn-sm" onclick="saveVlcConnectionConfig()" style="padding:5px 16px; font-size:0.8rem; background:#0284c7;">💾 Save Configuration</button>' +
                    '</div>' +
                '</div>' +

                // Query Preset Selector
                '<div>' +
                    '<label style="display:block; font-size:0.82rem; font-weight:700; color:var(--text-secondary, #cbd5e1); margin-bottom:6px;">SQL Query Preset</label>' +
                    '<select id="vlc-query-preset-select" class="form-control" onchange="onVlcPresetSelected(this.value)" style="width:100%; font-size:0.85rem; padding:8px 12px; background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:6px; color:var(--text-primary, #f8fafc);">' +
                        '<option value="">-- Select Query Preset (from SQL Developer Scripts) --</option>' +
                    '</select>' +
                '</div>' +

                // Query Parameters Form (shown dynamically when preset has parameters)
                '<div id="vlc-params-container" style="display:none; background:var(--bg-secondary, #0f172a); border:1px solid rgba(56,189,248,0.25); border-radius:8px; padding:12px 16px;">' +
                    '<div style="font-size:0.78rem; font-weight:700; color:#38bdf8; text-transform:uppercase; margin-bottom:10px; display:flex; align-items:center; gap:6px;">' +
                        '<span>⚙️</span> Query Scope Parameters (Auto-Configures SQL)' +
                    '</div>' +
                    '<div id="vlc-params-inputs" style="display:flex; flex-wrap:wrap; gap:14px; align-items:flex-end;"></div>' +
                '</div>' +

                // SQL Editor Textarea
                '<div>' +
                    '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">' +
                        '<label style="font-size:0.82rem; font-weight:700; color:var(--text-secondary, #cbd5e1); margin:0;">SQL Statement (Read-Only SELECT Only)</label>' +
                        '<span id="vlc-sql-safety-badge" style="font-size:0.75rem; font-weight:700; padding:2px 8px; border-radius:10px; background:rgba(34,197,94,0.15); color:#22c55e;">✓ Read-Only Safe</span>' +
                    '</div>' +
                    '<textarea id="vlc-sql-editor" oninput="validateVlcSqlInput(this.value)" style="width:100%; height:140px; font-family:Consolas, Monaco, monospace; font-size:0.82rem; padding:10px 12px; background:#090d16; border:1px solid var(--border-color, #334155); border-radius:6px; color:#38bdf8; resize:vertical; line-height:1.4; outline:none;"></textarea>' +
                '</div>' +

                // Progress Bar & Telemetry Box (Hidden initially)
                '<div id="vlc-extract-progress-box" style="display:none; background:var(--bg-secondary, #0f172a); border:1px solid var(--border-color, #334155); border-radius:8px; padding:14px 16px;">' +
                    '<div style="display:flex; justify-content:space-between; font-size:0.82rem; margin-bottom:6px;">' +
                        '<span id="vlc-extract-status-text" style="color:var(--text-secondary, #cbd5e1); font-weight:600;">Extracting records from Oracle 19c Cloud...</span>' +
                        '<span id="vlc-extract-pct-text" style="font-weight:700; color:#38bdf8;">0%</span>' +
                    '</div>' +
                    '<div style="height:6px; background:#1e293b; border-radius:3px; overflow:hidden; margin-bottom:6px;">' +
                        '<div id="vlc-extract-progress-bar" style="height:100%; width:0%; background:linear-gradient(90deg, #3b82f6, #06b6d4); transition:width 0.3s ease;"></div>' +
                    '</div>' +
                    '<div id="vlc-extract-rows-count" style="font-size:0.76rem; color:var(--text-muted, #94a3b8);">Rows fetched: 0</div>' +
                '</div>' +
            '</div>' +

            // Footer Actions
            '<div style="padding:14px 22px; border-top:1px solid var(--border-color, #334155); display:flex; justify-content:space-between; align-items:center; background:var(--bg-secondary, #0f172a);">' +
                '<button class="btn btn-secondary btn-sm" onclick="closeVlcDbModal()" style="padding:8px 16px;">Cancel</button>' +
                '<div style="display:flex; gap:10px;">' +
                    '<button id="vlc-cancel-extract-btn" class="btn btn-secondary btn-sm" onclick="cancelVlcDbExtraction()" style="display:none; color:#ef4444; border-color:#ef444450;">Stop Extraction</button>' +
                    '<button id="vlc-start-extract-btn" class="btn btn-primary" onclick="startVlcDbExtraction()" style="padding:8px 22px; font-weight:600; font-size:0.9rem; background:linear-gradient(135deg, #0284c7, #2563eb); border:none; border-radius:6px; display:flex; align-items:center; gap:8px;">' +
                        '<span>⚡</span> Extract &amp; Auto-Link VLC Data' +
                    '</button>' +
                '</div>' +
            '</div>' +
        '</div>';

    modal.style.display = 'flex';
    loadVlcPresets();
    loadVlcConfig();
}

function closeVlcDbModal() {
    var modal = document.getElementById('vlc-db-modal');
    if (modal) modal.style.display = 'none';
}

var currentVlcPreset = null;
var currentVlcParams = {};

function loadVlcPresets() {
    function renderPresets(presets) {
        if (!presets || presets.length === 0) return;
        vlcPresetsCache = presets;
        var select = document.getElementById('vlc-query-preset-select');
        if (!select) return;
        select.innerHTML = '<option value="">-- Select Query Preset (from SQL Developer Scripts) --</option>';
        vlcPresetsCache.forEach(function(p, idx) {
            var opt = document.createElement('option');
            opt.value = idx;
            opt.textContent = p.name + ' — ' + p.description;
            select.appendChild(opt);
        });

        // Default to preset 0 (Treasury & Multi-Year Range Extract)
        select.value = "0";
        onVlcPresetSelected(0);
    }

    // Render immediately from cache if available
    if (vlcPresetsCache && vlcPresetsCache.length > 0) {
        renderPresets(vlcPresetsCache);
    }

    if (window.pywebview && pywebview.api && pywebview.api.get_vlc_presets) {
        pywebview.api.get_vlc_presets().then(function(presets) {
            if (presets && presets.length > 0) {
                renderPresets(presets);
            }
        });
    }
}

function detectVlcDefaultsFromFiles() {
    var detected = {};
    var files = (typeof selectedFiles !== 'undefined' && Array.isArray(selectedFiles) && selectedFiles.length > 0) ? selectedFiles : [];
    for (var i = 0; i < files.length; i++) {
        var fname = files[i].split('\\').pop().split('/').pop();
        // Match e.g. Raw_File_CHA_0600121003_APR_2026.xls
        var tryMatch = fname.match(/Raw_File_([A-Za-z]{3})_/i) || fname.match(/^([A-Za-z]{3})_/i) || fname.match(/[_\-]([A-Za-z]{3})[_\-]/i);
        if (tryMatch && !detected.try_cd) {
            detected.try_cd = tryMatch[1].toUpperCase();
        }
        // Match valid 4-digit financial years (e.g. 2015 to 2040) bounded by non-digits.
        // Never match partial DDO codes like '0600' or any 4 digits from longer numbers.
        var yrMatch = fname.match(/(?:^|[^0-9])(20[1-3][0-9])(?:[^0-9]|$)/);
        if (yrMatch && !detected.year) {
            var parsedYr = parseInt(yrMatch[1], 10);
            if (parsedYr >= 2015 && parsedYr <= 2040) {
                detected.year = parsedYr;
            }
        }
        var monthNames = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
        for (var m = 0; m < monthNames.length; m++) {
            if (fname.toUpperCase().indexOf('_' + monthNames[m] + '_') !== -1 || fname.toUpperCase().indexOf('-' + monthNames[m] + '-') !== -1) {
                detected.month = m + 1;
                break;
            }
        }
        if (detected.try_cd && detected.year) break;
    }
    // Also check current treasury code if available globally
    if (!detected.try_cd && window.currentTreasuryCode && typeof window.currentTreasuryCode === 'string' && window.currentTreasuryCode.length === 3) {
        detected.try_cd = window.currentTreasuryCode.toUpperCase();
    }
    return detected;
}

function onVlcPresetSelected(idx) {
    if (idx === '' || idx === null || !vlcPresetsCache[idx]) {
        var container = document.getElementById('vlc-params-container');
        if (container) container.style.display = 'none';
        currentVlcPreset = null;
        currentVlcParams = {};
        return;
    }
    var preset = vlcPresetsCache[idx];
    currentVlcPreset = preset;
    currentVlcParams = Object.assign({}, preset.default_params || {});

    // Intelligently auto-populate Treasury Code and Year from loaded POL files
    var detected = detectVlcDefaultsFromFiles();
    if (detected.try_cd && currentVlcParams.try_cd !== undefined) {
        currentVlcParams.try_cd = detected.try_cd;
    }
    if (detected.year && detected.year >= 2015 && detected.year <= 2040) {
        if (currentVlcParams.fy !== undefined) currentVlcParams.fy = detected.year;
        if (currentVlcParams.fy_to !== undefined) currentVlcParams.fy_to = Math.max(detected.year, Number(currentVlcParams.fy_to) || detected.year);
        if (currentVlcParams.fy_from !== undefined) currentVlcParams.fy_from = Math.min(detected.year, Number(currentVlcParams.fy_from) || detected.year);
    }
    // Ensure fy_from and fy_to never fall below 2015 due to invalid input
    if (currentVlcParams.fy_from !== undefined && Number(currentVlcParams.fy_from) < 2015) {
        currentVlcParams.fy_from = 2024;
    }
    if (currentVlcParams.fy_to !== undefined && Number(currentVlcParams.fy_to) < 2015) {
        currentVlcParams.fy_to = 2026;
    }
    if (detected.month && currentVlcParams.month_from !== undefined && currentVlcParams.month_to !== undefined) {
        currentVlcParams.month_from = detected.month;
        currentVlcParams.month_to = detected.month;
    }

    renderVlcParamsForm(preset);
    updateVlcSqlEditorFromParams();
}

function renderVlcParamsForm(preset) {
    var container = document.getElementById('vlc-params-container');
    var inputsDiv = document.getElementById('vlc-params-inputs');
    if (!container || !inputsDiv) return;

    var metaList = preset.param_meta || [];
    if (metaList.length === 0) {
        container.style.display = 'none';
        inputsDiv.innerHTML = '';
        return;
    }

    container.style.display = 'block';
    inputsDiv.innerHTML = '';

    metaList.forEach(function(meta) {
        var val = currentVlcParams[meta.key] !== undefined ? currentVlcParams[meta.key] : (meta.default || '');
        var fieldWrapper = document.createElement('div');
        fieldWrapper.style.cssText = 'display:flex; flex-direction:column; gap:4px; min-width:160px; flex:1;';

        var label = document.createElement('label');
        label.style.cssText = 'font-size:0.75rem; font-weight:600; color:var(--text-secondary, #cbd5e1);';
        label.textContent = meta.label;

        var input = document.createElement('input');
        input.type = meta.type || 'text';
        input.className = 'form-control';
        input.value = val;
        input.placeholder = meta.placeholder || '';
        input.style.cssText = 'font-size:0.82rem; padding:6px 10px; background:#090d16; border:1px solid var(--border-color, #334155); border-radius:4px; color:#38bdf8;';
        
        input.oninput = function() {
            var inputVal = input.value.trim();
            if (meta.type === 'number') {
                inputVal = parseInt(inputVal, 10) || inputVal;
            } else if (meta.key === 'try_cd') {
                inputVal = inputVal.toUpperCase();
            }
            currentVlcParams[meta.key] = inputVal;
            updateVlcSqlEditorFromParams();
        };

        fieldWrapper.appendChild(label);
        fieldWrapper.appendChild(input);
        inputsDiv.appendChild(fieldWrapper);
    });
}

function updateVlcSqlEditorFromParams() {
    if (!currentVlcPreset) return;
    var template = currentVlcPreset.sql_template || currentVlcPreset.sql || '';
    var renderedSql = template;

    Object.keys(currentVlcParams).forEach(function(k) {
        var v = currentVlcParams[k];
        if (v === undefined || v === null || v === '') {
            v = (currentVlcPreset.default_params && currentVlcPreset.default_params[k]) || '';
        }
        var vStr = String(v).trim();
        renderedSql = renderedSql.split('{' + k + '}').join(vStr);
        renderedSql = renderedSql.split("':" + k + "'").join("'" + vStr + "'");
        if (/^\d+$/.test(vStr)) {
            renderedSql = renderedSql.split(':' + k).join(vStr);
        } else {
            renderedSql = renderedSql.split(':' + k).join("'" + vStr + "'");
        }
    });

    // Auto-fix spacing typos: 'MONTH IN BETWEEN' -> 'MONTH_IN BETWEEN'
    renderedSql = renderedSql.replace(/\bMONTH\s+IN\s+BETWEEN\b/gi, 'MONTH_IN BETWEEN');
    renderedSql = renderedSql.replace(/\bMONTH_\s+IN\b/gi, 'MONTH_IN');

    var editor = document.getElementById('vlc-sql-editor');
    if (editor) {
        editor.value = renderedSql;
        validateVlcSqlInput(renderedSql);
    }
}

function validateVlcSqlInput(sql) {
    var badge = document.getElementById('vlc-sql-safety-badge');
    var btn = document.getElementById('vlc-start-extract-btn');
    if (!badge || !btn) return;

    var s = (sql || '').trim().toUpperCase();
    var isForbidden = /\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|EXEC|GRANT|REVOKE)\b/i.test(s);
    var isSelect = s.startsWith('SELECT') || s.startsWith('WITH');

    if (!isSelect || isForbidden) {
        badge.style.background = 'rgba(239,68,68,0.15)';
        badge.style.color = '#ef4444';
        badge.textContent = '❌ Invalid: Only Read-Only SELECT Allowed';
        btn.disabled = true;
    } else {
        badge.style.background = 'rgba(34,197,94,0.15)';
        badge.style.color = '#22c55e';
        badge.textContent = '✓ Read-Only Safe';
        btn.disabled = false;
    }
}

var currentVlcConfig = null;

function toggleVlcConfigPanel(forceOpen) {
    var panel = document.getElementById('vlc-config-panel');
    if (!panel) return;
    if (typeof forceOpen === 'boolean') {
        panel.style.display = forceOpen ? 'flex' : 'none';
    } else {
        panel.style.display = panel.style.display === 'none' ? 'flex' : 'none';
    }
}

function loadVlcConfig() {
    if (window.pywebview && pywebview.api && pywebview.api.get_vlc_config) {
        pywebview.api.get_vlc_config().then(function(cfg) {
            if (!cfg) return;
            currentVlcConfig = cfg;
            var serverDisp = document.getElementById('vlc-server-display');
            var schemaDisp = document.getElementById('vlc-schema-display');
            var host = cfg.host || (cfg.url ? (cfg.url.match(/@\/\/(.*?):/) || [])[1] : '') || '172.27.78.147';
            var port = cfg.port || '1521';
            var svc = cfg.service_name || 'agwa.snprdvcnmadhdaf...';
            if (serverDisp) {
                serverDisp.textContent = host + ':' + port + '/' + (svc.length > 28 ? svc.substring(0, 25) + '...' : svc);
                serverDisp.title = cfg.url || (host + ':' + port + '/' + svc);
            }
            if (schemaDisp) {
                schemaDisp.textContent = (cfg.user || 'mpag') + ' / ' + (cfg.table_name || 'MPAG.TRY_TT0_COMPAY');
            }

            // Populate form fields
            if (document.getElementById('vlc-cfg-host')) document.getElementById('vlc-cfg-host').value = host;
            if (document.getElementById('vlc-cfg-port')) document.getElementById('vlc-cfg-port').value = port;
            if (document.getElementById('vlc-cfg-service')) document.getElementById('vlc-cfg-service').value = cfg.service_name || '';
            if (document.getElementById('vlc-cfg-user')) document.getElementById('vlc-cfg-user').value = cfg.user || '';
            if (document.getElementById('vlc-cfg-password')) document.getElementById('vlc-cfg-password').value = cfg.password || '';
            if (document.getElementById('vlc-cfg-table')) document.getElementById('vlc-cfg-table').value = cfg.table_name || '';
        }).catch(function(err) {
            console.error('Error fetching VLC config:', err);
        });
    }
}

function saveVlcConnectionConfig() {
    var host = (document.getElementById('vlc-cfg-host') ? document.getElementById('vlc-cfg-host').value : '').trim();
    var port = (document.getElementById('vlc-cfg-port') ? document.getElementById('vlc-cfg-port').value : '1521').trim();
    var svc = (document.getElementById('vlc-cfg-service') ? document.getElementById('vlc-cfg-service').value : '').trim();
    var user = (document.getElementById('vlc-cfg-user') ? document.getElementById('vlc-cfg-user').value : '').trim();
    var pwd = (document.getElementById('vlc-cfg-password') ? document.getElementById('vlc-cfg-password').value : '').trim();
    var tbl = (document.getElementById('vlc-cfg-table') ? document.getElementById('vlc-cfg-table').value : '').trim();

    var cfg = {
        host: host,
        port: port,
        service_name: svc,
        user: user,
        password: pwd,
        table_name: tbl
    };

    if (window.pywebview && pywebview.api && pywebview.api.save_vlc_config) {
        pywebview.api.save_vlc_config(cfg).then(function(res) {
            if (res && res.error) {
                showToast('Failed to save connection settings: ' + res.error, 'error');
            } else {
                showToast('Oracle VLC connection parameters saved successfully!', 'success');
                toggleVlcConfigPanel(false);
                loadVlcConfig();
            }
        }).catch(function(err) {
            showToast('Error saving connection settings: ' + err, 'error');
        });
    }
}

function testVlcDbConnection() {
    var status = document.getElementById('vlc-conn-status');
    var btn = document.getElementById('vlc-test-conn-btn');
    if (status) {
        status.textContent = 'Connecting...';
        status.style.background = 'rgba(59,130,246,0.15)';
        status.style.color = '#38bdf8';
    }
    if (btn) btn.disabled = true;

    var customCfg = null;
    var panel = document.getElementById('vlc-config-panel');
    if (panel && panel.style.display !== 'none') {
        customCfg = {
            host: document.getElementById('vlc-cfg-host') ? document.getElementById('vlc-cfg-host').value.trim() : '',
            port: document.getElementById('vlc-cfg-port') ? document.getElementById('vlc-cfg-port').value.trim() : '1521',
            service_name: document.getElementById('vlc-cfg-service') ? document.getElementById('vlc-cfg-service').value.trim() : '',
            user: document.getElementById('vlc-cfg-user') ? document.getElementById('vlc-cfg-user').value.trim() : '',
            password: document.getElementById('vlc-cfg-password') ? document.getElementById('vlc-cfg-password').value.trim() : '',
            table_name: document.getElementById('vlc-cfg-table') ? document.getElementById('vlc-cfg-table').value.trim() : ''
        };
    }

    if (window.pywebview && pywebview.api && pywebview.api.test_vlc_connection) {
        pywebview.api.test_vlc_connection(customCfg).then(function(res) {
            if (btn) btn.disabled = false;
            if (!status) return;
            if (res && res.success) {
                status.textContent = '✓ Connected (' + res.latency_ms + 'ms)';
                status.style.background = 'rgba(34,197,94,0.15)';
                status.style.color = '#22c55e';
                showToast('Oracle Cloud DB connected successfully!', 'success');
            } else {
                status.textContent = '✕ Connection Failed';
                status.style.background = 'rgba(239,68,68,0.15)';
                status.style.color = '#ef4444';
                showToast('Connection failed: ' + (res.message || res.error || 'Check ZScaler tunnel'), 'error');
            }
        }).catch(function(err) {
            if (btn) btn.disabled = false;
            if (status) {
                status.textContent = '✕ Error';
                status.style.color = '#ef4444';
            }
            showToast('Connection error: ' + err, 'error');
        });
    }
}

function startVlcDbExtraction() {
    var editor = document.getElementById('vlc-sql-editor');
    if (!editor) return;
    var sql = editor.value.trim();
    if (!sql) {
        showToast('Please enter a valid SQL query to extract data.', 'warning');
        return;
    }

    // Auto-clean any remaining template tokens before execution
    if (/:\b[a-zA-Z_]\w*\b/.test(sql) || /\{[a-zA-Z_]\w*\}/.test(sql)) {
        if (currentVlcPreset && currentVlcPreset.default_params) {
            Object.keys(currentVlcPreset.default_params).forEach(function(k) {
                var v = (currentVlcParams && currentVlcParams[k]) || currentVlcPreset.default_params[k];
                var vStr = String(v).trim();
                sql = sql.split('{' + k + '}').join(vStr);
                sql = sql.split("':" + k + "'").join("'" + vStr + "'");
                sql = sql.split(':' + k).join(/^\d+$/.test(vStr) ? vStr : "'" + vStr + "'");
            });
            editor.value = sql;
        }
        // If still contains unbound tokens, warn the user
        if (/:\b[a-zA-Z_]\w*\b/.test(sql)) {
            showToast('Please replace placeholder variable (e.g. :try_cd, :fy) with a real value before extracting.', 'warning');
            return;
        }
    }

    // Auto-correct common table name typos (letter O instead of number 0 in TT0)
    sql = sql.replace(/\bTRY_TTO_COMPAY\b/gi, 'TRY_TT0_COMPAY');
    sql = sql.replace(/\bTTO_COMPAY\b/gi, 'TT0_COMPAY');

    // Auto-fix spacing syntax errors: 'MONTH IN BETWEEN' -> 'MONTH_IN BETWEEN'
    sql = sql.replace(/\bMONTH\s+IN\s+BETWEEN\b/gi, 'MONTH_IN BETWEEN');
    sql = sql.replace(/\bMONTH_\s+IN\b/gi, 'MONTH_IN');

    // Strip outer ORDER BY for streaming bulk extraction: prevents Oracle from blocking in TEMP sort
    sql = sql.replace(/\s+ORDER\s+BY\s+[A-Za-z0-9_,\s]+$/i, '').trim();

    // Strip trailing semicolons or whitespace so Oracle JDBC doesn't throw ORA-00933
    sql = sql.trim().replace(/;+\s*$/, '').trim();

    isVlcExtracting = true;
    var progBox = document.getElementById('vlc-extract-progress-box');
    var startBtn = document.getElementById('vlc-start-extract-btn');
    var cancelBtn = document.getElementById('vlc-cancel-extract-btn');

    if (progBox) progBox.style.display = 'block';
    if (startBtn) {
        startBtn.disabled = true;
        startBtn.innerHTML = '<span class="spinner" style="display:inline-block; width:14px; height:14px; border:2px solid #fff; border-top-color:transparent; border-radius:50%; animation:spin 0.8s linear infinite;"></span> Extracting...';
    }
    if (cancelBtn) cancelBtn.style.display = 'inline-block';

    if (window.pywebview && pywebview.api && pywebview.api.start_vlc_db_extraction) {
        pywebview.api.start_vlc_db_extraction(sql).then(function(res) {
            if (res && res.error) {
                isVlcExtracting = false;
                showToast('Extraction failed: ' + res.error, 'error');
                resetVlcExtractUI();
            }
        }).catch(function(err) {
            isVlcExtracting = false;
            showToast('Error starting extraction: ' + err, 'error');
            resetVlcExtractUI();
        });
    }
}

function cancelVlcDbExtraction() {
    if (window.pywebview && pywebview.api && pywebview.api.cancel_vlc_db_extraction) {
        pywebview.api.cancel_vlc_db_extraction().then(function() {
            showToast('Extraction cancellation requested.', 'info');
            resetVlcExtractUI();
        }).catch(function(err) {
            showToast('Failed to cancel extraction: ' + err, 'error');
            resetVlcExtractUI();
        });
    }
}

function resetVlcExtractUI() {
    isVlcExtracting = false;
    var startBtn = document.getElementById('vlc-start-extract-btn');
    var cancelBtn = document.getElementById('vlc-cancel-extract-btn');
    if (startBtn) {
        startBtn.disabled = false;
        startBtn.innerHTML = '<span>⚡</span> Extract &amp; Auto-Link VLC Data';
    }
    if (cancelBtn) cancelBtn.style.display = 'none';
}

// Background Telemetry Hooks from Python
function onVlcExtractProgress(data) {
    var txt = document.getElementById('vlc-extract-status-text');
    var pct = document.getElementById('vlc-extract-pct-text');
    var bar = document.getElementById('vlc-extract-progress-bar');
    var rows = document.getElementById('vlc-extract-rows-count');

    if (txt && data.message) txt.textContent = data.message;
    if (pct && data.percent !== undefined) pct.textContent = data.percent + '%';
    if (bar && data.percent !== undefined) bar.style.width = data.percent + '%';
    if (rows && data.rows !== undefined) rows.textContent = 'Rows fetched: ' + Number(data.rows).toLocaleString();
}

function onVlcExtractComplete(data) {
    resetVlcExtractUI();
    closeVlcDbModal();

    if (!data.total_rows || data.total_rows === 0) {
        var warnMsg = data.message || 'Extraction returned 0 records. Please check the Treasury Code and Financial Year filter.';
        showToast(warnMsg, 'warning');
        return;
    }

    var msg = data.message || ('Successfully extracted ' + (data.total_rows || 0).toLocaleString() + ' VLC records from Oracle Cloud!');
    showToast(msg, 'success');

    // Auto-link to POL Analyser if on that view
    var vlcPath = data.filepath || data.csv_path || data.sqlite_path;
    if (vlcPath) {
        if (typeof selectedVlcFile !== 'undefined') {
            selectedVlcFile = vlcPath;
        }
        if (typeof renderVlcFileStatus === 'function') {
            renderVlcFileStatus();
        }
    }

    // If active on Red Flags view, refresh or re-run the current flag so findings appear immediately
    if (data.linked_to_active_session) {
        if (typeof currentFlag !== 'undefined' && currentFlag) {
            if (typeof selectFlag === 'function') {
                selectFlag(currentFlag);
            }
        }
    }
}

function onVlcExtractError(data) {
    resetVlcExtractUI();
    var txt = document.getElementById('vlc-extract-status-text');
    if (txt) {
        txt.innerHTML = '<span style="color:#ef4444; font-weight:700;">❌ ' + _escHtml(data.message || 'Extraction failed') + '</span>';
    }
    var bar = document.getElementById('vlc-extract-progress-bar');
    if (bar) {
        bar.style.background = '#ef4444';
        bar.style.width = '100%';
    }
    var rows = document.getElementById('vlc-extract-rows-count');
    if (rows && data.details) {
        rows.innerHTML = '<span style="color:#f87171; font-size:0.75rem;">' + _escHtml(data.details.split('\n')[0] || '') + '</span>';
    }
    if (typeof showToast === 'function') {
        showToast('Oracle Cloud VLC Extraction Error: ' + (data.message || 'Unknown error'), 'error');
    }
}

window.onVlcExtractProgress = onVlcExtractProgress;
window.onVlcExtractComplete = onVlcExtractComplete;
window.onVlcExtractError = onVlcExtractError;
window.resetVlcExtractUI = resetVlcExtractUI;


function onVlcExtractCancelled(data) {
    resetVlcExtractUI();
    showToast((data && data.message) || 'VLC Extraction cancelled by user.', 'info');
}
