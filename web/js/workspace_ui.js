/* ═══════════════════════════════════════════════════════════════
   TI Studio Pro v3.2 — Multi-Engagement Workspace & Project UI
   Allows auditors to switch between named audit projects,
   isolate audit databases, and export/import .tiaudit packages.
   ═══════════════════════════════════════════════════════════════ */

var _currentProjects = [];
var _activeProjectSlug = "default";

async function loadWorkspaceProjects() {
    try {
        if (window.pywebview && pywebview.api && pywebview.api.list_projects) {
            var res = await pywebview.api.list_projects();
            if (res && res.projects) {
                _currentProjects = res.projects;
                _activeProjectSlug = res.active_slug || "default";
                _renderProjectDropdown();
            }
        }
    } catch(e) {
        console.error("Error loading workspace projects:", e);
    }
}

function _renderProjectDropdown() {
    var btn = document.getElementById('project-selector-btn');
    var label = document.getElementById('project-selector-label');
    if (!btn || !label) return;

    var activeProj = _currentProjects.find(p => p.slug === _activeProjectSlug);
    var name = activeProj ? activeProj.name : "Default Workspace";
    label.textContent = name;
}

function toggleProjectMenu(event) {
    if (event) event.stopPropagation();
    var menu = document.getElementById('project-dropdown-menu');
    if (!menu) {
        _createProjectMenu();
        menu = document.getElementById('project-dropdown-menu');
    }
    if (menu) {
        menu.style.display = (menu.style.display === 'none' || !menu.style.display) ? 'block' : 'none';
    }
}

function _createProjectMenu() {
    var menu = document.createElement('div');
    menu.id = 'project-dropdown-menu';
    menu.style.cssText = `
        position: absolute;
        top: 48px;
        right: 180px;
        width: 280px;
        background: var(--bg-card, #1e293b);
        border: 1px solid var(--border-color, #334155);
        border-radius: 8px;
        box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);
        padding: 8px;
        z-index: 99999;
        display: block;
    `;

    var listHtml = _currentProjects.map(p => `
        <div class="project-menu-item" onclick="selectProject('${_escHtml(p.slug)}')" style="display: flex; justify-content: space-between; align-items: center; padding: 8px 10px; border-radius: 6px; cursor: pointer; font-size: 0.82rem; color: var(--text-primary, #f8fafc); background: ${p.slug === _activeProjectSlug ? 'rgba(59, 130, 246, 0.15)' : 'transparent'};">
            <div>
                <div style="font-weight: ${p.slug === _activeProjectSlug ? '700' : '500'};">${_escHtml(p.name)}</div>
                <div style="font-size: 0.7rem; color: var(--text-muted, #94a3b8);">${_escHtml(p.description || 'No description')}</div>
            </div>
            ${p.slug === _activeProjectSlug ? '<span style="color: #3b82f6; font-weight: 700;">✓</span>' : ''}
        </div>
    `).join('');

    menu.innerHTML = `
        <div style="font-size: 0.72rem; font-weight: 700; color: var(--text-muted, #94a3b8); text-transform: uppercase; padding: 4px 8px 8px 8px; border-bottom: 1px solid var(--border-color, #334155);">
            Audit Engagement Workspaces
        </div>
        <div style="max-height: 180px; overflow-y: auto; margin: 4px 0;">
            ${listHtml}
        </div>
        <div style="border-top: 1px solid var(--border-color, #334155); padding-top: 6px; display: flex; flex-direction: column; gap: 4px;">
            <button class="btn btn-secondary btn-sm" onclick="openNewProjectModal()" style="width: 100%; justify-content: center; font-size: 0.78rem;">
                ➕ New Engagement
            </button>
            <div style="display: flex; gap: 4px;">
                <button class="btn btn-secondary btn-sm" onclick="exportActiveProject()" style="flex: 1; justify-content: center; font-size: 0.75rem;" title="Export workspace to .tiaudit bundle">
                    📦 Export
                </button>
                <button class="btn btn-secondary btn-sm" onclick="importProjectDialog()" style="flex: 1; justify-content: center; font-size: 0.75rem;" title="Import .tiaudit bundle">
                    📥 Import
                </button>
            </div>
        </div>
    `;

    document.body.appendChild(menu);

    // Close on click outside
    document.addEventListener('click', function(e) {
        if (!menu.contains(e.target) && e.target.id !== 'project-selector-btn') {
            menu.style.display = 'none';
        }
    });
}

window.onProjectSwitched = function(res) {
    if (!res || !res.active_project) return;
    _activeProjectSlug = res.active_project;
    _renderProjectDropdown();
    loadWorkspaceProjects();
    if (typeof clearActiveWorkspaceData === 'function') {
        clearActiveWorkspaceData();
    } else if (typeof initAnalyserFiles === 'function') {
        initAnalyserFiles();
    }
};

async function selectProject(slug) {
    if (slug === _activeProjectSlug) {
        var menu = document.getElementById('project-dropdown-menu');
        if (menu) menu.style.display = 'none';
        return;
    }

    try {
        if (typeof showProgress === 'function') showProgress('Switching workspace...');
        var res = await pywebview.api.switch_project(slug);
        if (typeof hideProgress === 'function') hideProgress();

        if (res && (res.status === 'success' || res.status === 'switched')) {
            _activeProjectSlug = slug;
            _renderProjectDropdown();
            var menu = document.getElementById('project-dropdown-menu');
            if (menu) menu.remove();
            showToast('Switched to workspace: ' + (res.name || res.active_project || slug), 'success');
            // Reload view state safely without deleting the newly selected project's DB
            if (typeof clearActiveWorkspaceData === 'function') {
                clearActiveWorkspaceData();
            } else if (typeof initAnalyserFiles === 'function') {
                initAnalyserFiles();
            }
        } else {
            showToast('Failed to switch workspace: ' + (res ? (res.error || 'Unknown error') : 'Unknown error'), 'error');
        }
    } catch(e) {
        if (typeof hideProgress === 'function') hideProgress();
        showToast('Error switching workspace: ' + e, 'error');
    }
}

function openNewProjectModal() {
    var menu = document.getElementById('project-dropdown-menu');
    if (menu) menu.style.display = 'none';

    var modal = document.getElementById('new-project-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'new-project-modal';
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal-content" style="width: 420px;">
                <div class="modal-header">
                    <h3>➕ New Audit Engagement Workspace</h3>
                    <button class="modal-close" onclick="closeNewProjectModal()">✕</button>
                </div>
                <div class="modal-body" style="padding: 20px 24px; display: flex; flex-direction: column; gap: 14px;">
                    <div>
                        <label style="font-size: 0.8rem; font-weight: 600; color: var(--text-secondary, #cbd5e1); display: block; margin-bottom: 4px;">Engagement / Treasury Name *</label>
                        <input type="text" id="new-project-name" placeholder="e.g. Audit of Treasury Bhopal (2024-25)" style="width: 100%; padding: 8px 12px; font-size: 0.85rem;" />
                    </div>
                    <div>
                        <label style="font-size: 0.8rem; font-weight: 600; color: var(--text-secondary, #cbd5e1); display: block; margin-bottom: 4px;">Description / Memo Ref (Optional)</label>
                        <input type="text" id="new-project-desc" placeholder="e.g. Compliance Audit Party No 3" style="width: 100%; padding: 8px 12px; font-size: 0.85rem;" />
                    </div>
                </div>
                <div class="modal-footer" style="gap: 10px;">
                    <button class="btn btn-secondary" onclick="closeNewProjectModal()">Cancel</button>
                    <button class="btn btn-primary" onclick="submitCreateProject()">Create Workspace</button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
    }
    modal.style.display = 'flex';
    var inp = document.getElementById('new-project-name');
    if (inp) {
        inp.value = "";
        inp.focus();
    }
}

function closeNewProjectModal() {
    var modal = document.getElementById('new-project-modal');
    if (modal) modal.style.display = 'none';
}

async function submitCreateProject() {
    var nameInp = document.getElementById('new-project-name');
    var descInp = document.getElementById('new-project-desc');
    var name = (nameInp ? nameInp.value : '').trim();
    var desc = (descInp ? descInp.value : '').trim();

    if (!name) {
        showToast('Please enter an engagement name', 'warning');
        return;
    }

    try {
        if (typeof showProgress === 'function') showProgress('Creating workspace...');
        var res = await pywebview.api.create_project(name, desc);
        if (typeof hideProgress === 'function') hideProgress();

        var projObj = (res && res.project) ? res.project : res;
        var createdSlug = projObj ? projObj.slug : '';
        if (res && (res.status === 'success' || createdSlug) && createdSlug) {
            closeNewProjectModal();
            showToast('Created workspace: ' + (projObj.name || createdSlug), 'success');
            await loadWorkspaceProjects();
            selectProject(createdSlug);
        } else {
            showToast('Failed to create project: ' + ((res && res.error) || 'Unknown error'), 'error');
        }
    } catch(e) {
        if (typeof hideProgress === 'function') hideProgress();
        showToast('Error creating project: ' + e, 'error');
    }
}

async function exportActiveProject() {
    var menu = document.getElementById('project-dropdown-menu');
    if (menu) menu.style.display = 'none';

    try {
        if (typeof showProgress === 'function') showProgress('Exporting workspace bundle (.tiaudit)...');
        var res = await pywebview.api.export_project(_activeProjectSlug);
        if (typeof hideProgress === 'function') hideProgress();

        var outPath = res ? (res.file || res.package_path) : '';
        if (res && (res.status === 'success' || outPath) && outPath) {
            showToast('Workspace exported: ' + outPath, 'success');
        } else {
            showToast('Export failed: ' + (res ? (res.error || 'Unknown error') : 'Unknown error'), 'error');
        }
    } catch(e) {
        if (typeof hideProgress === 'function') hideProgress();
        showToast('Export error: ' + e, 'error');
    }
}

async function importProjectDialog() {
    var menu = document.getElementById('project-dropdown-menu');
    if (menu) menu.style.display = 'none';

    try {
        var res = await pywebview.api.import_project_dialog();
        if (res && res.cancelled) return;
        var importedSlug = res ? (res.imported_slug || res.slug) : '';
        if (res && (res.status === 'success' || res.status === 'imported') && importedSlug) {
            showToast('Imported workspace: ' + (res.name || importedSlug), 'success');
            await loadWorkspaceProjects();
            selectProject(importedSlug);
        } else if (res && res.error) {
            showToast('Import failed: ' + res.error, 'error');
        }
    } catch(e) {
        showToast('Import error: ' + e, 'error');
    }
}

// Auto-load on page start
window.addEventListener('DOMContentLoaded', function() {
    setTimeout(loadWorkspaceProjects, 800);
});
