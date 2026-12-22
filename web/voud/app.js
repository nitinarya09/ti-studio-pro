// --- PyWebView Iframe Bridge Fallback ---
if (!window.pywebview && window.parent && window.parent.pywebview) {
    window.pywebview = window.parent.pywebview;
}

// --- DOM Helpers ---
function getEl(id) {
    return document.getElementById(id);
}

function getVal(id) {
    const el = getEl(id);
    if (!el || el.value === undefined || el.value === null) return '';
    return el.value.trim ? el.value.trim() : el.value;
}

function getChecked(id) {
    const el = getEl(id);
    return el ? el.checked : false;
}

function setVal(id, val) {
    const el = getEl(id);
    if (el) el.value = val;
}

function setChecked(id, checked) {
    const el = getEl(id);
    if (el) el.checked = checked;
}

function setDisabled(id, disabled) {
    const el = getEl(id);
    if (el) el.disabled = disabled;
}

// --- Native Python Pickers Wrapper Hooks ---
function browseExcel() {
    if (!window.pywebview || !pywebview.api) return;
    pywebview.api.select_excel_file().then(path => {
        if (path) {
            getEl('excel-path').value = path;
            appendLog(`Selected Excel spreadsheet: ${path}`, 'info');
        }
    });
}

// --- Automation Control Calls ---
function startAutomation() {
    if (!window.pywebview || !pywebview.api) {
        appendLog('System bridge is initializing. Please wait a moment and try again...', 'warning');
        return;
    }
    
    const username = getVal('username');
    const password = getVal('password');
    const excelPath = getVal('excel-path');
    const outputDir = getVal('output-dir');
    const headful = getChecked('headful');
    const paybills = getChecked('paybills');
    const keepAlive = getChecked('keep-alive');
    const threads = getVal('threads') || '3';
    
    if (!username || !password) {
        alert('Please fill in both IFMIS Username and Password!');
        return;
    }
    if (!excelPath) {
        alert('Please select a Voucher Excel spreadsheet!');
        return;
    }
    
    const config = {
        username: username,
        password: password,
        excel_path: excelPath,
        output_dir: outputDir,
        headful: headful,
        download_paybills: paybills,
        keep_alive: keepAlive,
        threads: threads
    };
    
    setRunningState(true);
    appendLog('Initializing automation...', 'info');
    
    pywebview.api.start_automation(config).then(success => {
        if (!success) {
            setRunningState(false);
        }
    }).catch(err => {
        appendLog('Failed to start automation: ' + err, 'error');
        setRunningState(false);
    });
}

function stopAutomation() {
    if (!window.pywebview && window.parent && window.parent.pywebview) {
        window.pywebview = window.parent.pywebview;
    }
    const api = (window.pywebview && window.pywebview.api) ? window.pywebview.api :
                (window.parent && window.parent.pywebview && window.parent.pywebview.api);
    if (!api) {
        appendLog('Bridge not connected. Cannot send stop signal.', 'warning');
        return;
    }
    appendLog('Sending stop signal...', 'warning');
    if (typeof api.stop_automation === 'function') {
        api.stop_automation();
    } else if (typeof api.stop_scraping === 'function') {
        api.stop_scraping();
    }
}

function clearLogs() {
    getEl('console-logs').innerHTML = '';
}

function copyLogs() {
    const consoleLogs = getEl('console-logs');
    if (!consoleLogs) return;
    const text = (consoleLogs.innerText || consoleLogs.textContent || '').trim();
    if (!text) {
        appendLog('No logs to copy.', 'warning');
        return;
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(text).then(() => {
            appendLog('📋 Console logs copied to clipboard.', 'info');
        }).catch(() => _fallbackCopyText(text));
    } else {
        _fallbackCopyText(text);
    }
}

function _fallbackCopyText(text) {
    try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        appendLog('📋 Console logs copied to clipboard.', 'info');
    } catch (e) {
        appendLog('Unable to copy logs: ' + e, 'warning');
    }
}
window.copyLogs = copyLogs;

// --- Helpers to Add/Format Log Lines ---
function appendLog(message, tag = 'info') {
    const consoleLogs = getEl('console-logs');
    const logLine = document.createElement('div');
    logLine.className = `log-line ${tag}`;
    
    const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    logLine.textContent = `[${timeStr}] ${message}`;
    
    consoleLogs.appendChild(logLine);
    consoleLogs.scrollTop = consoleLogs.scrollHeight;
}

// --- Bindings Exposed to the Python Controller ---
window.update_progress = function(current, total, success, fail) {
    getEl('stat-progress').textContent = `${current}/${total}`;
    getEl('stat-success').textContent = success;
    getEl('stat-fail').textContent = fail;
    
    const pct = total > 0 ? (current / total) * 100 : 0;
    getEl('progress-fill').style.width = `${pct}%`;
};

window.append_log = function(message, tag) {
    appendLog(message, tag);
};

window.set_running_state = function(isRunning) {
    setRunningState(isRunning);
};

function setRunningState(isRunning) {
    // Input elements
    setDisabled('username', isRunning);
    setDisabled('password', isRunning);
    setDisabled('headful', isRunning);
    setDisabled('paybills', isRunning);
    setDisabled('keep-alive', isRunning);
    setDisabled('threads', isRunning);
    
    // Browse buttons
    const browseBtns = document.querySelectorAll('.picker-row button');
    browseBtns.forEach(btn => btn.disabled = isRunning);
    
    // Run buttons
    setDisabled('btn-start', isRunning);
    setDisabled('btn-stop', !isRunning);
    
    // Status indicators
    const dot = getEl('status-dot');
    const badge = getEl('status-badge');
    
    if (dot) {
        dot.className = isRunning ? 'pulse-dot running' : 'pulse-dot idle';
    }
    if (badge) {
        badge.className = isRunning ? 'status-badge running' : 'status-badge idle';
        badge.textContent = isRunning ? 'Running' : 'Idle';
    }
}

// --- Initialize configuration loading ---
function loadVoudConfig() {
    if (!window.pywebview && window.parent && window.parent.pywebview) {
        window.pywebview = window.parent.pywebview;
    }
    if (window.pywebview && pywebview.api && typeof pywebview.api.load_saved_config === 'function') {
        pywebview.api.load_saved_config().then(config => {
            if (config) {
                setVal('username', config.username || '');
                setVal('password', config.password || '');
                setVal('excel-path', config.excel_path || '');
                setVal('output-dir', config.output_dir || '');
                setChecked('headful', config.hasOwnProperty('headful') ? config.headful : true);
                setChecked('paybills', config.hasOwnProperty('download_paybills') ? config.download_paybills : true);
                setChecked('keep-alive', config.hasOwnProperty('keep_alive') ? config.keep_alive : true);
                if (config.threads) {
                    setVal('threads', config.threads);
                }
                appendLog('Successfully loaded cached configuration profile.', 'success');
            }
        }).catch(err => {
            console.log("Config load error:", err);
        });
    } else {
        // If bridge API is not ready, retry in 100ms up to 20 times (2 seconds)
        if (!window.loadVoudConfigRetries) window.loadVoudConfigRetries = 0;
        if (window.loadVoudConfigRetries < 20) {
            window.loadVoudConfigRetries++;
            setTimeout(loadVoudConfig, 100);
        }
    }
}

window.addEventListener('pywebviewready', loadVoudConfig);
document.addEventListener('DOMContentLoaded', loadVoudConfig);
window.loadVoudConfig = loadVoudConfig;

// Backward compatibility bindings for cached views
function startScraping() {
    startAutomation();
}

function stopScraping() {
    stopAutomation();
}

window.startScraping = startScraping;
window.stopScraping = stopScraping;

// --- Session & Heartbeat UI Controller ---
function logoutSession() {
    if (!window.pywebview && window.parent && window.parent.pywebview) {
        window.pywebview = window.parent.pywebview;
    }
    if (!window.pywebview || !pywebview.api) {
        appendLog('Bridge API is not ready.', 'warning');
        return;
    }
    if (confirm("Safely logout from IFMIS portal and release user session? This frees your user lock immediately on the server.")) {
        appendLog('Sending portal logout request...', 'warning');
        setSessionUI('reauthenticating', 'Logging out...');
        pywebview.api.logout_voucher_session().then(res => {
            appendLog('Session logged out successfully from IFMIS portal.', 'success');
            setSessionUI('idle', 'Session: Logged Out');
        }).catch(err => {
            appendLog('Logout error: ' + err, 'error');
            setSessionUI('idle', 'Session: Idle');
        });
    }
}
window.logoutSession = logoutSession;

function updateSessionStatus() {
    if (!window.pywebview && window.parent && window.parent.pywebview) {
        window.pywebview = window.parent.pywebview;
    }
    if (window.pywebview && pywebview.api && typeof pywebview.api.get_voucher_session_status === 'function') {
        pywebview.api.get_voucher_session_status().then(st => {
            if (st && st.status) {
                var label = st.status === 'active' ? 'Session: Active (Heartbeat ON)' :
                            st.status === 'reauthenticating' ? 'Session: Renewing...' :
                            st.status === 'logged_out' ? 'Session: Logged Out' :
                            st.status === 'expired' ? 'Session: Expired' : 'Session: Idle';
                setSessionUI(st.status, label);
            }
        }).catch(() => {});
    }
}

function setSessionUI(status, text) {
    var dot = getEl('session-dot');
    var txt = getEl('session-text');
    var badge = getEl('session-badge');
    if (!dot || !txt) return;
    txt.textContent = text;
    if (status === 'active') {
        dot.style.background = '#10b981';
        dot.style.boxShadow = '0 0 6px #10b981';
        if (badge) { badge.style.borderColor = 'rgba(16,185,129,0.4)'; badge.style.color = '#34d399'; }
    } else if (status === 'reauthenticating') {
        dot.style.background = '#f59e0b';
        dot.style.boxShadow = '0 0 6px #f59e0b';
        if (badge) { badge.style.borderColor = 'rgba(245,158,11,0.4)'; badge.style.color = '#fbbf24'; }
    } else if (status === 'expired') {
        dot.style.background = '#ef4444';
        dot.style.boxShadow = '0 0 6px #ef4444';
        if (badge) { badge.style.borderColor = 'rgba(239,68,68,0.4)'; badge.style.color = '#f87171'; }
    } else {
        dot.style.background = '#94a3b8';
        dot.style.boxShadow = 'none';
        if (badge) { badge.style.borderColor = 'rgba(255,255,255,0.12)'; badge.style.color = '#94a3b8'; }
    }
}

setInterval(updateSessionStatus, 15000);
setTimeout(updateSessionStatus, 1200);

// --- Open Downloads Folder Controller ---
function openDownloadsFolder() {
    if (!window.pywebview && window.parent && window.parent.pywebview) {
        window.pywebview = window.parent.pywebview;
    }
    const api = (window.pywebview && window.pywebview.api) ? window.pywebview.api : 
                (window.parent && window.parent.pywebview && window.parent.pywebview.api);

    if (!api) {
        appendLog('System bridge is initializing. Please try again in a moment.', 'warning');
        return;
    }

    const outputDir = getVal('output-dir') || '';
    if (typeof api.open_voucher_download_folder === 'function') {
        api.open_voucher_download_folder(outputDir).then(res => {
            if (res && res.error) {
                appendLog('⚠️ Notice opening downloads folder: ' + res.error, 'warning');
            } else if (res && res.path) {
                appendLog('📂 Opened downloads folder: ' + res.path, 'info');
            } else {
                appendLog('📂 Opened downloads folder in Windows Explorer.', 'info');
            }
        }).catch(err => {
            appendLog('❌ Error opening downloads folder: ' + err, 'error');
        });
    } else if (typeof api.open_file === 'function' && outputDir) {
        api.open_file(outputDir);
        appendLog('📂 Opened downloads folder in Windows Explorer.', 'info');
    } else {
        appendLog('⚠️ Folder navigation is not supported in this view.', 'warning');
    }
}
window.openDownloadsFolder = openDownloadsFolder;

