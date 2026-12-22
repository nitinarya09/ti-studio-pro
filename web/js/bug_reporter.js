// ==============================================================================
// TI Studio Pro v3.4.4 — Bug Reporting & Evidentiary Feedback Controller
// In-App Modal, Multi-Attachment Picker, Clipboard Screenshot Paste (Ctrl+V),
// and Google Apps Script Webhook Submission / Standalone Zip Exporter
// ==============================================================================

var bugReportAttachments = [];
var bugReportDiagnostics = null;
var isSubmittingBugReport = false;

function initBugReporter() {
    // Global keyboard shortcut: Ctrl+Shift+B opens Bug Report modal
    document.addEventListener('keydown', function(e) {
        if (e.ctrlKey && e.shiftKey && (e.key === 'B' || e.key === 'b')) {
            e.preventDefault();
            openBugReportModal();
        }
    });

    // Clipboard paste event listener for instant screenshot capture
    window.addEventListener('paste', function(e) {
        var modal = document.getElementById('bug-report-modal');
        if (!modal || modal.style.display === 'none') return;

        var clipboardData = e.clipboardData || (e.originalEvent && e.originalEvent.clipboardData);
        if (!clipboardData || !clipboardData.items) return;

        for (var i = 0; i < clipboardData.items.length; i++) {
            var item = clipboardData.items[i];
            if (item.kind === 'file' && item.type.indexOf('image/') !== -1) {
                var file = item.getAsFile();
                if (file) {
                    processPastedImageFile(file);
                }
            }
        }
    });
}

function processPastedImageFile(file) {
    var reader = new FileReader();
    reader.onload = function(evt) {
        var dataUrl = evt.target.result;
        var b64 = dataUrl.split(',')[1];
        var mime = file.type || 'image/png';
        var ext = mime === 'image/jpeg' ? '.jpg' : '.png';
        var ts = new Date().toTimeString().split(' ')[0].replace(/:/g, '');
        var fname = 'screenshot_' + ts + ext;

        var sizeBytes = file.size || Math.round((b64.length * 3) / 4);
        var sizeStr = sizeBytes < 1024 * 1024 
            ? (sizeBytes / 1024).toFixed(1) + ' KB' 
            : (sizeBytes / (1024 * 1024)).toFixed(1) + ' MB';

        bugReportAttachments.push({
            filename: fname,
            mime_type: mime,
            size_bytes: sizeBytes,
            size_str: sizeStr,
            is_image: true,
            data_base64: b64,
            preview_url: dataUrl
        });

        renderBugReportAttachments();
        if (typeof showToast === 'function') {
            showToast('📸 Screenshot pasted from clipboard!', 'success');
        }
    };
    reader.readAsDataURL(file);
}

function openBugReportModal() {
    var modal = document.getElementById('bug-report-modal');
    if (!modal) return;

    modal.style.display = 'flex';

    // Reset attachments
    bugReportAttachments = [];
    renderBugReportAttachments();

    // Fetch fresh diagnostics
    if (window.pywebview && pywebview.api && pywebview.api.get_bug_report_diagnostics) {
        pywebview.api.get_bug_report_diagnostics().then(function(diag) {
            bugReportDiagnostics = diag;
            renderBugReportDiagnosticsPreview(diag);
        }).catch(function() {
            bugReportDiagnostics = { app_version: "3.4.4", os: "Windows" };
        });
    }

    // Load saved webhook URL
    if (window.pywebview && pywebview.api && pywebview.api.get_bug_report_config) {
        pywebview.api.get_bug_report_config().then(function(cfg) {
            var input = document.getElementById('bug-webhook-url-input');
            if (input && cfg && cfg.webhook_url) {
                input.value = cfg.webhook_url;
            }
        });
    }

    // Auto-focus subject input
    setTimeout(function() {
        var subj = document.getElementById('bug-report-title');
        if (subj) subj.focus();
    }, 100);
}

function closeBugReportModal() {
    var modal = document.getElementById('bug-report-modal');
    if (modal) modal.style.display = 'none';
    isSubmittingBugReport = false;
}

function renderBugReportDiagnosticsPreview(diag) {
    var preview = document.getElementById('bug-diagnostics-text');
    if (!preview || !diag) return;
    preview.textContent = [
        "App: " + (diag.app_name || "TI Studio Pro") + " v" + (diag.app_version || "3.4.4"),
        "OS: " + (diag.os || "Windows"),
        "Treasury: " + (diag.active_treasury || "None"),
        "Python: " + (diag.python_version || "3.14")
    ].join(" | ");
}

function toggleBugDiagnosticsDetail() {
    var container = document.getElementById('bug-diagnostics-detail-container');
    if (!container) return;
    container.style.display = container.style.display === 'none' ? 'block' : 'none';
    if (container.style.display === 'block' && bugReportDiagnostics) {
        container.textContent = JSON.stringify(bugReportDiagnostics, null, 2);
    }
}

function toggleBugWebhookConfig() {
    var drawer = document.getElementById('bug-webhook-drawer');
    if (!drawer) return;
    drawer.style.display = drawer.style.display === 'none' ? 'block' : 'none';
}

function saveBugWebhookConfigFromDrawer() {
    var input = document.getElementById('bug-webhook-url-input');
    if (!input) return;
    var url = input.value.trim();
    if (window.pywebview && pywebview.api && pywebview.api.save_bug_report_config) {
        pywebview.api.save_bug_report_config(url).then(function(res) {
            if (res && res.status === 'success') {
                if (typeof showToast === 'function') showToast("Webhook configuration saved!", "success");
                toggleBugWebhookConfig();
            } else {
                if (typeof showToast === 'function') showToast("Error saving webhook: " + (res ? res.message : "Unknown"), "error");
            }
        });
    }
}

function pickBugReportFiles() {
    if (!window.pywebview || !pywebview.api || !pywebview.api.pick_bug_report_attachments) {
        if (typeof showToast === 'function') showToast("File picker not ready yet", "warning");
        return;
    }

    pywebview.api.pick_bug_report_attachments().then(function(res) {
        if (res && res.status === 'success' && res.files) {
            res.files.forEach(function(f) {
                if (f.error) {
                    if (typeof showToast === 'function') showToast(f.filename + ": " + f.error, "error");
                    return;
                }
                // Check duplicate by filename
                var exists = bugReportAttachments.some(function(item) { return item.filename === f.filename; });
                if (!exists) {
                    bugReportAttachments.push(f);
                }
            });
            renderBugReportAttachments();
        } else if (res && res.status === 'error') {
            if (typeof showToast === 'function') showToast("Error selecting files: " + res.message, "error");
        }
    }).catch(function(err) {
        if (typeof showToast === 'function') showToast("Failed to pick files: " + err, "error");
    });
}

function removeBugAttachment(idx) {
    if (idx >= 0 && idx < bugReportAttachments.length) {
        bugReportAttachments.splice(idx, 1);
        renderBugReportAttachments();
    }
}

function renderBugReportAttachments() {
    var container = document.getElementById('bug-attachments-list');
    var countBadge = document.getElementById('bug-attachments-count');
    if (!container) return;

    if (countBadge) {
        countBadge.textContent = bugReportAttachments.length ? "(" + bugReportAttachments.length + ")" : "";
    }

    if (bugReportAttachments.length === 0) {
        container.innerHTML = 
            '<div style="grid-column: 1 / -1; font-size:0.78rem; color:var(--text-muted, #94a3b8); text-align:center; padding:12px 8px;">' +
                'No files attached yet. Click <strong>Browse Files</strong> or press <strong>Ctrl+V</strong> to paste a screenshot.' +
            '</div>';
        return;
    }

    container.innerHTML = '';
    bugReportAttachments.forEach(function(item, idx) {
        var card = document.createElement('div');
        card.style.cssText = 'background:var(--bg-elevated, #1e293b); border:1px solid var(--border-color, #334155); border-radius:6px; padding:6px 10px; display:flex; align-items:center; gap:8px; font-size:0.78rem; max-width:240px; overflow:hidden; position:relative;';

        var iconOrThumb = '';
        if (item.is_image && item.data_base64) {
            var src = item.preview_url || ('data:' + item.mime_type + ';base64,' + item.data_base64);
            iconOrThumb = '<img src="' + src + '" style="width:28px; height:28px; object-fit:cover; border-radius:4px; border:1px solid #475569;" alt="thumb" />';
        } else {
            var icon = item.filename.endsWith('.pdf') ? '📄' : (item.filename.endsWith('.xlsx') || item.filename.endsWith('.csv') ? '📊' : '📁');
            iconOrThumb = '<span style="font-size:1.2rem;">' + icon + '</span>';
        }

        card.innerHTML = 
            iconOrThumb +
            '<div style="flex:1; min-width:0; overflow:hidden;">' +
                '<div style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:600; color:var(--text-primary, #f8fafc);" title="' + escapeHtml(item.filename) + '">' +
                    escapeHtml(item.filename) +
                '</div>' +
                '<div style="font-size:0.7rem; color:var(--text-muted, #94a3b8);">' + (item.size_str || "") + '</div>' +
            '</div>' +
            '<button type="button" onclick="removeBugAttachment(' + idx + ')" style="background:none; border:none; color:#ef4444; font-size:1rem; cursor:pointer; padding:2px 6px; line-height:1;" title="Remove attachment">&times;</button>';

        container.appendChild(card);
    });
}

function getBugReportPayload() {
    var typeEl = document.getElementById('bug-report-type');
    var moduleEl = document.getElementById('bug-report-module');
    var titleEl = document.getElementById('bug-report-title');
    var descEl = document.getElementById('bug-report-desc');
    var nameEl = document.getElementById('bug-report-name');
    var emailEl = document.getElementById('bug-report-email');
    var diagCheck = document.getElementById('bug-include-diag');
    var webhookInput = document.getElementById('bug-webhook-url-input');

    return {
        issue_type: typeEl ? typeEl.value : 'Bug',
        module: moduleEl ? moduleEl.value : 'General',
        title: titleEl ? titleEl.value.trim() : '',
        description: descEl ? descEl.value.trim() : '',
        user_name: nameEl ? nameEl.value.trim() : '',
        user_email: emailEl ? emailEl.value.trim() : '',
        webhook_url: webhookInput ? webhookInput.value.trim() : '',
        app_version: (bugReportDiagnostics && bugReportDiagnostics.app_version) || '3.4.4',
        diagnostics: (diagCheck && diagCheck.checked) ? (bugReportDiagnostics || {}) : { app_version: "3.4.4" },
        attachments: bugReportAttachments
    };
}

function submitBugReport() {
    if (isSubmittingBugReport) return;

    var payload = getBugReportPayload();
    if (!payload.title) {
        if (typeof showToast === 'function') showToast("Please enter a subject / title for the issue.", "warning");
        var t = document.getElementById('bug-report-title');
        if (t) t.focus();
        return;
    }
    if (!payload.description) {
        if (typeof showToast === 'function') showToast("Please describe the issue or feedback.", "warning");
        var d = document.getElementById('bug-report-desc');
        if (d) d.focus();
        return;
    }

    var submitBtn = document.getElementById('btn-submit-bug-report');
    var originalBtnText = submitBtn ? submitBtn.innerHTML : '🚀 Submit Report';

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm" style="display:inline-block; width:14px; height:14px; border:2px solid #fff; border-top-color:transparent; border-radius:50%; animation:spin 0.8s linear infinite;"></span> Submitting...';
    }
    isSubmittingBugReport = true;

    if (!window.pywebview || !pywebview.api || !pywebview.api.submit_bug_report) {
        isSubmittingBugReport = false;
        if (submitBtn) { submitBtn.disabled = false; submitBtn.innerHTML = originalBtnText; }
        if (typeof showToast === 'function') showToast("Backend API not connected", "error");
        return;
    }

    pywebview.api.submit_bug_report(payload).then(function(res) {
        isSubmittingBugReport = false;
        if (submitBtn) { submitBtn.disabled = false; submitBtn.innerHTML = originalBtnText; }

        if (res && res.status === 'success') {
            if (typeof showToast === 'function') {
                showToast(res.message || "Bug report submitted successfully! Thank you.", "success");
            }
            closeBugReportModal();
            // Clear inputs
            var t = document.getElementById('bug-report-title'); if (t) t.value = '';
            var d = document.getElementById('bug-report-desc'); if (d) d.value = '';
            bugReportAttachments = [];
        } else if (res && res.status === 'no_webhook') {
            // Prompt user with friendly explanation and option to configure or export offline zip
            showBugReportNoWebhookModal(payload);
        } else {
            var errMsg = (res && res.message) ? res.message : "Submission failed.";
            if (typeof showToast === 'function') showToast(errMsg, "error");
            if (res && res.can_export_zip) {
                // Also give option to save offline zip
                showConfirmDialog('Export Offline Bundle',
                    errMsg + '\n\nWould you like to export this report as an offline .zip bundle to your Desktop instead?',
                    'Export ZIP', '#2563eb').then(function(ok) {
                    if (ok) exportBugReportZip();
                });
            }
        }
    }).catch(function(err) {
        isSubmittingBugReport = false;
        if (submitBtn) { submitBtn.disabled = false; submitBtn.innerHTML = originalBtnText; }
        if (typeof showToast === 'function') showToast("Error submitting report: " + err, "error");
    });
}

function exportBugReportZip() {
    var payload = getBugReportPayload();
    if (!payload.title && !payload.description) {
        if (typeof showToast === 'function') showToast("Please enter at least a title or description before saving.", "warning");
        return;
    }

    if (window.pywebview && pywebview.api && pywebview.api.export_bug_report_bundle) {
        pywebview.api.export_bug_report_bundle(payload).then(function(res) {
            if (res && res.status === 'success') {
                if (typeof showToast === 'function') showToast(res.message, "success");
                closeBugReportModal();
            } else if (res && res.status === 'error') {
                if (typeof showToast === 'function') showToast(res.message, "error");
            }
        }).catch(function(err) {
            if (typeof showToast === 'function') showToast("Failed to create zip bundle: " + err, "error");
        });
    }
}

function showBugReportNoWebhookModal(payload) {
    var drawer = document.getElementById('bug-webhook-drawer');
    if (drawer) {
        drawer.style.display = 'block';
        var input = document.getElementById('bug-webhook-url-input');
        if (input) input.focus();
    }
    if (typeof showToast === 'function') {
        showToast("ℹ️ Please paste your Google Apps Script Webhook URL above, or click 'Save as Zip' to save offline.", "warning");
    }
}

// Ensure init is called when document is loaded
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initBugReporter);
} else {
    initBugReporter();
}
