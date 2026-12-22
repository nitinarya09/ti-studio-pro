/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro — Home Page (Responsive & Dynamic Fit)
   ═══════════════════════════════════════════════════════════════ */

function initHome() {
    var panel = document.getElementById('panel-home');
    if (!panel) return;
    
    panel.innerHTML =
        '<div class="home-container">' +
            '<div id="home-user-area" style="display:flex; justify-content:flex-end; align-items:center; gap:10px; margin-bottom:12px; width:100%; max-width:960px; flex-wrap:wrap;"></div>' +
            '<!-- Hero Banner -->' +
            '<div class="hero-banner">' +
                '<div class="hero-glow"></div>' +
                '<img src="assets/Icon.png" alt="TI Studio Pro Logo" class="hero-logo" onerror="this.style.display=\'none\'" />' +
                '<div class="hero-content">' +
                    '<div class="hero-badge">' +
                        '<span class="hero-badge-dot"></span>' +
                        '<span>MP TREASURY AUDIT &amp; FORENSIC SUITE</span>' +
                    '</div>' +
                    '<h1 class="hero-title">Treasury Inspection — Studio Pro</h1>' +
                '</div>' +
            '</div>' +

            '<!-- Module Cards Grid (Exactly 6 Tiles) -->' +
            '<div class="home-grid">' +
                
                '<!-- 1. POL Analyser -->' +
                '<div class="action-card home-card" role="button" tabindex="0" onclick="navigate(\'analyser\')">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-blue">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/><line x1="2" y1="20" x2="22" y2="20"/></svg>' +
                        '</div>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">POL Analyser</div>' +
                        '<p class="home-card-desc">Analyse payment order lists for duplicate payments, single account multiple beneficiaries, bill splitting, and forensic red flags.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-blue">' +
                        '<span>Launch Inspector</span> →' +
                    '</div>' +
                '</div>' +

                '<!-- 2. PayRoll Analyser -->' +
                '<div class="action-card home-card" role="button" tabindex="0" onclick="navigate(\'payroll\')">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-green">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="14" x="2" y="5" rx="2"/><line x1="2" x2="22" y1="10" y2="10"/><circle cx="12" cy="15" r="2"/></svg>' +
                        '</div>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">PayRoll Analyser</div>' +
                        '<p class="home-card-desc">Verify payroll records, basic pay anomalies, allowances, and DDO cross-checks.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-green">' +
                        '<span>Launch Inspector</span> →' +
                    '</div>' +
                '</div>' +

                '<!-- 3. POL Downloader -->' +
                '<div id="card-home-downloader" class="action-card home-card dev-only" role="button" tabindex="0" onclick="navigate(\'downloader\')">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-purple">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>' +
                        '</div>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">POL Downloader</div>' +
                        '<p class="home-card-desc">Automatically fetch payment order lists and treasury reports directly from IFMS portal.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-purple">' +
                        '<span>Open Downloader</span> →' +
                    '</div>' +
                '</div>' +

                '<!-- 4. Paybill Downloader -->' +
                '<div id="card-home-payroll-downloader" class="action-card home-card home-card-orange dev-only" role="button" tabindex="0" onclick="navigate(\'payroll_downloader\')">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-orange">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" x2="8" y1="13" y2="13"/><line x1="16" x2="8" y1="17" y2="17"/><polyline points="10 9 9 9 8 9"/></svg>' +
                        '</div>' +
                        '<span class="badge badge-dev dev-only">DEV</span>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">Paybill Downloader</div>' +
                        '<p class="home-card-desc">Automated multi-month batch download of DDO Paybill XLS directly from IFMS portal.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-orange">' +
                        '<span>Open Paybill DL</span> →' +
                    '</div>' +
                '</div>' +

                '<!-- 5. Voucher Downloader -->' +
                '<div id="card-home-voucher-downloader" class="action-card home-card home-card-cyan dev-only" role="button" tabindex="0" onclick="navigate(\'voucher_downloader\')">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-cyan">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M12 18v-6"/><path d="m9 15 3 3 3-3"/></svg>' +
                        '</div>' +
                        '<span class="badge badge-dev-cyan dev-only">DEV</span>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">Voucher Downloader</div>' +
                        '<p class="home-card-desc">Automated retrieval of voucher documents, schedules, and sanction orders from IFMS.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-cyan">' +
                        '<span>Open Voucher DL</span> →' +
                    '</div>' +
                '</div>' +

                '<!-- 6. Omni-Search -->' +
                '<div class="action-card home-card home-card-omni" role="button" tabindex="0" onclick="openOmniSearch()">' +
                    '<div class="home-card-header">' +
                        '<div class="action-card-icon home-icon-blue">' +
                            '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>' +
                        '</div>' +
                        '<kbd class="home-kbd">Ctrl + K</kbd>' +
                    '</div>' +
                    '<div class="home-card-body">' +
                        '<div class="action-card-title home-card-title">Omni-Search &amp; Dossier</div>' +
                        '<p class="home-card-desc">Instant 360° global lookup across Bank Accounts, Vouchers, UTRs, and Beneficiaries.</p>' +
                    '</div>' +
                    '<div class="home-card-footer home-footer-omni">' +
                        '<span>Open Omni-Search</span> →' +
                    '</div>' +
                '</div>' +

            '</div>' +
        '</div>';

    // Immediately restore user controls header if authenticated session exists
    if (typeof window.injectUserHeader === 'function') {
        window.injectUserHeader(window.currentUserProfile);
    }
}
