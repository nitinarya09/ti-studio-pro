/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Online Auto-Updater Frontend Client
   Checks for updates, renders release notes, tracks download progress,
   and initiates seamless application patching.
   ═══════════════════════════════════════════════════════════════ */

var currentUpdateInfo = null;
var isUpdateDownloading = false;

function initUpdater() {
    // Check for updates on startup if enabled
    if (typeof appSettings !== 'undefined' && appSettings.check_updates_on_startup !== false) {
        setTimeout(function() {
            checkForUpdates(false);
        }, 2500);
    }
}

function checkForUpdates(manual) {
    if (!window.pywebview || !pywebview.api || !pywebview.api.check_for_updates) {
        if (manual) showToast("Update check unavailable in current environment.", "warning");
        return;
    }

    if (manual) {
        var btn = document.getElementById('btn-check-updates');
        if (btn) {
            btn.disabled = true;
            btn.innerText = "Checking...";
        }
        var statusEl = document.getElementById('update-check-status');
        if (statusEl) {
            statusEl.style.display = 'block';
            statusEl.className = 'text-muted';
            statusEl.innerText = "Connecting to update server...";
        }
    }

    pywebview.api.check_for_updates(manual).then(function(res) {
        if (manual) {
            var btn = document.getElementById('btn-check-updates');
            if (btn) {
                btn.disabled = false;
                btn.innerText = "Check for Updates";
            }
            var statusEl = document.getElementById('update-check-status');
            if (statusEl) {
                if (res.update_available) {
                    statusEl.className = 'text-success';
                    statusEl.innerText = "New update available: v" + res.latest_version;
                } else if (res.same_version_rebuild) {
                    statusEl.className = 'text-warning';
                    statusEl.innerText = "Updated build available for v" + res.latest_version + " (new checksum).";
                } else if (res.status === 'offline') {
                    statusEl.className = 'text-warning';
                    statusEl.innerText = "Offline: Could not connect to update server.";
                } else {
                    statusEl.className = 'text-success';
                    statusEl.innerText = "You have the latest version (v" + res.current_version + "). Use 'Reinstall / Repair' to re-download.";
                }
            }
        }

        if (res && (res.update_available || res.same_version_rebuild)) {
            currentUpdateInfo = res;
            showUpdateModal(res, { isReinstall: !res.update_available });
        } else if (manual && res.status !== 'offline') {
            showToast("TI Studio Pro is up to date (v" + (res.current_version || "3.5.2") + ")", "success");
        }
    }).catch(function(err) {
        if (manual) {
            var btn = document.getElementById('btn-check-updates');
            if (btn) {
                btn.disabled = false;
                btn.innerText = "Check for Updates";
            }
            showToast("Update check failed: " + err, "error");
        }
    });
}

function reinstallLatestBuild() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.check_for_updates) {
        showToast("Update check unavailable in current environment.", "warning");
        return;
    }

    var btn = document.getElementById('btn-repair-update');
    if (btn) {
        btn.disabled = true;
        btn.innerText = "Checking...";
    }
    var statusEl = document.getElementById('update-check-status');
    if (statusEl) {
        statusEl.style.display = 'block';
        statusEl.className = 'text-muted';
        statusEl.innerText = "Fetching latest published build info...";
    }

    pywebview.api.check_for_updates(true).then(function(res) {
        if (btn) {
            btn.disabled = false;
            btn.innerText = "🔄 Reinstall / Repair";
        }
        if (!res || res.status === 'offline') {
            if (statusEl) {
                statusEl.className = 'text-warning';
                statusEl.innerText = "Offline: Could not connect to update server.";
            }
            showToast("Offline: Could not fetch installer package.", "warning");
            return;
        }
        if (!res.update_url) {
            showToast(res.message || "No published installer URL found.", "error");
            return;
        }
        currentUpdateInfo = res;
        currentUpdateInfo._forceReinstall = true;
        showUpdateModal(res, { isReinstall: !res.update_available });
    }).catch(function(err) {
        if (btn) {
            btn.disabled = false;
            btn.innerText = "🔄 Reinstall / Repair";
        }
        showToast("Failed to fetch build info: " + err, "error");
    });
}

function showUpdateModal(info, opts) {
    var modal = document.getElementById('update-modal');
    if (!modal) return;
    var isReinstall = !!(opts && opts.isReinstall);

    var title = document.getElementById('update-modal-title');
    if (title) {
        if (info.same_version_rebuild) {
            title.innerText = "🔄 Updated Build Available: v" + info.latest_version;
        } else if (isReinstall) {
            title.innerText = "🔄 Reinstall / Repair: v" + info.latest_version;
        } else {
            title.innerText = "🚀 Update Available: v" + info.latest_version;
        }
    }

    var curVer = document.getElementById('update-modal-cur-ver');
    if (curVer) curVer.innerText = "v" + info.current_version;

    var newVer = document.getElementById('update-modal-new-ver');
    if (newVer) newVer.innerText = "v" + info.latest_version;

    var notes = document.getElementById('update-modal-notes');
    if (notes) {
        var rawNotes = info.release_notes || "Bug fixes and performance enhancements.";
        var prefixHtml = isReinstall
            ? '<p style="margin-bottom:8px;color:var(--text-secondary);"><strong>Reinstall / Repair:</strong> Re-downloads and verifies the latest published installer for v' + escapeHtml(info.latest_version) + '. Your workspaces, databases, settings, and license are preserved.</p>'
            : '';
        // Format newlines as bullets or paragraphs
        var formatted = rawNotes.split('\n').map(function(line) {
            var trimmed = line.trim();
            if (!trimmed) return "";
            if (trimmed.startsWith('-') || trimmed.startsWith('*') || /^\d+\./.test(trimmed)) {
                return '<li style="margin-bottom:4px;">' + escapeHtml(trimmed.replace(/^[-*]\s*/, '')) + '</li>';
            }
            return '<p style="margin-bottom:6px;">' + escapeHtml(trimmed) + '</p>';
        }).join('');
        if (formatted.indexOf('<li') !== -1) {
            formatted = '<ul style="padding-left:18px; margin:0; line-height:1.5;">' + formatted + '</ul>';
        }
        notes.innerHTML = prefixHtml + formatted;
    }

    // Reset progress container and action buttons
    var prog = document.getElementById('update-modal-progress');
    if (prog) prog.style.display = 'none';

    var btnUpdate = document.getElementById('btn-start-update');
    if (btnUpdate) {
        btnUpdate.style.display = 'inline-flex';
        btnUpdate.disabled = false;
        btnUpdate.innerText = isReinstall ? "Reinstall Now" : "Update Now";
    }

    var btnLater = document.getElementById('btn-update-later');
    if (btnLater) {
        btnLater.style.display = (info.mandatory && !isReinstall) ? 'none' : 'inline-flex';
    }

    modal.style.display = 'flex';
}

async function closeUpdateModal() {
    if (isUpdateDownloading) {
        if (!(await showConfirmDialog("Cancel Update Download", "An update download is currently in progress. Do you want to cancel it?", "Cancel Download", "#dc2626"))) {
            return;
        }
        if (window.pywebview && pywebview.api && pywebview.api.cancel_update_download) {
            pywebview.api.cancel_update_download();
        }
        isUpdateDownloading = false;
    }
    var modal = document.getElementById('update-modal');
    if (modal) modal.style.display = 'none';
}

function startUpdateDownload() {
    var btnUpdate = document.getElementById('btn-start-update');
    var isRetry = btnUpdate && btnUpdate.innerText.toLowerCase().includes("retry");

    var proceedWithDownload = function(targetUrl) {
        isUpdateDownloading = true;

        var prog = document.getElementById('update-modal-progress');
        if (prog) prog.style.display = 'block';

        var bar = document.getElementById('update-progress-bar');
        if (bar) bar.style.width = '0%';

        var pct = document.getElementById('update-progress-percent');
        if (pct) pct.innerText = '0%';

        var status = document.getElementById('update-progress-status');
        if (status) {
            status.style.color = 'var(--text-secondary)';
            status.innerText = 'Connecting to server...';
        }

        if (btnUpdate) btnUpdate.disabled = true;

        var btnLater = document.getElementById('btn-update-later');
        if (btnLater) btnLater.style.display = 'none';

        var forceReinstall = !!(currentUpdateInfo && (currentUpdateInfo._forceReinstall || currentUpdateInfo.same_version_rebuild));
        pywebview.api.download_and_install_update(targetUrl || null, null, null, null, forceReinstall).then(function(res) {
            if (res && res.status === 'error') {
                isUpdateDownloading = false;
                if (status) {
                    status.style.color = 'var(--danger, #ef4444)';
                    status.innerText = "Download failed: " + res.message;
                }
                if (btnUpdate) {
                    btnUpdate.disabled = false;
                    btnUpdate.innerText = "Retry Update";
                }
                if (btnLater) btnLater.style.display = 'inline-flex';
                showToast(res.message, "error");
            }
        }).catch(function(err) {
            isUpdateDownloading = false;
            if (status) {
                status.style.color = 'var(--danger, #ef4444)';
                status.innerText = "Download error: " + err;
            }
            if (btnUpdate) {
                btnUpdate.disabled = false;
                btnUpdate.innerText = "Retry Update";
            }
            if (btnLater) btnLater.style.display = 'inline-flex';
            showToast("Download failed: " + err, "error");
        });
    };

    if (isRetry || !currentUpdateInfo || !currentUpdateInfo.update_url) {
        var status = document.getElementById('update-progress-status');
        if (status) status.innerText = 'Fetching latest update package link...';
        pywebview.api.check_for_updates(true).then(function(res) {
            if (res && res.update_available && res.update_url) {
                currentUpdateInfo = res;
                proceedWithDownload(res.update_url);
            } else if (res && res.update_url) {
                currentUpdateInfo = res;
                proceedWithDownload(res.update_url);
            } else {
                proceedWithDownload(currentUpdateInfo ? currentUpdateInfo.update_url : null);
            }
        }).catch(function() {
            proceedWithDownload(currentUpdateInfo ? currentUpdateInfo.update_url : null);
        });
    } else {
        proceedWithDownload(currentUpdateInfo.update_url);
    }
}

// Global callback invoked by Python UpdateService
window.onUpdateDownloadProgress = function(percent, statusText, completed, error) {
    var bar = document.getElementById('update-progress-bar');
    if (bar) bar.style.width = Math.min(100, Math.max(0, percent)) + '%';

    var pct = document.getElementById('update-progress-percent');
    if (pct) pct.innerText = percent + '%';

    var status = document.getElementById('update-progress-status');
    if (status) status.innerText = statusText || '';

    if (error) {
        isUpdateDownloading = false;
        if (status) status.style.color = 'var(--danger, #ef4444)';
        var btnUpdate = document.getElementById('btn-start-update');
        if (btnUpdate) {
            btnUpdate.disabled = false;
            btnUpdate.innerText = "Retry Update";
        }
        var btnLater = document.getElementById('btn-update-later');
        if (btnLater) btnLater.style.display = 'inline-flex';
        showToast("Update error: " + error, "error");
    } else if (completed) {
        isUpdateDownloading = false;
        if (status) {
            status.style.color = 'var(--success, #10b981)';
            status.innerText = "Update ready! Launching installer and restarting...";
        }
    }
};

// Escape helper for release notes HTML rendering
function escapeHtml(text) {
    if (!text) return "";
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}
