// web/js/license_ui.js
// TI Studio Pro v3.4.4 — Enterprise Workstation License Activation & Management UI

(function() {
    function _escHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    window.handleLicenseActivationRequired = function(licInfo) {
        var existing = document.getElementById('workstation-activation-overlay');
        if (existing) existing.remove();

        var hwid = (licInfo && licInfo.hwid) || 'FETCHING-HWID...';
        var reason = (licInfo && licInfo.message) || 'Activation required for this computer.';
        var isExpired = (licInfo && licInfo.reason === 'EXPIRED');

        var overlay = document.createElement('div');
        overlay.id = 'workstation-activation-overlay';
        overlay.style.cssText = `
            position: fixed;
            top: 0; left: 0; right: 0; bottom: 0;
            background: rgba(10, 10, 15, 0.94);
            backdrop-filter: blur(14px);
            z-index: 99999999;
            display: flex;
            align-items: center;
            justify-content: center;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            color: #f8fafc;
            padding: 20px;
            box-sizing: border-box;
        `;

        overlay.innerHTML = `
            <div style="max-width: 580px; width: 100%; background: #181824; border: 1.5px solid ${isExpired ? '#f59e0b' : '#3b82f6'}; border-radius: 16px; padding: 32px 28px; box-shadow: 0 25px 60px rgba(0,0,0,0.6); animation: fadeInModal 0.25s ease-out;">
                
                <div style="text-align: center; margin-bottom: 22px;">
                    <div style="width: 64px; height: 64px; border-radius: 50%; background: ${isExpired ? 'rgba(245,158,11,0.15)' : 'rgba(59,130,246,0.15)'}; border: 2px solid ${isExpired ? '#f59e0b' : '#3b82f6'}; display: flex; align-items: center; justify-content: center; margin: 0 auto 14px auto; font-size: 2rem;">
                        ${isExpired ? '⏳' : '🛡️'}
                    </div>
                    <h2 style="font-size: 1.35rem; font-weight: 800; color: #ffffff; margin: 0 0 6px 0; letter-spacing: 0.3px;">
                        TI STUDIO PRO ACTIVATION
                    </h2>
                    <p style="font-size: 0.85rem; color: #94a3b8; margin: 0;">
                        ${isExpired ? 'Your workstation license has expired.' : 'A valid license key is required to activate this workstation.'}
                    </p>
                </div>

                <!-- Status Banner -->
                <div style="font-size: 0.86rem; color: ${isExpired ? '#fef08a' : '#cbd5e1'}; background: ${isExpired ? 'rgba(245,158,11,0.12)' : 'rgba(30,41,59,0.7)'}; border: 1px solid ${isExpired ? 'rgba(245,158,11,0.3)' : 'rgba(255,255,255,0.08)'}; border-radius: 8px; padding: 10px 14px; margin-bottom: 20px; line-height: 1.45;">
                    ℹ️ ${_escHtml(reason)}
                </div>

                <!-- HWID Section -->
                <div style="margin-bottom: 18px;">
                    <label style="display: block; font-size: 0.76rem; font-weight: 700; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 6px;">
                        Your Workstation Hardware ID (HWID):
                    </label>
                    <div style="display: flex; gap: 8px;">
                        <input id="activation-hwid-val" type="text" readonly value="${_escHtml(hwid)}" style="flex: 1; font-family: monospace; font-size: 0.86rem; background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 9px 12px; color: #38bdf8; font-weight: 600; outline: none; user-select: all;" />
                        <button id="activation-copy-hwid-btn" onclick="copyActivationHwid()" style="padding: 9px 14px; background: #334155; hover:background: #475569; color: #ffffff; border: none; border-radius: 8px; font-weight: 600; font-size: 0.8rem; cursor: pointer; display: flex; align-items: center; gap: 6px; white-space: nowrap;">
                            📋 Copy HWID
                        </button>
                    </div>
                    <small style="display: block; margin-top: 5px; font-size: 0.74rem; color: #64748b;">
                        Provide this HWID to your administrator to generate an activation key.
                    </small>
                </div>

                <!-- Key Input Section -->
                <div style="margin-bottom: 20px;">
                    <label style="display: block; font-size: 0.76rem; font-weight: 700; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 6px;">
                        Enter License Key:
                    </label>
                    <textarea id="activation-key-input" placeholder="Paste your license key here (e.g. TISP-ACT-...)" rows="3" style="width: 100%; box-sizing: border-box; font-family: monospace; font-size: 0.8rem; background: #0b0f19; border: 1px solid #334155; border-radius: 8px; padding: 10px 12px; color: #f8fafc; outline: none; resize: vertical;"></textarea>
                    <div id="activation-feedback" style="margin-top: 8px; font-size: 0.82rem; min-height: 20px; display: none;"></div>
                </div>

                <!-- Actions -->
                <div style="display: flex; gap: 10px; justify-content: flex-end; align-items: center;">
                    <button onclick="if(window.pywebview && pywebview.api && pywebview.api.close_app) { pywebview.api.close_app(); } else { window.close(); }" style="padding: 10px 18px; border-radius: 8px; background: transparent; color: #94a3b8; border: 1px solid #334155; font-weight: 600; cursor: pointer; font-size: 0.84rem;">
                        Exit
                    </button>
                    <button id="activate-license-btn" onclick="submitActivationKey()" style="padding: 10px 24px; border-radius: 8px; background: #2563eb; color: #ffffff; border: none; font-weight: 700; cursor: pointer; font-size: 0.86rem; box-shadow: 0 4px 14px rgba(37,99,235,0.4); display: flex; align-items: center; gap: 8px;">
                        🚀 Activate License
                    </button>
                </div>

            </div>
        `;

        document.body.appendChild(overlay);

        // Auto fetch HWID if missing
        if (!hwid || hwid === 'FETCHING-HWID...') {
            if (window.pywebview && pywebview.api && pywebview.api.get_machine_hwid) {
                pywebview.api.get_machine_hwid().then(function(realHwid) {
                    var inp = document.getElementById('activation-hwid-val');
                    if (inp && realHwid) inp.value = realHwid;
                });
            }
        }
    };

    window.copyActivationHwid = function() {
        var inp = document.getElementById('activation-hwid-val');
        if (!inp) return;
        var text = inp.value.trim();
        if (text) {
            navigator.clipboard.writeText(text).then(function() {
                var btn = document.getElementById('activation-copy-hwid-btn');
                if (btn) {
                    btn.innerHTML = '✓ Copied!';
                    btn.style.background = '#059669';
                    setTimeout(function() {
                        btn.innerHTML = '📋 Copy HWID';
                        btn.style.background = '#334155';
                    }, 2000);
                }
            });
        }
    };

    window.submitActivationKey = async function() {
        var keyInput = document.getElementById('activation-key-input');
        var feedback = document.getElementById('activation-feedback');
        var btn = document.getElementById('activate-license-btn');
        if (!keyInput) return;

        var rawKey = keyInput.value.trim();
        if (!rawKey) {
            feedback.style.display = 'block';
            feedback.style.color = '#f87171';
            feedback.innerHTML = '⚠️ Please paste a license key into the box above.';
            return;
        }

        btn.disabled = true;
        btn.innerHTML = '⏳ Verifying Cryptographic Signature...';
        feedback.style.display = 'none';

        try {
            if (!window.pywebview || !pywebview.api || !pywebview.api.activate_license) {
                throw new Error("Pywebview bridge is not ready.");
            }

            var result = await pywebview.api.activate_license(rawKey);

            if (result && result.success) {
                feedback.style.display = 'block';
                feedback.style.color = '#34d399';
                var lic = result.license || {};
                var planLabel = lic.plan_label || lic.plan || 'Activated';
                var expDate = lic.expires_date || 'Lifetime';
                feedback.innerHTML = `✓ ${result.message} [${planLabel} | Valid: ${expDate}]`;

                btn.style.background = '#059669';
                btn.innerHTML = '✓ License Activated!';

                setTimeout(function() {
                    var overlay = document.getElementById('workstation-activation-overlay');
                    if (overlay) overlay.remove();
                    if (typeof showToast === 'function') {
                        showToast('TI Studio Pro Activated: ' + planLabel, 'success');
                    }
                    // Refresh Settings UI if present
                    if (typeof loadLicenseSettingsCard === 'function') {
                        loadLicenseSettingsCard();
                    }
                }, 1200);

            } else {
                btn.disabled = false;
                btn.innerHTML = '🚀 Activate License';
                feedback.style.display = 'block';
                feedback.style.color = '#f87171';
                feedback.innerHTML = `❌ ${result.error || 'Invalid or rejected license key.'}`;
            }

        } catch (err) {
            btn.disabled = false;
            btn.innerHTML = '🚀 Activate License';
            feedback.style.display = 'block';
            feedback.style.color = '#f87171';
            feedback.innerHTML = `❌ Error activating license: ${err.message || err}`;
        }
    };

})();
