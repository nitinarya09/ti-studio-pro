/* ══════════════════════════════════════════════════════════════════════════
   TI Studio Pro — Web Server Edition Client Bridge
   Polyfills window.pywebview.api for standard web browsers (Chrome/Edge/Firefox).
   Provides WebSocket real-time event sync, file upload modal, and server file browser.
   ══════════════════════════════════════════════════════════════════════════ */

(function () {
    'use strict';

    // Do not hijack native pywebview Desktop mode (app.py / TI_Studio_Pro.exe)
    var isDesktopPywebview = !!(
        window.__TI_DESKTOP_MODE__ ||
        (window.chrome && window.chrome.webview) ||
        (window.external && typeof window.external.call === 'function') ||
        (window.pywebview && !window.pywebview.__isWebBridge) ||
        window.location.protocol === 'file:'
    );
    if (isDesktopPywebview) {
        window.isWebMode = false;
        return;
    }

    window.isWebMode = true;
    var wsConnection = null;
    var currentUserProfile = null;

    // ── 1. Create pywebview.api Proxy Shim ──────────────────────────────────
    if (!window.pywebview) {
        window.pywebview = {};
    }
    window.pywebview.__isWebBridge = true;

    window.pywebview.api = new Proxy({}, {
        get: function (target, prop) {
            if (typeof prop !== 'string') return undefined;
            if (prop === 'then' || prop === 'catch' || prop === 'finally') return undefined;

            // Custom client-side overrides for web UX
            if (prop === 'select_files' || prop === 'select_excel_file') {
                return function () {
                    return openWebFileSelectorModal({ multiple: true, title: 'Select Audit & Treasury Files' });
                };
            }
            if (prop === 'select_folder') {
                return function () {
                    return openWebFileSelectorModal({ multiple: true, folderMode: true, title: 'Select Folder / Files' });
                };
            }
            if (prop === 'select_vlc_file') {
                return function () {
                    return openWebFileSelectorModal({ multiple: false, title: 'Select VLC Dataset File' });
                };
            }
            if (prop === 'save_file_dialog') {
                return function (defaultName) {
                    // In web browser, files are downloaded directly from the server
                    return Promise.resolve(defaultName || "export.xlsx");
                };
            }
            if (prop === 'open_file') {
                return function (filePath) {
                    if (filePath) {
                        triggerBrowserDownload(filePath);
                    }
                    return Promise.resolve({ status: "downloaded", path: filePath });
                };
            }
            if (prop === 'open_folder' || prop === 'open_account_folder' || prop === 'open_epay_folder' || prop === 'open_payroll_download_folder' || prop === 'open_pol_download_folder') {
                return function (arg) {
                    if (typeof arg === 'string' && /\.(xlsx|xls|csv|zip|parquet|pdf)$/i.test(arg)) {
                        triggerBrowserDownload(arg);
                        return Promise.resolve({ success: true, status: "downloaded", path: arg });
                    }
                    var msg = 'OS folder explorer is Desktop-only. Use Export / Download to save files in your browser.';
                    if (typeof window.showToast === 'function') window.showToast(msg, 'info');
                    return Promise.resolve({ success: false, message: msg });
                };
            }
            if (prop === 'select_custom_pol_dataset' || prop === 'select_custom_payroll_dataset') {
                var dsLabel = prop === 'select_custom_pol_dataset' ? 'POL SQLite Dataset' : 'PayRoll SQLite Dataset';
                return async function () {
                    var paths = await openWebFileSelectorModal({ multiple: false, title: 'Select ' + dsLabel });
                    if (!paths || !paths.length) return null;
                    var p = paths[0];
                    var name = p.split(/[\\/]/).pop();
                    return { path: p, name: name, label: name };
                };
            }
            if (prop === 'select_payroll_excel_file') {
                return async function () {
                    var paths = await openWebFileSelectorModal({ multiple: false, title: 'Select Paybill Excel / CSV File' });
                    if (!paths || !paths.length) return { cancelled: true };
                    var p = paths[0];
                    var name = p.split(/[\\/]/).pop();
                    return {
                        cancelled: false,
                        filepath: p,
                        filename: name,
                        sheets: [],
                        is_csv: /\.csv$/i.test(name)
                    };
                };
            }
            if (prop === 'select_download_dir') {
                return function () {
                    if (typeof window.showToast === 'function') {
                        window.showToast('Web Server Mode saves downloads in your server workspace directory.', 'info');
                    }
                    return Promise.resolve('');
                };
            }
            if (prop === 'import_project_dialog') {
                return function () {
                    if (typeof window.showToast === 'function') {
                        window.showToast('Project ZIP import dialog is Desktop-only; upload files via the Workspace file picker.', 'info');
                    }
                    return Promise.resolve({ cancelled: true });
                };
            }
            if (prop === 'pick_bug_report_attachments') {
                return function () {
                    if (typeof window.showToast === 'function') {
                        window.showToast('OS attachment picker is Desktop-only in Web Mode.', 'info');
                    }
                    return Promise.resolve({ status: 'cancelled', files: [] });
                };
            }
            if (prop === 'open_telemetry_dashboard') {
                return function () {
                    window.open('/static/telemetry_dashboard.html', '_blank', 'noopener');
                    return Promise.resolve({ status: 'opened' });
                };
            }
            if (prop === 'close_app') {
                return function () {
                    fetch('/api/auth/logout', { method: 'POST' }).catch(function () {}).finally(function () {
                        window.location.href = '/login';
                    });
                    return Promise.resolve({ status: 'logged_out' });
                };
            }

            // Standard RPC delegation to backend FastAPI server
            return async function (...args) {
                try {
                    var response = await fetch('/api/rpc/' + encodeURIComponent(prop), {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ args: args })
                    });

                    if (response.status === 401) {
                        window.location.href = '/login';
                        return null;
                    }

                    var rawText = await response.text();
                    var result = null;
                    try {
                        result = rawText ? JSON.parse(rawText) : {};
                    } catch (_parseErr) {
                        throw new Error('Server returned HTTP ' + response.status + ' (non-JSON response).');
                    }

                    if (!response.ok || !result || !result.success) {
                        var errMsg = (result && (result.error || result.detail)) || ('HTTP ' + response.status + ' RPC error');
                        console.error('[WebRPC Error in ' + prop + ']:', errMsg);
                        throw new Error(errMsg);
                    }

                    // Check if result returned an exported file path to download
                    handlePossibleExportDownload(result.data);

                    return result.data;
                } catch (err) {
                    console.error('[WebRPC Call Failed]: ' + prop, err);
                    throw err;
                }
            };
        }
    });

    function handlePossibleExportDownload(data) {
        if (!data || typeof data !== 'object') return;
        var filePath = data.file_path || data.filepath || data.path || data.zip || data.file || data.target_filepath || (data.status === 'success' && data.export_file);
        if (filePath && typeof filePath === 'string' && (filePath.endsWith('.xlsx') || filePath.endsWith('.xls') || filePath.endsWith('.csv') || filePath.endsWith('.zip') || filePath.endsWith('.parquet') || filePath.endsWith('.pdf'))) {
            triggerBrowserDownload(filePath);
        }
    }

    var _lastDownloadedPath = null;
    var _lastDownloadedTime = 0;

    function triggerBrowserDownload(filePath) {
        if (!filePath) return;
        var now = Date.now();
        // Prevent duplicate trigger within 2 seconds for identical file
        if (filePath === _lastDownloadedPath && (now - _lastDownloadedTime) < 2000) {
            return;
        }
        _lastDownloadedPath = filePath;
        _lastDownloadedTime = now;

        var cleanPath = String(filePath).trim();
        var filename = cleanPath.split(/[\\/]/).pop();
        var url = '/api/files/download?path=' + encodeURIComponent(cleanPath);

        var a = document.createElement('a');
        a.style.display = 'none';
        a.href = url;
        a.setAttribute('download', filename);
        a.setAttribute('target', '_blank');
        a.setAttribute('rel', 'noopener noreferrer');
        document.body.appendChild(a);
        a.click();
        setTimeout(function () {
            if (a.parentNode) a.parentNode.removeChild(a);
        }, 1500);
    }

    window.triggerBrowserDownload = triggerBrowserDownload;

    // ── 2. WebSocket Real-Time Event Dispatcher ─────────────────────────────
    function initWebSocket() {
        var protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        var wsUrl = protocol + '//' + window.location.host + '/ws';

        wsConnection = new WebSocket(wsUrl);

        function showConnectionStatus(connected) {
            var banner = document.getElementById('ti-connection-banner');
            if (!connected) {
                if (!banner) {
                    banner = document.createElement('div');
                    banner.id = 'ti-connection-banner';
                    banner.style.cssText = 'position:fixed;bottom:18px;left:50%;transform:translateX(-50%);z-index:999999;background:#ef4444;color:#fff;padding:8px 20px;border-radius:24px;box-shadow:0 6px 20px rgba(0,0,0,0.4);font-size:12px;font-weight:600;display:flex;align-items:center;gap:10px;font-family:Inter,sans-serif;pointer-events:none;transition:all 0.3s ease;';
                    document.body.appendChild(banner);
                }
                banner.innerHTML = '<span style="width:8px;height:8px;background:#fff;border-radius:50%;display:inline-block;animation:pulse 1s infinite;"></span> Reconnecting to Server...';
                banner.style.display = 'flex';
            } else {
                if (banner && banner.style.display !== 'none') {
                    banner.style.background = '#10b981';
                    banner.innerHTML = '✓ Reconnected to Server';
                    setTimeout(function () {
                        if (banner) banner.style.display = 'none';
                    }, 2500);
                }
            }
        }

        wsConnection.onopen = function () {
            console.log('[WebIPC] Connected to real-time server stream.');
            showConnectionStatus(true);
        };

        wsConnection.onmessage = function (event) {
            try {
                var msg = JSON.parse(event.data);
                if (msg.type === 'call') {
                    var fnName = (typeof msg.func === 'string') ? msg.func : '';
                    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(fnName) && typeof window[fnName] === 'function') {
                        if (Array.isArray(msg.args)) {
                            window[fnName].apply(window, msg.args);
                        } else {
                            window[fnName](msg.data);
                        }
                    } else {
                        console.debug('[WebIPC] Handler not found for:', fnName);
                    }
                } else if (msg.type === 'eval') {
                    console.warn('[WebIPC] Rejected raw eval frame in strict Web mode.');
                }
            } catch (err) {
                console.error('[WebIPC] Error processing message:', err, event.data);
            }
        };

        wsConnection.onclose = function () {
            console.warn('[WebIPC] WebSocket closed. Reconnecting in 3s...');
            showConnectionStatus(false);
            setTimeout(initWebSocket, 3000);
        };
    }

    // Server-wide Concurrency Governor Event Handlers
    window.onQueueWaiting = function (data) {
        var banner = document.getElementById('ti-queue-banner');
        if (!banner) {
            banner = document.createElement('div');
            banner.id = 'ti-queue-banner';
            banner.style.cssText = 'position:fixed;top:20px;right:25px;z-index:999999;background:linear-gradient(135deg,#f59e0b,#d97706);color:#fff;padding:12px 18px;border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,0.35);font-size:13px;font-weight:600;display:flex;align-items:center;gap:12px;font-family:Inter,sans-serif;animation:slideDown 0.3s ease;';
            document.body.appendChild(banner);
        }
        var ahead = data && data.waiting_ahead ? data.waiting_ahead : 1;
        var msg = (data && data.message) ? data.message : 'Server busy: job queued...';
        banner.innerHTML = '<span style="font-size:18px;">⏳</span> <div><div>' + msg + '</div><div style="font-size:11px;opacity:0.9;font-weight:400;margin-top:2px;">Auditor queue position: #' + ahead + ' (will start automatically)</div></div>';
        banner.style.display = 'flex';
    };

    window.onQueueStarted = function (data) {
        var banner = document.getElementById('ti-queue-banner');
        if (banner) {
            banner.style.background = 'linear-gradient(135deg,#10b981,#059669)';
            var msg = (data && data.message) ? data.message : 'Slot acquired! Execution beginning...';
            banner.innerHTML = '<span style="font-size:18px;">⚡</span> <div>' + msg + '</div>';
            setTimeout(function () {
                if (banner) banner.style.display = 'none';
            }, 3500);
        }
    };

    // ── 3. Authenticated User Header Injection ──────────────────────────────
    async function initUserSession() {
        try {
            var res = await fetch('/api/auth/me');
            if (res.status === 401 || res.status === 403) {
                window.location.href = '/login';
                return;
            }
            if (!res.ok) {
                // e.g. 404 when served via static/Bottle http_server in pywebview fallback
                window.isWebMode = false;
                triggerAppReady();
                return;
            }
            var data = await res.json();
            currentUserProfile = data.user;
            injectUserHeader(currentUserProfile);

            // Fetch and trigger onSettingsLoaded
            var settingsRes = await window.pywebview.api.get_settings();
            if (typeof window.onSettingsLoaded === 'function' && settingsRes) {
                if (currentUserProfile) {
                    settingsRes.username = currentUserProfile.display_name || currentUserProfile.username;
                }
                window.onSettingsLoaded(settingsRes);
                var uModal = document.getElementById('username-modal');
                if (uModal) {
                    uModal.style.display = 'none';
                }
            }
            triggerAppReady();
        } catch (err) {
            console.error('Session init error:', err);
            triggerAppReady();
        }
    }

    function injectUserHeader(user) {
        user = user || currentUserProfile || window.currentUserProfile;
        if (!user) return;
        currentUserProfile = user;
        window.currentUserProfile = user;

        // Ensure legacy floating pill is removed
        var oldPill = document.getElementById('web-user-pill-container');
        if (oldPill) oldPill.remove();

        // Hide desktop close window button in web browser mode
        var closeBtn = document.getElementById('close-btn');
        if (closeBtn) closeBtn.style.display = 'none';

        var roleTag = user.role === 'admin' 
            ? '<span class="user-role-badge" style="background: rgba(147, 51, 234, 0.25); color: #c084fc; padding: 1px 6px; border-radius: 4px; font-weight: 700; font-size: 10px; letter-spacing: 0.5px;">ADMIN</span>' 
            : '<span class="user-role-badge" style="background: rgba(37, 99, 235, 0.25); color: #60a5fa; padding: 1px 6px; border-radius: 4px; font-weight: 700; font-size: 10px; letter-spacing: 0.5px;">AUDITOR</span>';

        var adminLink = user.role === 'admin' 
            ? '<a href="/admin" class="btn btn-secondary btn-sm web-admin-btn" style="display:inline-flex; align-items:center; gap:5px; font-size:12px; padding:4px 9px; border-radius:6px; text-decoration:none; white-space:nowrap; font-weight:500;">⚙️ Manage Users</a>' 
            : '';

        var storageBtn = '<button class="web-storage-btn btn btn-secondary btn-sm" style="display:inline-flex; align-items:center; gap:5px; font-size:12px; padding:4px 9px; border-radius:6px; cursor:pointer; white-space:nowrap; font-weight:500;" title="Manage workspace storage and team dossiers">💾 Storage</button>';
        var passwordBtn = '<button class="web-password-btn btn btn-secondary btn-sm" style="display:inline-flex; align-items:center; gap:5px; font-size:12px; padding:4px 9px; border-radius:6px; cursor:pointer; white-space:nowrap; font-weight:500;" title="Change your password">🔑 Password</button>';

        var userHtml = 
            '<div class="topbar-user-pill" style="background: rgba(255, 255, 255, 0.05); border: 1px solid var(--border-color); padding: 4px 10px; border-radius: 20px; color: var(--text-primary); display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap;">' +
                '<span>👤 ' + escapeHtml(user.display_name || user.username) + '</span>' +
                roleTag +
            '</div>' +
            storageBtn +
            passwordBtn +
            adminLink +
            '<button class="web-logout-btn btn btn-secondary btn-sm" style="color: #fca5a5; font-size: 12px; padding: 4px 10px; border-radius: 6px; cursor: pointer; white-space: nowrap; font-weight: 500;">Sign Out</button>';

        // 1. Populate inside Topbar Actions (in-flow flex item, zero overlap)
                // Show/hide dedicated Admin Console navigation button
        var adminNav = document.getElementById('nav-admin-console');
        if (adminNav) {
            adminNav.style.display = (user.role === 'admin') ? 'flex' : 'none';
        }
        var settingsAdminCard = document.getElementById('settings-admin-card');
        if (settingsAdminCard) {
            settingsAdminCard.style.display = (user.role === 'admin') ? 'block' : 'none';
        }

        var topbarUserArea = document.getElementById('topbar-user-area');
        if (topbarUserArea) {
            topbarUserArea.innerHTML = userHtml;
        }

        // 2. Populate inside Home screen container if present
        var homeUserArea = document.getElementById('home-user-area');
        if (homeUserArea) {
            homeUserArea.innerHTML = userHtml;
        }

        // 3. Update sidebar username with role
        var sideUser = document.getElementById('sidebar-username');
        if (sideUser) {
            sideUser.textContent = (user.display_name || user.username) + (user.role === 'admin' ? ' (Admin)' : ' (Auditor)');
        }

        // 4. Populate sidebar persistent user controls
        var sidebarUserControls = document.getElementById('sidebar-user-controls');
        if (sidebarUserControls) {
            var sidebarAdminBtn = user.role === 'admin'
                ? '<a href="/admin" class="btn btn-secondary btn-sm" style="font-size:11px; padding:3px 7px; border-radius:6px; text-decoration:none; display:inline-flex; align-items:center;" title="Manage Users">⚙️ Users</a>'
                : '';
            sidebarUserControls.innerHTML = 
                '<div style="display:flex; gap:6px; width:100%; align-items:center;">' +
                    '<button class="web-storage-btn btn btn-secondary btn-sm" style="flex:1; justify-content:center; font-size:11px; padding:3px 6px; border-radius:6px; cursor:pointer;" title="Workspace Storage">💾 Storage</button>' +
                    '<button class="web-password-btn btn btn-secondary btn-sm" style="font-size:11px; padding:3px 7px; border-radius:6px; cursor:pointer;" title="Change Password">🔑</button>' +
                    sidebarAdminBtn +
                    '<button class="web-logout-btn btn btn-secondary btn-sm" style="color:#fca5a5; font-size:11px; padding:3px 7px; border-radius:6px; cursor:pointer;" title="Sign Out">Sign Out</button>' +
                '</div>';
        }

        // Bind storage events
        document.querySelectorAll('.web-storage-btn').forEach(function (btn) {
            btn.onclick = openWorkspaceStorageModal;
        });

        // Bind password change events
        document.querySelectorAll('.web-password-btn').forEach(function (btn) {
            btn.onclick = openChangePasswordModal;
        });

        // Bind logout events
        document.querySelectorAll('.web-logout-btn').forEach(function (btn) {
            btn.onclick = async function () {
                try {
                    await fetch('/api/auth/logout', { method: 'POST' });
                } catch (e) {}
                window.location.href = '/login';
            };
        });
    }

    function openChangePasswordModal() {
        var existing = document.getElementById('change-password-modal');
        if (existing) existing.remove();

        var modal = document.createElement('div');
        modal.id = 'change-password-modal';
        modal.style.cssText = 'position:fixed; top:0; left:0; width:100%; height:100%; background:rgba(0,0,0,0.65); backdrop-filter:blur(6px); z-index:99999; display:flex; align-items:center; justify-content:center;';
        modal.innerHTML = 
            '<div style="background:#18181b; border:1px solid #3f3f46; border-radius:12px; width:420px; max-width:92vw; padding:24px; box-shadow:0 20px 40px rgba(0,0,0,0.6); color:#f4f4f5; font-family:inherit;">' +
                '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:18px;">' +
                    '<div style="display:flex; align-items:center; gap:8px;">' +
                        '<span style="font-size:20px;">🔑</span>' +
                        '<h3 style="margin:0; font-size:16px; font-weight:600; color:#fafafa;">Change Password</h3>' +
                    '</div>' +
                    '<button id="close-change-pwd-btn" style="background:transparent; border:none; color:#a1a1aa; font-size:20px; cursor:pointer; line-height:1;">&times;</button>' +
                '</div>' +
                '<div id="change-pwd-msg" style="display:none; padding:10px 12px; border-radius:6px; font-size:12px; margin-bottom:14px;"></div>' +
                '<form id="change-pwd-form" style="display:flex; flex-direction:column; gap:14px;">' +
                    '<div>' +
                        '<label style="display:block; font-size:12px; font-weight:500; color:#a1a1aa; margin-bottom:5px;">Current Password</label>' +
                        '<input type="password" id="current-pwd-input" required autocomplete="current-password" placeholder="Enter your current password" style="width:100%; box-sizing:border-box; padding:9px 12px; background:#27272a; border:1px solid #3f3f46; border-radius:6px; color:#fafafa; font-size:13px; outline:none;">' +
                    '</div>' +
                    '<div>' +
                        '<label style="display:block; font-size:12px; font-weight:500; color:#a1a1aa; margin-bottom:5px;">New Password</label>' +
                        '<input type="password" id="new-pwd-input" required minlength="6" autocomplete="new-password" placeholder="At least 6 characters" style="width:100%; box-sizing:border-box; padding:9px 12px; background:#27272a; border:1px solid #3f3f46; border-radius:6px; color:#fafafa; font-size:13px; outline:none;">' +
                    '</div>' +
                    '<div>' +
                        '<label style="display:block; font-size:12px; font-weight:500; color:#a1a1aa; margin-bottom:5px;">Confirm New Password</label>' +
                        '<input type="password" id="confirm-pwd-input" required minlength="6" autocomplete="new-password" placeholder="Re-enter new password" style="width:100%; box-sizing:border-box; padding:9px 12px; background:#27272a; border:1px solid #3f3f46; border-radius:6px; color:#fafafa; font-size:13px; outline:none;">' +
                    '</div>' +
                    '<div style="display:flex; justify-content:flex-end; gap:10px; margin-top:10px;">' +
                        '<button type="button" id="cancel-change-pwd-btn" class="btn btn-secondary btn-sm" style="padding:7px 14px; border-radius:6px; font-size:13px; cursor:pointer;">Cancel</button>' +
                        '<button type="submit" id="submit-change-pwd-btn" class="btn btn-primary btn-sm" style="padding:7px 16px; border-radius:6px; font-size:13px; font-weight:600; cursor:pointer; background:#2563eb; color:#fff; border:none;">Update Password</button>' +
                    '</div>' +
                '</form>' +
            '</div>';

        document.body.appendChild(modal);

        var close = function () { modal.remove(); };
        document.getElementById('close-change-pwd-btn').onclick = close;
        document.getElementById('cancel-change-pwd-btn').onclick = close;
        modal.onclick = function (e) { if (e.target === modal) close(); };

        var form = document.getElementById('change-pwd-form');
        var msgBox = document.getElementById('change-pwd-msg');
        var curInput = document.getElementById('current-pwd-input');
        var newInput = document.getElementById('new-pwd-input');
        var confInput = document.getElementById('confirm-pwd-input');
        var submitBtn = document.getElementById('submit-change-pwd-btn');

        curInput.focus();

        form.onsubmit = async function (e) {
            e.preventDefault();
            var curPwd = curInput.value;
            var newPwd = newInput.value;
            var confPwd = confInput.value;

            msgBox.style.display = 'none';

            if (!curPwd) {
                showMsg('Please enter your current password.', true);
                return;
            }
            if (!newPwd || newPwd.length < 6) {
                showMsg('New password must be at least 6 characters long.', true);
                return;
            }
            if (newPwd !== confPwd) {
                showMsg('New passwords do not match. Please verify.', true);
                return;
            }

            submitBtn.disabled = true;
            submitBtn.textContent = 'Updating...';

            try {
                var res = await fetch('/api/auth/change_password', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        current_password: curPwd,
                        new_password: newPwd
                    })
                });
                var data = await res.json();
                if (!res.ok || data.error) {
                    showMsg(data.error || 'Failed to update password.', true);
                    submitBtn.disabled = false;
                    submitBtn.textContent = 'Update Password';
                } else {
                    showMsg('Password changed successfully!', false);
                    submitBtn.textContent = 'Saved!';
                    setTimeout(function () {
                        close();
                        if (typeof showToast === 'function') {
                            showToast('Password updated successfully!', 'success');
                        }
                    }, 1200);
                }
            } catch (err) {
                showMsg('Network error: ' + err.message, true);
                submitBtn.disabled = false;
                submitBtn.textContent = 'Update Password';
            }
        };

        function showMsg(text, isError) {
            msgBox.textContent = text;
            msgBox.style.display = 'block';
            if (isError) {
                msgBox.style.background = 'rgba(239, 68, 68, 0.15)';
                msgBox.style.color = '#fca5a5';
                msgBox.style.border = '1px solid rgba(239, 68, 68, 0.3)';
            } else {
                msgBox.style.background = 'rgba(16, 185, 129, 0.15)';
                msgBox.style.color = '#6ee7b7';
                msgBox.style.border = '1px solid rgba(16, 185, 129, 0.3)';
            }
        }
    }
    window.openChangePasswordModal = openChangePasswordModal;

    // Export globally for home.js and app.js
    window.injectUserHeader = injectUserHeader;

    // Continuous safety watchdog to guarantee user controls NEVER disappear
    var _isInjectingUserControls = false;
    function ensureUserControls() {
        if (_isInjectingUserControls) return;
        var user = currentUserProfile || window.currentUserProfile;
        if (!user) return;

        var homeArea = document.getElementById('home-user-area');
        var topbarArea = document.getElementById('topbar-user-area');
        var sideArea = document.getElementById('sidebar-user-controls');

        var needsHome = homeArea && homeArea.children.length === 0;
        var needsTopbar = topbarArea && topbarArea.children.length === 0;
        var needsSide = sideArea && sideArea.children.length === 0;

        if (needsHome || needsTopbar || needsSide) {
            _isInjectingUserControls = true;
            try {
                injectUserHeader(user);
            } finally {
                _isInjectingUserControls = false;
            }
        }
    }
    window.ensureUserControls = ensureUserControls;

    // Attach DOM MutationObserver to guard against any async panel innerHTML wipeouts
    if (typeof MutationObserver !== 'undefined') {
        var _domObserver = new MutationObserver(function () {
            ensureUserControls();
        });
        if (document.body) {
            _domObserver.observe(document.body, { childList: true, subtree: true });
        } else {
            window.addEventListener('DOMContentLoaded', function () {
                if (document.body) {
                    _domObserver.observe(document.body, { childList: true, subtree: true });
                }
            });
        }
    }

    // Safety watchdog timer: checks frequently at boot, then relaxes to 2s
    var _watchdogCount = 0;
    var _watchdogInterval = setInterval(function () {
        ensureUserControls();
        _watchdogCount++;
        if (_watchdogCount > 15) {
            clearInterval(_watchdogInterval);
            setInterval(ensureUserControls, 2000);
        }
    }, 400);

    function escapeHtml(str) {
        if (!str) return '';
        return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // ── 4. Unified Web File & Folder Selection Modal ─────────────────────────
    var activeFileModalResolve = null;
    var activeModalOptions = null;
    var stagedUploadedFiles = [];
    var stagedUploadedFolders = [];
    var stagedPrimaryFolder = null;

    function createWebFileModalDOM() {
        if (document.getElementById('web-file-modal')) return;

        var modal = document.createElement('div');
        modal.id = 'web-file-modal';
        modal.style.cssText = 'display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.75); backdrop-filter: blur(4px); z-index: 100000; align-items: center; justify-content: center; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;';

        modal.innerHTML = 
            '<div style="background: #18181b; border: 1px solid #3f3f46; border-radius: 14px; width: 90%; max-width: 720px; max-height: 85vh; display: flex; flex-direction: column; box-shadow: 0 25px 50px rgba(0,0,0,0.6); overflow: hidden;">' +
                // Modal Header
                '<div style="padding: 18px 24px; border-bottom: 1px solid #27272a; display: flex; align-items: center; justify-content: space-between;">' +
                    '<div id="webFileModalTitle" style="font-size: 16px; font-weight: 700; color: #fafafa;">Select Treasury Files or Folder</div>' +
                    '<button id="webFileModalClose" style="background: none; border: none; color: #71717a; font-size: 20px; cursor: pointer;">✕</button>' +
                '</div>' +

                // Navigation Tabs
                '<div style="display: flex; border-bottom: 1px solid #27272a; background: #09090b;">' +
                    '<button id="webTabBtnUpload" style="flex: 1; padding: 12px; background: #18181b; border: none; color: #2563eb; font-weight: 600; border-bottom: 2px solid #2563eb; cursor: pointer; font-size: 13px;">📤 Upload Files or Folder from Computer</button>' +
                    '<button id="webTabBtnServer" style="flex: 1; padding: 12px; background: transparent; border: none; color: #a1a1aa; font-weight: 500; cursor: pointer; font-size: 13px;">🗄️ Select from Server Storage</button>' +
                '</div>' +

                // Tab 1: Upload Files
                '<div id="webTabUploadContent" style="padding: 24px; flex: 1; overflow-y: auto;">' +
                    '<div id="webDropZone" style="border: 2px dashed #3f3f46; border-radius: 12px; padding: 28px 20px; text-align: center; cursor: pointer; transition: all 0.2s; background: rgba(39, 39, 42, 0.4);">' +
                        '<div style="font-size: 36px; margin-bottom: 8px;">📂</div>' +
                        '<div style="font-size: 15px; font-weight: 600; color: #fafafa; margin-bottom: 4px;">Drag &amp; Drop files or entire folders here</div>' +
                        '<div style="font-size: 12px; color: #71717a; margin-bottom: 16px;">Supports nested subfolders containing Excel (.xlsx, .xls), CSV, or SQLite files</div>' +
                        '<div style="display: flex; gap: 12px; justify-content: center; flex-wrap: wrap;">' +
                            '<button type="button" id="webBrowseFilesBtn" style="padding: 9px 18px; border-radius: 8px; background: #2563eb; color: #ffffff; border: none; font-size: 13px; font-weight: 600; cursor: pointer;">📄 Choose Files</button>' +
                            '<button type="button" id="webBrowseFolderBtn" style="padding: 9px 18px; border-radius: 8px; background: #27272a; border: 1px solid #3f3f46; color: #fafafa; font-size: 13px; font-weight: 600; cursor: pointer;">📁 Choose Entire Folder (with Subfolders)</button>' +
                        '</div>' +
                        '<input type="file" id="webFileInput" multiple accept=".xlsx,.xls,.csv,.db" style="display: none;">' +
                        '<input type="file" id="webFolderInput" webkitdirectory directory multiple style="display: none;">' +
                    '</div>' +
                    '<div id="webUploadProgressArea" style="margin-top: 16px; display: none;">' +
                        '<div style="display: flex; justify-content: space-between; font-size: 12px; color: #a1a1aa; margin-bottom: 6px;">' +
                            '<span id="webUploadStatusText">Uploading files...</span>' +
                            '<span id="webUploadPercent">0%</span>' +
                        '</div>' +
                        '<div style="width: 100%; height: 6px; background: #27272a; border-radius: 3px; overflow: hidden;">' +
                            '<div id="webUploadProgressBar" style="width: 0%; height: 100%; background: #2563eb; transition: width 0.2s;"></div>' +
                        '</div>' +
                    '</div>' +
                    '<div id="webUploadedFilesList" style="margin-top: 16px;"></div>' +
                '</div>' +

                // Tab 2: Server Storage
                '<div id="webTabServerContent" style="padding: 16px 20px; flex: 1; overflow-y: auto; display: none;">' +
                    // Quick location shortcuts
                    '<div style="display: flex; gap: 8px; align-items: center; margin-bottom: 12px; flex-wrap: wrap;">' +
                        '<span style="font-size: 11px; font-weight: 600; color: #a1a1aa; text-transform: uppercase;">Host PC Locations:</span>' +
                        '<button type="button" class="web-quick-loc-btn" data-path="D:\\POL ANALYSIS" style="padding: 5px 12px; border-radius: 6px; background: rgba(59, 130, 246, 0.15); border: 1px solid rgba(59, 130, 246, 0.4); color: #60a5fa; font-size: 12px; font-weight: 600; cursor: pointer;">📁 D:\\POL ANALYSIS</button>' +
                        '<button type="button" class="web-quick-loc-btn" data-path="D:\\COMPAY" style="padding: 5px 12px; border-radius: 6px; background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.4); color: #34d399; font-size: 12px; font-weight: 600; cursor: pointer;">📁 D:\\COMPAY</button>' +
                        '<button type="button" class="web-quick-loc-btn" data-path="" style="padding: 5px 10px; border-radius: 6px; background: #27272a; border: 1px solid #3f3f46; color: #fafafa; font-size: 12px; cursor: pointer;">🏠 Roots</button>' +
                        '<button id="webRefreshServerFiles" style="margin-left: auto; background: #27272a; border: 1px solid #3f3f46; color: #a1a1aa; padding: 4px 10px; border-radius: 6px; font-size: 11px; cursor: pointer;">🔄 Refresh</button>' +
                    '</div>' +

                    // Current path bar, navigation, and folder selection action
                    '<div style="background: #09090b; border: 1px solid #27272a; border-radius: 8px; padding: 8px 12px; margin-bottom: 10px; display: flex; align-items: center; justify-content: space-between; gap: 10px;">' +
                        '<div style="display: flex; align-items: center; gap: 8px; overflow: hidden; flex: 1;">' +
                            '<button id="webServerUpBtn" style="display: none; background: #27272a; border: 1px solid #3f3f46; color: #fafafa; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; cursor: pointer;">⬆ Up</button>' +
                            '<span id="webServerCurrentPath" style="font-family: monospace; font-size: 12px; color: #e4e4e7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">Host PC Server Locations</span>' +
                        '</div>' +
                        '<button id="webSelectCurrentFolderBtn" style="display: none; white-space: nowrap; background: #2563eb; border: none; color: #ffffff; padding: 5px 12px; border-radius: 6px; font-size: 11px; font-weight: 600; cursor: pointer;">📁 Select This Entire Folder</button>' +
                    '</div>' +

                    // Search and filter input
                    '<div style="margin-bottom: 10px;">' +
                        '<input type="text" id="webServerSearchInput" placeholder="🔍 Filter subfolders and files in current view..." style="width: 100%; box-sizing: border-box; background: #09090b; border: 1px solid #27272a; border-radius: 6px; padding: 7px 12px; color: #fafafa; font-size: 12px; outline: none;">' +
                    '</div>' +

                    // File and folder list
                    '<div id="webServerFilesList" style="max-height: 270px; overflow-y: auto; border: 1px solid #27272a; border-radius: 8px; background: #18181b;">' +
                        '<div style="padding: 24px; text-align: center; color: #71717a; font-size: 13px;">Loading server locations...</div>' +
                    '</div>' +
                '</div>' +

                // Modal Footer
                '<div style="padding: 16px 24px; border-top: 1px solid #27272a; background: #09090b; display: flex; justify-content: flex-end; gap: 10px;">' +
                    '<button id="webFileModalCancel" style="padding: 8px 16px; border-radius: 8px; border: 1px solid #3f3f46; background: #27272a; color: #fafafa; font-size: 13px; font-weight: 600; cursor: pointer;">Cancel</button>' +
                    '<button id="webFileModalConfirm" style="padding: 8px 20px; border-radius: 8px; border: none; background: #2563eb; color: #ffffff; font-size: 13px; font-weight: 600; cursor: pointer;">Apply Selected (0)</button>' +
                '</div>' +
            '</div>';

        document.body.appendChild(modal);

        // Bind events
        document.getElementById('webFileModalClose').onclick = closeWebFileSelector;
        document.getElementById('webFileModalCancel').onclick = closeWebFileSelector;

        var tabUpload = document.getElementById('webTabBtnUpload');
        var tabServer = document.getElementById('webTabBtnServer');
        var viewUpload = document.getElementById('webTabUploadContent');
        var viewServer = document.getElementById('webTabServerContent');

        tabUpload.onclick = function () {
            tabUpload.style.color = '#2563eb';
            tabUpload.style.borderBottom = '2px solid #2563eb';
            tabUpload.style.background = '#18181b';
            tabServer.style.color = '#a1a1aa';
            tabServer.style.borderBottom = 'none';
            tabServer.style.background = 'transparent';
            viewUpload.style.display = 'block';
            viewServer.style.display = 'none';
        };

        tabServer.onclick = function () {
            tabServer.style.color = '#2563eb';
            tabServer.style.borderBottom = '2px solid #2563eb';
            tabServer.style.background = '#18181b';
            tabUpload.style.color = '#a1a1aa';
            tabUpload.style.borderBottom = 'none';
            tabUpload.style.background = 'transparent';
            viewServer.style.display = 'block';
            viewUpload.style.display = 'none';
            browseServerDirectory(currentServerBrowsePath || '');
        };

        document.querySelectorAll('.web-quick-loc-btn').forEach(function (btn) {
            btn.onclick = function () {
                var p = btn.getAttribute('data-path') || '';
                browseServerDirectory(p);
            };
        });

        document.getElementById('webRefreshServerFiles').onclick = function () {
            browseServerDirectory(currentServerBrowsePath || '');
        };

        document.getElementById('webServerUpBtn').onclick = function () {
            browseServerDirectory(currentServerParentPath || '');
        };

        document.getElementById('webSelectCurrentFolderBtn').onclick = function () {
            if (currentServerBrowsePath) {
                // Ensure current folder is staged/selected
                var isChecked = document.querySelector('.web-file-checkbox[data-path="' + CSS.escape(currentServerBrowsePath) + '"]');
                if (!isChecked) {
                    // Create simulated selection
                    stagedPrimaryFolder = currentServerBrowsePath;
                    if (!stagedUploadedFolders.includes(currentServerBrowsePath)) {
                        stagedUploadedFolders.push(currentServerBrowsePath);
                    }
                }
                // Automatically confirm selection
                document.getElementById('webFileModalConfirm').click();
            }
        };

        document.getElementById('webServerSearchInput').oninput = function (e) {
            var q = e.target.value;
            if (currentServerData) {
                renderServerBrowserItems(currentServerData.folders || [], currentServerData.files || [], q);
            }
        };

        var dropZone = document.getElementById('webDropZone');
        var fileInput = document.getElementById('webFileInput');
        var folderInput = document.getElementById('webFolderInput');
        var btnFiles = document.getElementById('webBrowseFilesBtn');
        var btnFolder = document.getElementById('webBrowseFolderBtn');

        btnFiles.onclick = function (e) { e.stopPropagation(); fileInput.click(); };
        btnFolder.onclick = function (e) { e.stopPropagation(); folderInput.click(); };

        dropZone.onclick = function () {
            if (activeModalOptions && activeModalOptions.folderMode) {
                folderInput.click();
            } else {
                fileInput.click();
            }
        };

        dropZone.ondragover = function (e) {
            e.preventDefault();
            dropZone.style.borderColor = '#2563eb';
            dropZone.style.background = 'rgba(37, 99, 235, 0.1)';
        };

        dropZone.ondragleave = function () {
            dropZone.style.borderColor = '#3f3f46';
            dropZone.style.background = 'rgba(39, 39, 42, 0.4)';
        };

        dropZone.ondrop = async function (e) {
            e.preventDefault();
            dropZone.style.borderColor = '#3f3f46';
            dropZone.style.background = 'rgba(39, 39, 42, 0.4)';
            var extracted = await getFilesFromDataTransfer(e.dataTransfer);
            if (extracted && extracted.length > 0) {
                handleFileUpload(extracted);
            }
        };

        fileInput.onchange = function () {
            if (fileInput.files && fileInput.files.length > 0) {
                handleFileUpload(fileInput.files);
            }
        };

        folderInput.onchange = function () {
            if (folderInput.files && folderInput.files.length > 0) {
                handleFileUpload(folderInput.files);
            }
        };

        var refreshBtn = document.getElementById('webRefreshServerFiles');
        if (refreshBtn) {
            refreshBtn.onclick = function () {
                browseServerDirectory(currentServerBrowsePath || '');
            };
        }

        document.getElementById('webFileModalConfirm').onclick = async function () {
            var selectedFilesOnly = [];
            var selectedFolders = [];
            var checked = document.querySelectorAll('.web-file-checkbox:checked');
            checked.forEach(function (cb) {
                var p = cb.getAttribute('data-path');
                if (cb.getAttribute('data-is-folder') === 'true') {
                    selectedFolders.push(p);
                } else {
                    selectedFilesOnly.push(p);
                }
            });

            if (activeFileModalResolve) {
                if (activeModalOptions && activeModalOptions.folderMode) {
                    // Folder mode (select_folder)
                    if (selectedFolders.length > 0) {
                        activeFileModalResolve(selectedFolders.length === 1 ? selectedFolders[0] : selectedFolders);
                    } else if (stagedPrimaryFolder) {
                        activeFileModalResolve(stagedPrimaryFolder);
                    } else if (selectedFilesOnly.length > 0) {
                        activeFileModalResolve(selectedFilesOnly);
                    } else {
                        activeFileModalResolve(null);
                    }
                } else {
                    // File mode (select_files / select_excel_file)
                    var filesToReturn = selectedFilesOnly.slice();
                    // If user only checked or uploaded a folder while in file mode, auto-expand to contained Excel files
                    if (filesToReturn.length === 0 && (selectedFolders.length > 0 || stagedPrimaryFolder)) {
                        var targetF = selectedFolders.length > 0 ? selectedFolders[0] : stagedPrimaryFolder;
                        try {
                            var expanded = await window.pywebview.api.get_excel_files_in_folder(targetF);
                            if (expanded && expanded.length > 0) {
                                filesToReturn = expanded;
                            }
                        } catch (e) {
                            console.error('Error auto-expanding folder files:', e);
                        }
                    }
                    if (activeModalOptions && activeModalOptions.multiple === false) {
                        activeFileModalResolve(filesToReturn.length > 0 ? filesToReturn[0] : null);
                    } else {
                        activeFileModalResolve(filesToReturn);
                    }
                }
                activeFileModalResolve = null;
            }
            document.getElementById('web-file-modal').style.display = 'none';
        };
    }

    async function getFilesFromDataTransfer(dataTransfer) {
        if (!dataTransfer) return [];
        var items = dataTransfer.items;
        if (!items || items.length === 0) {
            return Array.from(dataTransfer.files || []);
        }

        var files = [];

        async function traverseEntry(entry, path) {
            path = path || '';
            if (entry.isFile) {
                return new Promise(function (resolve) {
                    entry.file(function (file) {
                        try {
                            file.fullRelativePath = path ? (path + '/' + file.name) : file.name;
                        } catch (e) {}
                        files.push(file);
                        resolve();
                    }, function () { resolve(); });
                });
            } else if (entry.isDirectory) {
                var dirReader = entry.createReader();
                return new Promise(function (resolve) {
                    function readNextEntries() {
                        dirReader.readEntries(async function (entries) {
                            if (!entries || entries.length === 0) {
                                resolve();
                            } else {
                                for (var i = 0; i < entries.length; i++) {
                                    await traverseEntry(entries[i], path ? (path + '/' + entry.name) : entry.name);
                                }
                                readNextEntries();
                            }
                        }, function () { resolve(); });
                    }
                    readNextEntries();
                });
            }
        }

        for (var i = 0; i < items.length; i++) {
            var item = items[i];
            if (item.webkitGetAsEntry) {
                var entry = item.webkitGetAsEntry();
                if (entry) {
                    await traverseEntry(entry);
                    continue;
                }
            }
            if (item.kind === 'file') {
                var f = item.getAsFile();
                if (f) files.push(f);
            }
        }
        return files;
    }

    function uploadFilesWithProgress(formData, onProgress) {
        return new Promise(function (resolve, reject) {
            var xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/files/upload', true);
            xhr.withCredentials = true;
            xhr.timeout = 1800000; // 30 minutes for large batches
            xhr.upload.onprogress = function (e) {
                if (e.lengthComputable && onProgress) {
                    var pct = Math.round((e.loaded / e.total) * 100);
                    onProgress(pct, e.loaded, e.total);
                }
            };
            xhr.onload = function () {
                if (xhr.status >= 200 && xhr.status < 300) {
                    try {
                        resolve(JSON.parse(xhr.responseText));
                    } catch (e) {
                        reject(new Error('Invalid response from server'));
                    }
                } else {
                    var detail = '';
                    try {
                        var errJson = JSON.parse(xhr.responseText);
                        detail = errJson.error || errJson.detail || '';
                    } catch (e) {}
                    var msg = detail ? ('Upload rejected: ' + detail) : ('Upload failed with status ' + xhr.status);
                    reject(new Error(msg));
                }
            };
            xhr.onerror = function () {
                var hint = xhr.status ? (' (Status code: ' + xhr.status + ')') : ' (Network connection dropped, preflight blocked, or server unreachable)';
                reject(new Error('Network error during upload' + hint));
            };
            xhr.ontimeout = function () {
                reject(new Error('Upload timed out after 30 minutes'));
            };
            xhr.send(formData);
        });
    }

    async function handleFileUpload(files) {
        if (!files || files.length === 0) return;

        var progressArea = document.getElementById('webUploadProgressArea');
        var progressBar = document.getElementById('webUploadProgressBar');
        var percentText = document.getElementById('webUploadPercent');
        var statusText = document.getElementById('webUploadStatusText');

        var validFiles = [];
        for (var i = 0; i < files.length; i++) {
            var n = files[i].name;
            if (n.startsWith('~$') || n.startsWith('.')) continue; // ignore temporary/hidden files
            validFiles.push(files[i]);
        }

        if (validFiles.length === 0) {
            alert('No valid audit files found to upload.');
            return;
        }

        progressArea.style.display = 'block';
        statusText.textContent = 'Preparing ' + validFiles.length + ' file(s) for upload...';
        progressBar.style.width = '2%';
        percentText.textContent = '2%';

        // Split valid files into manageable batches (max 15 files or 25 MB per batch)
        var BATCH_FILE_LIMIT = 15;
        var BATCH_SIZE_LIMIT = 25 * 1024 * 1024; // 25 MB
        var batches = [];
        var curBatch = [];
        var curBytes = 0;

        for (var k = 0; k < validFiles.length; k++) {
            var file = validFiles[k];
            var fSize = file.size || 0;
            if (curBatch.length > 0 && (curBatch.length >= BATCH_FILE_LIMIT || (curBytes + fSize > BATCH_SIZE_LIMIT))) {
                batches.push(curBatch);
                curBatch = [];
                curBytes = 0;
            }
            curBatch.push(file);
            curBytes += fSize;
        }
        if (curBatch.length > 0) {
            batches.push(curBatch);
        }

        var totalBatches = batches.length;
        var totalUploadedCount = 0;

        try {
            for (var b = 0; b < totalBatches; b++) {
                var currentBatchFiles = batches[b];
                var formData = new FormData();
                for (var j = 0; j < currentBatchFiles.length; j++) {
                    formData.append('files', currentBatchFiles[j]);
                    var rel = currentBatchFiles[j].webkitRelativePath || currentBatchFiles[j].fullRelativePath || currentBatchFiles[j].name;
                    formData.append('paths', rel);
                }

                var batchLabel = totalBatches > 1 ? (' (Batch ' + (b + 1) + '/' + totalBatches + ')') : '';
                statusText.textContent = 'Uploading ' + validFiles.length + ' file(s)' + batchLabel + '...';

                var data = await uploadFilesWithProgress(formData, function (pct) {
                    var overallPct = Math.round(((b + (pct / 100)) / totalBatches) * 100);
                    progressBar.style.width = Math.min(overallPct, 99) + '%';
                    percentText.textContent = Math.min(overallPct, 99) + '%';
                    statusText.textContent = 'Uploading' + batchLabel + ' (' + pct + '%)...';
                });

                if (data.success && data.files) {
                    if (data.folder_path && !stagedPrimaryFolder) {
                        stagedPrimaryFolder = data.folder_path;
                    }
                    if (data.folders) {
                        data.folders.forEach(function (fdr) {
                            if (!stagedUploadedFolders.includes(fdr)) {
                                stagedUploadedFolders.push(fdr);
                            }
                        });
                    }

                    data.files.forEach(function (f) {
                        stagedUploadedFiles.push(f);
                        totalUploadedCount++;
                    });
                    renderUploadedFilesList();
                } else {
                    throw new Error(data.error || 'Server error on batch ' + (b + 1));
                }
            }

            progressBar.style.width = '100%';
            percentText.textContent = '100%';
            statusText.textContent = 'Upload complete (' + totalUploadedCount + ' files ready across folders)';
        } catch (err) {
            alert('Upload failed: ' + err.message);
            statusText.textContent = 'Upload error: ' + err.message;
        }
    }

    function renderUploadedFilesList() {
        var container = document.getElementById('webUploadedFilesList');
        if (!container) return;

        container.innerHTML = '<div style="font-size: 12px; color: #a1a1aa; margin-bottom: 8px;">Uploaded Files &amp; Folders Ready for Analysis:</div>';

        // Render detected folder banner if present
        if (stagedPrimaryFolder) {
            var folderName = stagedPrimaryFolder.split(/[\\/]/).pop();
            var folderDiv = document.createElement('div');
            folderDiv.style.cssText = 'background: rgba(37, 99, 235, 0.15); border: 1px solid rgba(37, 99, 235, 0.4); border-radius: 8px; padding: 10px 14px; margin-bottom: 10px; display: flex; align-items: center; justify-content: space-between;';
            folderDiv.innerHTML = 
                '<label style="display: flex; align-items: center; gap: 8px; cursor: pointer; color: #60a5fa; font-weight: 600; font-size: 13px; margin: 0;">' +
                    '<input type="checkbox" class="web-file-checkbox" checked data-path="' + escapeHtml(stagedPrimaryFolder) + '" data-is-folder="true" onchange="updateSelectedCount()">' +
                    '<span>📁 Uploaded Folder: ' + escapeHtml(folderName) + ' (' + stagedUploadedFiles.length + ' files in subfolders)</span>' +
                '</label>' +
                '<span style="font-size: 11px; background: rgba(37, 99, 235, 0.3); color: #93c5fd; padding: 2px 8px; border-radius: 10px;">Primary Folder</span>';
            container.appendChild(folderDiv);
        }

        stagedUploadedFiles.forEach(function (f) {
            var div = document.createElement('div');
            div.style.cssText = 'display: flex; align-items: center; justify-content: space-between; padding: 8px 12px; background: #27272a; border-radius: 6px; margin-bottom: 6px; font-size: 13px;';
            div.innerHTML = 
                '<label style="display: flex; align-items: center; gap: 8px; cursor: pointer; color: #fafafa; margin: 0;">' +
                    '<input type="checkbox" class="web-file-checkbox" checked data-path="' + escapeHtml(f.path) + '" onchange="updateSelectedCount()">' +
                    '<span>📄 ' + escapeHtml(f.rel_path || f.name) + '</span>' +
                '</label>' +
                '<span style="color: #71717a; font-size: 11px;">' + escapeHtml(f.size_str) + '</span>';
            container.appendChild(div);
        });

        updateSelectedCount();
    }

    var currentServerBrowsePath = '';
    var currentServerParentPath = null;
    var currentServerData = null;

    async function browseServerDirectory(targetPath) {
        var container = document.getElementById('webServerFilesList');
        var pathDisplay = document.getElementById('webServerCurrentPath');
        var upBtn = document.getElementById('webServerUpBtn');
        var selectFolderBtn = document.getElementById('webSelectCurrentFolderBtn');
        var searchInput = document.getElementById('webServerSearchInput');

        if (searchInput) searchInput.value = '';
        if (container) {
            container.innerHTML = '<div style="padding: 24px; text-align: center; color: #71717a; font-size: 13px;">Scanning host directory...</div>';
        }

        try {
            var url = '/api/files/browse_server_dir' + (targetPath ? ('?path=' + encodeURIComponent(targetPath)) : '');
            var res = await fetch(url).then(r => r.json());

            if (!res.success) {
                container.innerHTML = '<div style="padding: 24px; text-align: center; color: #ef4444; font-size: 13px;">' + escapeHtml(res.error || 'Failed to open directory') + '</div>';
                return;
            }

            currentServerData = res;
            currentServerBrowsePath = res.current_path || '';
            currentServerParentPath = res.parent_path;

            if (pathDisplay) {
                pathDisplay.textContent = res.current_path ? res.current_path : 'Host PC Server Locations';
                pathDisplay.title = res.current_path || 'Roots';
            }

            if (upBtn) {
                upBtn.style.display = (res.is_root) ? 'none' : 'inline-block';
            }

            if (selectFolderBtn) {
                var isFolderMode = activeModalOptions && activeModalOptions.folderMode;
                selectFolderBtn.style.display = (res.current_path && !res.is_root && isFolderMode) ? 'inline-block' : 'none';
            }

            renderServerBrowserItems(res.folders || [], res.files || []);
        } catch (err) {
            container.innerHTML = '<div style="padding: 24px; text-align: center; color: #ef4444; font-size: 13px;">Error: ' + escapeHtml(err.message) + '</div>';
        }
    }
    window.loadServerFilesList = browseServerDirectory;

    function renderServerBrowserItems(folders, files, filterQuery) {
        var container = document.getElementById('webServerFilesList');
        if (!container) return;

        var q = (filterQuery || '').trim().toLowerCase();
        var filteredFolders = folders.filter(f => !q || f.name.toLowerCase().includes(q));
        var filteredFiles = files.filter(f => !q || f.name.toLowerCase().includes(q));

        if (filteredFolders.length === 0 && filteredFiles.length === 0) {
            var emptyMsg = q ? ('No items match filter "' + escapeHtml(q) + '"') : 'This folder is empty';
            container.innerHTML = '<div style="padding: 24px; text-align: center; color: #71717a; font-size: 13px;">' + emptyMsg + '</div>';
            return;
        }

        container.innerHTML = '';

        // Render Folders
        filteredFolders.forEach(function (fdr) {
            var div = document.createElement('div');
            div.style.cssText = 'display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; border-bottom: 1px solid #27272a; font-size: 13px; transition: background 0.15s;';
            div.onmouseover = function () { div.style.background = '#27272a'; };
            div.onmouseout = function () { div.style.background = 'transparent'; };

            var badge = fdr.type === 'host_folder' 
                ? '<span style="font-size: 10px; background: rgba(59, 130, 246, 0.2); color: #60a5fa; padding: 2px 6px; border-radius: 4px; font-weight: 600;">Host Folder</span>'
                : '<span style="font-size: 10px; background: rgba(245, 158, 11, 0.2); color: #fbbf24; padding: 2px 6px; border-radius: 4px; font-weight: 600;">Folder</span>';

            var desc = fdr.description ? ('<div style="font-size: 11px; color: #71717a; margin-top: 2px;">' + escapeHtml(fdr.description) + '</div>') : '';

            div.innerHTML = 
                '<div style="display: flex; align-items: center; gap: 10px; flex: 1; overflow: hidden;">' +
                    '<input type="checkbox" class="web-file-checkbox" data-path="' + escapeHtml(fdr.path) + '" data-is-folder="true" onchange="updateSelectedCount()">' +
                    '<div class="web-folder-nav-btn" data-path="' + escapeHtml(fdr.path) + '" style="cursor: pointer; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">' +
                        '<span style="color: #fbbf24; font-weight: 600; font-size: 13px;">📁 ' + escapeHtml(fdr.name) + '</span>' +
                        desc +
                    '</div>' +
                '</div>' +
                '<div style="display: flex; align-items: center; gap: 8px;">' +
                    badge +
                    '<button type="button" class="web-folder-open-btn" data-path="' + escapeHtml(fdr.path) + '" style="background: #27272a; border: 1px solid #3f3f46; color: #fafafa; padding: 3px 8px; border-radius: 4px; font-size: 11px; cursor: pointer;">Open ➡</button>' +
                '</div>';

            container.appendChild(div);
        });

        // Render Files
        filteredFiles.forEach(function (f) {
            var div = document.createElement('div');
            div.style.cssText = 'display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; border-bottom: 1px solid #27272a; font-size: 13px;';

            var ext = f.name.split('.').pop().toUpperCase();
            var extBadge = '<span style="font-size: 10px; background: rgba(16, 185, 129, 0.2); color: #34d399; padding: 2px 6px; border-radius: 4px; font-weight: 600;">' + ext + '</span>';

            div.innerHTML = 
                '<label style="display: flex; align-items: center; gap: 10px; cursor: pointer; color: #fafafa; margin: 0; flex: 1; overflow: hidden;">' +
                    '<input type="checkbox" class="web-file-checkbox" data-path="' + escapeHtml(f.path) + '" data-is-folder="false" onchange="updateSelectedCount()">' +
                    '<span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">📄 ' + escapeHtml(f.name) + '</span>' +
                    extBadge +
                '</label>' +
                '<span style="color: #71717a; font-size: 11px; white-space: nowrap;">' + escapeHtml(f.size_str || '') + '</span>';

            container.appendChild(div);
        });

        // Bind folder click events
        container.querySelectorAll('.web-folder-nav-btn, .web-folder-open-btn').forEach(function (el) {
            el.onclick = function (e) {
                e.stopPropagation();
                var p = el.getAttribute('data-path');
                if (p) browseServerDirectory(p);
            };
        });

        updateSelectedCount();
    }

    window.updateSelectedCount = function () {
        var count = document.querySelectorAll('.web-file-checkbox:checked').length;
        var btn = document.getElementById('webFileModalConfirm');
        if (btn) {
            btn.textContent = 'Apply Selected (' + count + ')';
            btn.disabled = count === 0;
            btn.style.opacity = count === 0 ? '0.5' : '1';
        }
    };

    function openWebFileSelectorModal(options) {
        createWebFileModalDOM();
        activeModalOptions = options || {};
        if (activeModalOptions.title) {
            document.getElementById('webFileModalTitle').textContent = activeModalOptions.title;
        }

        // Reset staged files for this fresh modal session
        stagedUploadedFiles = [];
        stagedUploadedFolders = [];
        stagedPrimaryFolder = null;
        var upList = document.getElementById('webUploadedFilesList');
        if (upList) upList.innerHTML = '';
        var prog = document.getElementById('webUploadProgressArea');
        if (prog) prog.style.display = 'none';
        var fInput = document.getElementById('webFileInput');
        if (fInput) fInput.value = '';
        var dInput = document.getElementById('webFolderInput');
        if (dInput) dInput.value = '';

        var modal = document.getElementById('web-file-modal');
        modal.style.display = 'flex';
        updateSelectedCount();

        return new Promise(function (resolve) {
            activeFileModalResolve = function (paths) {
                resolve(paths);
            };
        });
    }

    function closeWebFileSelector() {
        var modal = document.getElementById('web-file-modal');
        if (modal) modal.style.display = 'none';
        if (activeFileModalResolve) {
            activeFileModalResolve(null);
            activeFileModalResolve = null;
        }
    }

    // ── 4b. Workspace Storage Management & Dossier Sharing Modal ────────────
    function openWorkspaceStorageModal() {
        var modal = document.getElementById('web-storage-modal');
        if (!modal) {
            modal = document.createElement('div');
            modal.id = 'web-storage-modal';
            modal.style.cssText = 'display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.78); backdrop-filter: blur(4px); z-index: 100000; align-items: center; justify-content: center; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;';
            modal.innerHTML = 
                '<div style="background: #18181b; border: 1px solid #3f3f46; border-radius: 14px; width: 92%; max-width: 820px; max-height: 88vh; display: flex; flex-direction: column; box-shadow: 0 25px 50px rgba(0,0,0,0.7); overflow: hidden;">' +
                    '<div style="padding: 16px 22px; border-bottom: 1px solid #27272a; display: flex; align-items: center; justify-content: space-between; background: #09090b;">' +
                        '<div>' +
                            '<div style="font-size: 16px; font-weight: 700; color: #fafafa;">💾 Workspace Storage &amp; Team Dossiers</div>' +
                            '<div style="font-size: 11px; color: #a1a1aa; margin-top: 2px;">Manage uploaded datasets, exports, and collaborate with your audit team</div>' +
                        '</div>' +
                        '<button id="webStorageModalClose" style="background: none; border: none; color: #71717a; font-size: 20px; cursor: pointer; padding: 4px;">✕</button>' +
                    '</div>' +
                    '<div id="storageStatsBar" style="padding: 14px 22px; background: #141417; border-bottom: 1px solid #27272a; display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px;">' +
                        '<div style="background: #1e1e24; border: 1px solid #3f3f46; border-radius: 8px; padding: 10px 12px;">' +
                            '<div style="font-size: 11px; color: #a1a1aa; text-transform: uppercase;">User Uploads</div>' +
                            '<div id="stStatUploads" style="font-size: 16px; font-weight: 700; color: #60a5fa; margin-top: 4px;">--</div>' +
                        '</div>' +
                        '<div style="background: #1e1e24; border: 1px solid #3f3f46; border-radius: 8px; padding: 10px 12px;">' +
                            '<div style="font-size: 11px; color: #a1a1aa; text-transform: uppercase;">Audit Exports</div>' +
                            '<div id="stStatExports" style="font-size: 16px; font-weight: 700; color: #34d399; margin-top: 4px;">--</div>' +
                        '</div>' +
                        '<div style="background: #1e1e24; border: 1px solid #3f3f46; border-radius: 8px; padding: 10px 12px;">' +
                            '<div style="font-size: 11px; color: #a1a1aa; text-transform: uppercase;">Active Database</div>' +
                            '<div id="stStatData" style="font-size: 16px; font-weight: 700; color: #fbbf24; margin-top: 4px;">--</div>' +
                        '</div>' +
                        '<div style="background: #1e1e24; border: 1px solid #3f3f46; border-radius: 8px; padding: 10px 12px;">' +
                            '<div style="font-size: 11px; color: #a1a1aa; text-transform: uppercase;">Server Disk Free</div>' +
                            '<div id="stStatDrive" style="font-size: 16px; font-weight: 700; color: #c084fc; margin-top: 4px;">--</div>' +
                        '</div>' +
                    '</div>' +
                    '<div style="padding: 10px 22px; background: #09090b; border-bottom: 1px solid #27272a; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;">' +
                        '<div style="display: flex; gap: 8px;">' +
                            '<button id="stTabFilesBtn" style="padding: 6px 14px; border-radius: 6px; background: #2563eb; color: #fff; border: none; font-size: 12px; font-weight: 600; cursor: pointer;">📁 My Files &amp; Exports</button>' +
                            '<button id="stTabSharedBtn" style="padding: 6px 14px; border-radius: 6px; background: #27272a; color: #a1a1aa; border: 1px solid #3f3f46; font-size: 12px; font-weight: 600; cursor: pointer;">🤝 Team Shared Dossiers</button>' +
                        '</div>' +
                        '<div style="display: flex; gap: 8px; align-items: center;">' +
                            '<button id="stDeleteSelectedBtn" style="display: none; padding: 6px 14px; border-radius: 6px; background: #dc2626; color: #fff; border: none; font-size: 12px; font-weight: 600; cursor: pointer;">🗑️ Delete Selected (0)</button>' +
                            '<button id="stPurgeAllBtn" style="padding: 6px 14px; border-radius: 6px; background: rgba(239, 68, 68, 0.2); border: 1px solid rgba(239, 68, 68, 0.5); color: #f87171; font-size: 12px; font-weight: 600; cursor: pointer;">🗑️ Purge Workspace Files</button>' +
                            '<button id="stShareActiveBtn" style="padding: 6px 14px; border-radius: 6px; background: rgba(16, 185, 129, 0.2); border: 1px solid rgba(16, 185, 129, 0.5); color: #34d399; font-size: 12px; font-weight: 600; cursor: pointer;">🤝 Share Active Treasury</button>' +
                        '</div>' +
                    '</div>' +
                    '<div id="stTabFilesContent" style="padding: 16px 22px; flex: 1; overflow-y: auto;">' +
                        '<div id="stFilesTableContainer">Loading files...</div>' +
                    '</div>' +
                    '<div id="stTabSharedContent" style="padding: 16px 22px; flex: 1; overflow-y: auto; display: none;">' +
                        '<div id="stSharedTableContainer">Loading shared dossiers...</div>' +
                    '</div>' +
                    '<div style="padding: 12px 22px; border-top: 1px solid #27272a; background: #09090b; display: flex; justify-content: space-between; align-items: center;">' +
                        '<div style="font-size: 11px; color: #71717a;">🔒 Host PC directories (D:\\POL ANALYSIS, D:\\COMPAY) are strictly read-only and protected.</div>' +
                        '<button id="webStorageModalDone" style="padding: 6px 18px; border-radius: 6px; background: #27272a; border: 1px solid #3f3f46; color: #fff; font-size: 12px; font-weight: 600; cursor: pointer;">Close</button>' +
                    '</div>' +
                '</div>';
            document.body.appendChild(modal);

            document.getElementById('webStorageModalClose').onclick = function () { modal.style.display = 'none'; };
            document.getElementById('webStorageModalDone').onclick = function () { modal.style.display = 'none'; };

            var tabFilesBtn = document.getElementById('stTabFilesBtn');
            var tabSharedBtn = document.getElementById('stTabSharedBtn');
            var tabFilesCont = document.getElementById('stTabFilesContent');
            var tabSharedCont = document.getElementById('stTabSharedContent');

            tabFilesBtn.onclick = function () {
                tabFilesBtn.style.background = '#2563eb'; tabFilesBtn.style.color = '#fff';
                tabSharedBtn.style.background = '#27272a'; tabSharedBtn.style.color = '#a1a1aa';
                tabFilesCont.style.display = 'block'; tabSharedCont.style.display = 'none';
            };

            tabSharedBtn.onclick = function () {
                tabSharedBtn.style.background = '#2563eb'; tabSharedBtn.style.color = '#fff';
                tabFilesBtn.style.background = '#27272a'; tabFilesBtn.style.color = '#a1a1aa';
                tabSharedCont.style.display = 'block'; tabFilesCont.style.display = 'none';
            };

            function openPurgeDialog() {
                var pModal = document.getElementById('ti-purge-modal');
                if (!pModal) {
                    pModal = document.createElement('div');
                    pModal.id = 'ti-purge-modal';
                    pModal.style.cssText = 'position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.85); backdrop-filter: blur(5px); z-index: 100050; display: flex; align-items: center; justify-content: center; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;';
                    pModal.innerHTML = 
                        '<div style="background: #18181b; border: 1px solid #3f3f46; border-radius: 14px; width: 90%; max-width: 480px; padding: 24px; box-shadow: 0 25px 50px rgba(0,0,0,0.7);">' +
                            '<div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">' +
                                '<div style="font-size: 16px; font-weight: 700; color: #fafafa;">🗑️ Purge Workspace Files</div>' +
                                '<button id="tiPurgeCloseX" style="background:none; border:none; color:#71717a; font-size:18px; cursor:pointer;">✕</button>' +
                            '</div>' +
                            '<div style="font-size: 13px; color: #a1a1aa; margin-bottom: 18px; line-height: 1.4;">' +
                                'Select what you want to permanently remove from your private workspace:' +
                            '</div>' +
                            '<div style="display: flex; flex-direction: column; gap: 10px; margin-bottom: 20px;">' +
                                '<label style="display: flex; align-items: center; gap: 12px; cursor: pointer; background: #27272a; padding: 12px 14px; border-radius: 8px; border: 1px solid #3f3f46;">' +
                                    '<input type="radio" name="stPurgeTarget" value="uploads" checked style="cursor:pointer; accent-color:#2563eb;">' +
                                    '<div>' +
                                        '<div style="font-size: 13px; font-weight: 600; color: #fafafa;">Purge All Uploaded Files</div>' +
                                        '<div style="font-size: 11px; color: #a1a1aa;">Deletes raw uploaded files/folders to reclaim disk space</div>' +
                                    '</div>' +
                                '</label>' +
                                '<label style="display: flex; align-items: center; gap: 12px; cursor: pointer; background: #27272a; padding: 12px 14px; border-radius: 8px; border: 1px solid #3f3f46;">' +
                                    '<input type="radio" name="stPurgeTarget" value="exports" style="cursor:pointer; accent-color:#2563eb;">' +
                                    '<div>' +
                                        '<div style="font-size: 13px; font-weight: 600; color: #fafafa;">Purge All Exported Reports</div>' +
                                        '<div style="font-size: 11px; color: #a1a1aa;">Deletes generated Excel, CSV, and ZIP audit reports</div>' +
                                    '</div>' +
                                '</label>' +
                                '<label style="display: flex; align-items: center; gap: 12px; cursor: pointer; background: #27272a; padding: 12px 14px; border-radius: 8px; border: 1px solid rgba(245, 158, 11, 0.4);">' +
                                    '<input type="radio" name="stPurgeTarget" value="databases" style="cursor:pointer; accent-color:#f59e0b;">' +
                                    '<div>' +
                                        '<div style="font-size: 13px; font-weight: 600; color: #fbbf24;">Purge Treasury Databases (Reclaim Active DB Storage)</div>' +
                                        '<div style="font-size: 11px; color: #a1a1aa;">Deletes merged SQLite databases (payments.db) no longer in use</div>' +
                                    '</div>' +
                                '</label>' +
                                '<label style="display: flex; align-items: center; gap: 12px; cursor: pointer; background: #27272a; padding: 12px 14px; border-radius: 8px; border: 1px solid #3f3f46;">' +
                                    '<input type="radio" name="stPurgeTarget" value="all" style="cursor:pointer; accent-color:#38bdf8;">' +
                                    '<div>' +
                                        '<div style="font-size: 13px; font-weight: 600; color: #38bdf8;">Purge Files Only (Uploads + Exports + Temp)</div>' +
                                        '<div style="font-size: 11px; color: #a1a1aa;">Clears uploads and reports while keeping your databases safe</div>' +
                                    '</div>' +
                                '</label>' +
                                '<label style="display: flex; align-items: center; gap: 12px; cursor: pointer; background: #27272a; padding: 12px 14px; border-radius: 8px; border: 1px solid rgba(239, 68, 68, 0.4);">' +
                                    '<input type="radio" name="stPurgeTarget" value="complete_wipe" style="cursor:pointer; accent-color:#ef4444;">' +
                                    '<div>' +
                                        '<div style="font-size: 13px; font-weight: 600; color: #ef4444;">Complete Reset (Purge Everything Including Databases)</div>' +
                                        '<div style="font-size: 11px; color: #a1a1aa;">Completely wipes all files, reports, and databases in your workspace</div>' +
                                    '</div>' +
                                '</label>' +
                            '</div>' +
                            '<div style="font-size: 11px; color: #71717a; margin-bottom: 20px;">' +
                                '🔒 Host folders (D:\\POL ANALYSIS, D:\\COMPAY) and team dossiers are strictly protected.' +
                            '</div>' +
                            '<div style="display: flex; justify-content: flex-end; gap: 10px;">' +
                                '<button id="tiPurgeCancelBtn" style="padding: 8px 16px; border-radius: 6px; background: #27272a; border: 1px solid #3f3f46; color: #fff; font-size: 12px; font-weight: 600; cursor: pointer;">Cancel</button>' +
                                '<button id="tiPurgeConfirmBtn" style="padding: 8px 18px; border-radius: 6px; background: #ef4444; border: none; color: #fff; font-size: 12px; font-weight: 600; cursor: pointer;">Purge Selected Files</button>' +
                            '</div>' +
                        '</div>';
                    document.body.appendChild(pModal);

                    document.getElementById('tiPurgeCloseX').onclick = function() { pModal.style.display = 'none'; };
                    document.getElementById('tiPurgeCancelBtn').onclick = function() { pModal.style.display = 'none'; };

                    document.getElementById('tiPurgeConfirmBtn').onclick = async function() {
                        var checkedRad = document.querySelector('input[name="stPurgeTarget"]:checked');
                        var target = checkedRad ? checkedRad.value : 'all';
                        pModal.style.display = 'none';
                        try {
                            var r = await fetch('/api/workspace/purge', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ target: target })
                            });
                            var d = await r.json();
                            alert(d.message || 'Workspace purged.');
                            refreshStorageModalData();
                        } catch(e) {
                            alert('Purge failed: ' + e.message);
                        }
                    };
                }
                pModal.style.display = 'flex';
            }

            document.getElementById('stPurgeAllBtn').onclick = openPurgeDialog;

            document.getElementById('stDeleteSelectedBtn').onclick = async function () {
                var checkedBoxes = document.querySelectorAll('.st-file-checkbox:checked');
                var paths = [];
                checkedBoxes.forEach(function (cb) {
                    var p = cb.getAttribute('data-path');
                    if (p) paths.push(p);
                });
                if (paths.length === 0) return;
                if (!confirm('Permanently delete ' + paths.length + ' selected file(s)?')) return;
                try {
                    var r = await fetch('/api/workspace/files/batch_delete', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ paths: paths })
                    });
                    var d = await r.json();
                    alert(d.message || 'Selected files deleted.');
                    refreshStorageModalData();
                } catch (e) {
                    alert('Batch delete failed: ' + e.message);
                }
            };

            document.getElementById('stShareActiveBtn').onclick = async function () {
                var currentTr = prompt('Enter Treasury Name to share with audit team:', 'Ujjain Treasury');
                if (!currentTr) return;
                var note = prompt('Enter a short note or description:', 'Verified treasury audit results');
                if (note === null) return;
                try {
                    var r = await fetch('/api/workspace/share_treasury', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ treasury_name: currentTr, note: note })
                    });
                    var d = await r.json();
                    if (d.success) {
                        alert(d.message || 'Treasury dossier shared successfully!');
                        refreshStorageModalData();
                    } else {
                        alert('Share failed: ' + (d.error || 'Unknown error'));
                    }
                } catch (e) {
                    alert('Share error: ' + e.message);
                }
            };
        }

        modal.style.display = 'flex';
        refreshStorageModalData();
    }

    async function refreshStorageModalData() {
        try {
            var statsRes = await fetch('/api/workspace/storage_stats');
            if (statsRes.ok) {
                var s = await statsRes.json();
                if (document.getElementById('stStatUploads')) document.getElementById('stStatUploads').textContent = s.uploads_str || '--';
                if (document.getElementById('stStatExports')) document.getElementById('stStatExports').textContent = s.exports_str || '--';
                if (document.getElementById('stStatData')) document.getElementById('stStatData').textContent = s.data_str || '--';
                if (document.getElementById('stStatDrive')) document.getElementById('stStatDrive').textContent = (s.drive_free || '--') + ' free';
            }

            var filesRes = await fetch('/api/workspace/files');
            if (filesRes.ok) {
                var fd = await filesRes.json();
                renderStorageFilesTable(fd.files || []);
            }

            var sharedRes = await fetch('/api/workspace/shared_dossiers');
            if (sharedRes.ok) {
                var sd = await sharedRes.json();
                renderSharedDossiersTable(sd.dossiers || []);
            }
        } catch (e) {
            console.error('Failed to load storage modal data:', e);
        }
    }

    function renderStorageFilesTable(files) {
        var container = document.getElementById('stFilesTableContainer');
        var delSelBtn = document.getElementById('stDeleteSelectedBtn');
        if (delSelBtn) delSelBtn.style.display = 'none';
        if (!container) return;
        if (!files || files.length === 0) {
            container.innerHTML = '<div style="text-align: center; color: #71717a; padding: 30px;">No files in your workspace uploads or exports yet.</div>';
            return;
        }

        var html = '<table style="width: 100%; border-collapse: collapse; font-size: 12px;">' +
            '<thead><tr style="border-bottom: 1px solid #27272a; color: #a1a1aa; text-align: left;">' +
                '<th style="padding: 8px 10px; width: 32px;"><input type="checkbox" id="stSelectAllCheckbox" style="cursor: pointer;" title="Select All"></th>' +
                '<th style="padding: 8px 10px;">Name</th>' +
                '<th style="padding: 8px 10px;">Category</th>' +
                '<th style="padding: 8px 10px;">Size</th>' +
                '<th style="padding: 8px 10px;">Modified</th>' +
                '<th style="padding: 8px 10px; text-align: right;">Action</th>' +
            '</tr></thead><tbody>';

        files.forEach(function (f) {
            var catBadge = f.category === 'upload' 
                ? '<span style="background: rgba(37, 99, 235, 0.2); color: #60a5fa; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Upload</span>'
                : (f.category === 'database'
                    ? '<span style="background: rgba(245, 158, 11, 0.2); color: #fbbf24; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600;">Database</span>'
                    : '<span style="background: rgba(16, 185, 129, 0.2); color: #34d399; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Export</span>');

            html += '<tr style="border-bottom: 1px solid #1f1f23;">' +
                '<td style="padding: 8px 10px; width: 32px;"><input type="checkbox" class="st-file-checkbox" data-path="' + escapeHtml(f.path) + '" style="cursor: pointer;"></td>' +
                '<td style="padding: 8px 10px; color: #fafafa; font-weight: 500;">' + escapeHtml(f.name) + '</td>' +
                '<td style="padding: 8px 10px;">' + catBadge + '</td>' +
                '<td style="padding: 8px 10px; color: #a1a1aa;">' + escapeHtml(f.size_str) + '</td>' +
                '<td style="padding: 8px 10px; color: #a1a1aa;">' + escapeHtml(f.modified) + '</td>' +
                '<td style="padding: 8px 10px; text-align: right; display: flex; gap: 6px; justify-content: flex-end;">' +
                    '<button class="st-download-btn" data-path="' + escapeHtml(f.path) + '" style="background: #27272a; border: 1px solid #3f3f46; color: #fff; padding: 3px 8px; border-radius: 4px; cursor: pointer; font-size: 11px;" title="Download">⬇</button>' +
                    '<button class="st-delete-btn" data-path="' + escapeHtml(f.path) + '" data-name="' + escapeHtml(f.name) + '" style="background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #f87171; padding: 3px 8px; border-radius: 4px; cursor: pointer; font-size: 11px;" title="Delete">🗑</button>' +
                '</td>' +
            '</tr>';
        });

        html += '</tbody></table>';
        container.innerHTML = html;

        function updateBatchBtn() {
            var selected = container.querySelectorAll('.st-file-checkbox:checked').length;
            if (delSelBtn) {
                if (selected > 0) {
                    delSelBtn.style.display = 'inline-block';
                    delSelBtn.textContent = '🗑️ Delete Selected (' + selected + ')';
                } else {
                    delSelBtn.style.display = 'none';
                }
            }
        }

        var selectAllCb = container.querySelector('#stSelectAllCheckbox');
        if (selectAllCb) {
            selectAllCb.onchange = function () {
                var cbs = container.querySelectorAll('.st-file-checkbox');
                cbs.forEach(function (cb) { cb.checked = selectAllCb.checked; });
                updateBatchBtn();
            };
        }

        container.querySelectorAll('.st-file-checkbox').forEach(function (cb) {
            cb.onchange = function () {
                var allCount = container.querySelectorAll('.st-file-checkbox').length;
                var checkedCount = container.querySelectorAll('.st-file-checkbox:checked').length;
                if (selectAllCb) selectAllCb.checked = (allCount > 0 && allCount === checkedCount);
                updateBatchBtn();
            };
        });

        container.querySelectorAll('.st-download-btn').forEach(function (btn) {
            btn.onclick = function () {
                var p = btn.getAttribute('data-path');
                if (p) triggerBrowserDownload(p);
            };
        });

        container.querySelectorAll('.st-delete-btn').forEach(function (btn) {
            btn.onclick = async function () {
                var p = btn.getAttribute('data-path');
                var name = btn.getAttribute('data-name');
                if (!confirm('Permanently delete "' + name + '" from your workspace?')) return;
                try {
                    var r = await fetch('/api/workspace/files', {
                        method: 'DELETE',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ path: p })
                    });
                    var res = await r.json();
                    if (res.success) {
                        refreshStorageModalData();
                    } else {
                        alert('Delete failed: ' + (res.error || 'Unknown error'));
                    }
                } catch (e) {
                    alert('Error: ' + e.message);
                }
            };
        });
    }

    function renderSharedDossiersTable(dossiers) {
        var container = document.getElementById('stSharedTableContainer');
        if (!container) return;
        if (!dossiers || dossiers.length === 0) {
            container.innerHTML = '<div style="text-align: center; color: #71717a; padding: 30px;">No shared dossiers published yet. Click "Share Active Treasury" to publish your work for the team.</div>';
            return;
        }

        var html = '<table style="width: 100%; border-collapse: collapse; font-size: 12px;">' +
            '<thead><tr style="border-bottom: 1px solid #27272a; color: #a1a1aa; text-align: left;">' +
                '<th style="padding: 8px 10px;">Treasury</th>' +
                '<th style="padding: 8px 10px;">Shared By</th>' +
                '<th style="padding: 8px 10px;">Date</th>' +
                '<th style="padding: 8px 10px;">Note</th>' +
                '<th style="padding: 8px 10px; text-align: right;">Action</th>' +
            '</tr></thead><tbody>';

        dossiers.forEach(function (d) {
            html += '<tr style="border-bottom: 1px solid #1f1f23;">' +
                '<td style="padding: 8px 10px; color: #60a5fa; font-weight: 600;">' + escapeHtml(d.treasury_name || 'Treasury') + '</td>' +
                '<td style="padding: 8px 10px; color: #fafafa;">' + escapeHtml(d.shared_by || 'Auditor') + '</td>' +
                '<td style="padding: 8px 10px; color: #a1a1aa;">' + escapeHtml(d.shared_at || '') + '</td>' +
                '<td style="padding: 8px 10px; color: #a1a1aa;">' + escapeHtml(d.note || '—') + '</td>' +
                '<td style="padding: 8px 10px; text-align: right;">' +
                    '<button class="st-import-btn" data-id="' + escapeHtml(d.shared_id) + '" style="background: rgba(16, 185, 129, 0.2); border: 1px solid rgba(16, 185, 129, 0.5); color: #34d399; padding: 4px 10px; border-radius: 4px; cursor: pointer; font-size: 11px; font-weight: 600;">📥 Import to My Workspace</button>' +
                '</td>' +
            '</tr>';
        });

        html += '</tbody></table>';
        container.innerHTML = html;

        container.querySelectorAll('.st-import-btn').forEach(function (btn) {
            btn.onclick = async function () {
                var sId = btn.getAttribute('data-id');
                if (!confirm('Import this shared dossier into your private workspace?')) return;
                try {
                    var r = await fetch('/api/workspace/import_shared_dossier', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ shared_id: sId })
                    });
                    var res = await r.json();
                    if (res.success) {
                        alert(res.message || 'Imported successfully!');
                        window.location.reload();
                    } else {
                        alert('Import failed: ' + (res.error || 'Unknown error'));
                    }
                } catch (e) {
                    alert('Error: ' + e.message);
                }
            };
        });
    }

    window.openWorkspaceStorageModal = openWorkspaceStorageModal;

    // ── 5. Initialize on DOM Ready ──────────────────────────────────────────
    var _pywebviewreadyDispatched = false;
    function triggerAppReady() {
        if (!_pywebviewreadyDispatched) {
            _pywebviewreadyDispatched = true;
            console.log('[WebBridge] Triggering app ready initialization...');
            try {
                window.dispatchEvent(new CustomEvent('pywebviewready'));
            } catch (e) {
                window.dispatchEvent(new Event('pywebviewready'));
            }
        }

        // Direct guarantee: Ensure initHome and modules run immediately
        setTimeout(function () {
            var panelHome = document.getElementById('panel-home');
            if (panelHome && (!panelHome.children || panelHome.children.length === 0)) {
                console.log('[WebBridge] Initializing panel modules directly...');
                if (typeof initHome === 'function') initHome();
                if (typeof initAnalyser === 'function') initAnalyser();
                if (typeof initPayroll === 'function') initPayroll();
                if (typeof initDownloader === 'function') initDownloader();
                if (typeof initSettings === 'function') initSettings();
            }
            if (currentUserProfile || window.currentUserProfile) {
                injectUserHeader(currentUserProfile || window.currentUserProfile);
            }

            // Hook navigate to re-render in-flow user controls on screen change
            if (typeof window.navigate === 'function' && !window.navigate._wrappedByBridge) {
                var rawNav = window.navigate;
                window.navigate = function (pName) {
                    var out = rawNav.apply(this, arguments);
                    if (currentUserProfile || window.currentUserProfile) {
                        setTimeout(function () { injectUserHeader(currentUserProfile || window.currentUserProfile); }, 10);
                    }
                    return out;
                };
                window.navigate._wrappedByBridge = true;
            }
        }, 50);
    }

    window.addEventListener('DOMContentLoaded', function () {
        createWebFileModalDOM();
        initWebSocket();
        initUserSession();
        // Also fire ready fallback after slight delay to ensure all DOM scripts are ready
        setTimeout(triggerAppReady, 80);
    });

})();
