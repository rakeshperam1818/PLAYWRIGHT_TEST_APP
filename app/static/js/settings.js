/* Settings page — enterprise / repo CRUD */

function colIndexToLetter(idx) {
    if (idx == null || idx < 0) return '';
    return String.fromCharCode(65 + idx);
}

function colLetterToIndex(letter) {
    const l = (letter || '').trim().toUpperCase();
    if (!l) return -1;
    const code = l.charCodeAt(0) - 65;
    return (code >= 0 && code <= 25) ? code : -1;
}

let enterprises = [];

async function loadEnterprises() {
    try {
        const resp = await fetch('/api/v1/settings/enterprises');
        const data = await resp.json();
        enterprises = data.enterprises || [];
        renderEnterprises();
        loadAwsConfig();
    } catch (e) {
        document.getElementById('enterpriseList').innerHTML =
            '<div class="text-sm text-red-400 py-4 text-center">Failed to load enterprises</div>';
    }
}

function loadAwsConfig() {
    fetch('/api/v1/settings/aws-info').then(r => r.json()).then(data => {
        document.getElementById('awsRegion').textContent = data.region || '--';
        document.getElementById('awsModel').textContent = data.model_id || '--';
    }).catch(() => {});
}

function renderEnterprises() {
    const container = document.getElementById('enterpriseList');
    if (!enterprises.length) {
        container.innerHTML = `
            <div class="card text-center py-8">
                <p class="text-slate-400 text-sm">No enterprises configured yet.</p>
                <button onclick="showAddEnterprise()" class="btn btn-primary btn-sm mt-3">+ Add Enterprise</button>
            </div>`;
        return;
    }

    container.innerHTML = enterprises.map(ent => {
        const repoRows = (ent.repos || []).map(r => `
            <div class="flex items-center justify-between py-1.5 px-3 bg-surface-dark rounded text-xs">
                <span class="text-slate-300 font-mono">${r.owner}/${r.name}</span>
                <button onclick="deleteRepo('${ent.id}', '${r.id}')" class="text-red-400 hover:text-red-300" title="Remove">
                    <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                </button>
            </div>
        `).join('');

        return `
        <div class="card" id="ent-${ent.id}">
            <div class="flex items-center justify-between">
                <div class="flex items-center gap-3">
                    <h3 class="text-sm font-bold text-white">${ent.name}</h3>
                    <span id="badge-${ent.id}" class="text-[10px] px-2 py-0.5 rounded-full bg-slate-700 text-slate-400">Not tested</span>
                </div>
                <div class="flex items-center gap-1.5">
                    <button onclick="testConnection('${ent.id}')" class="btn btn-secondary btn-sm text-[10px] py-0.5 px-2">Test Connection</button>
                    <button onclick="showEditEnterprise('${ent.id}')" class="btn btn-secondary btn-sm p-1" title="Edit">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"/></svg>
                    </button>
                    <button onclick="deleteEnterprise('${ent.id}')" class="btn btn-sm p-1 text-red-400 hover:bg-red-500/20" title="Delete">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                    </button>
                </div>
            </div>
            <div class="text-xs text-slate-500 mt-1.5">
                API URL: <span class="text-slate-400">${ent.github_api_url}</span>
                &nbsp;&middot;&nbsp; Token: <span class="text-slate-400">${ent.token_env_var || '(none)'}</span>
            </div>
            <div class="mt-3 pt-3 border-t border-surface-light">
                <div class="flex items-center justify-between mb-2">
                    <span class="text-xs font-medium text-slate-400">Repositories</span>
                    <button onclick="showAddRepo('${ent.id}')" class="text-xs text-accent hover:text-accent-hover">+ Add Repo</button>
                </div>
                <div class="space-y-1">${repoRows || '<div class="text-xs text-slate-600 py-1">No repos added</div>'}</div>
            </div>
        </div>`;
    }).join('');
}

/* Enterprise modal */
function showAddEnterprise() {
    document.getElementById('modalTitle').textContent = 'Add Enterprise';
    document.getElementById('modalEntId').value = '';
    document.getElementById('modalName').value = '';
    document.getElementById('modalApiUrl').value = 'https://api.github.com';
    document.getElementById('modalTokenVar').value = '';
    document.getElementById('enterpriseModal').style.display = 'flex';
}

function showEditEnterprise(id) {
    const ent = enterprises.find(e => e.id === id);
    if (!ent) return;
    document.getElementById('modalTitle').textContent = 'Edit Enterprise';
    document.getElementById('modalEntId').value = id;
    document.getElementById('modalName').value = ent.name;
    document.getElementById('modalApiUrl').value = ent.github_api_url;
    document.getElementById('modalTokenVar').value = ent.token_env_var;
    document.getElementById('enterpriseModal').style.display = 'flex';
}

function hideModal() {
    document.getElementById('enterpriseModal').style.display = 'none';
}

async function saveEnterprise() {
    const id = document.getElementById('modalEntId').value;
    const payload = {
        name: document.getElementById('modalName').value.trim(),
        github_api_url: document.getElementById('modalApiUrl').value.trim(),
        token_env_var: document.getElementById('modalTokenVar').value.trim(),
    };
    if (!payload.name) return;

    if (id) {
        await fetch(`/api/v1/settings/enterprises/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
    } else {
        await fetch('/api/v1/settings/enterprises', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
    }
    hideModal();
    await loadEnterprises();
}

async function deleteEnterprise(id) {
    if (!confirm('Delete this enterprise and all its repos?')) return;
    await fetch(`/api/v1/settings/enterprises/${id}`, { method: 'DELETE' });
    await loadEnterprises();
}

/* Repo modal */
function showAddRepo(entId) {
    const ent = enterprises.find(e => e.id === entId);
    document.getElementById('repoModalEntId').value = entId;
    document.getElementById('repoModalOwner').value = ent ? ent.name : '';
    document.getElementById('repoModalName').value = '';
    document.getElementById('repoModal').style.display = 'flex';
}

function hideRepoModal() {
    document.getElementById('repoModal').style.display = 'none';
}

async function saveRepo() {
    const entId = document.getElementById('repoModalEntId').value;
    const payload = {
        owner: document.getElementById('repoModalOwner').value.trim(),
        name: document.getElementById('repoModalName').value.trim(),
    };
    if (!payload.owner || !payload.name) return;
    await fetch(`/api/v1/settings/enterprises/${entId}/repos`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
    });
    hideRepoModal();
    await loadEnterprises();
}

async function deleteRepo(entId, repoId) {
    if (!confirm('Remove this repository?')) return;
    await fetch(`/api/v1/settings/enterprises/${entId}/repos/${repoId}`, { method: 'DELETE' });
    await loadEnterprises();
}

/* Test connection */
async function testConnection(entId) {
    const badge = document.getElementById(`badge-${entId}`);
    badge.textContent = 'Testing...';
    badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-yellow-900/50 text-yellow-400';
    try {
        const resp = await fetch('/api/v1/settings/test-connection', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enterprise_id: entId }),
        });
        const data = await resp.json();
        if (data.connected) {
            badge.textContent = `Connected (${data.user})`;
            badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-green-900/50 text-green-400';
        } else {
            badge.textContent = data.error || 'Failed';
            badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-red-900/50 text-red-400';
        }
    } catch {
        badge.textContent = 'Error';
        badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-red-900/50 text-red-400';
    }
}

/* ═══════════════════════════════════════════════════════════════════════
   Release Notes Projects
   ═══════════════════════════════════════════════════════════════════════ */

let rnProjects = [];

async function loadRnProjects() {
    try {
        const resp = await fetch('/api/v1/release-notes/projects');
        const data = await resp.json();
        rnProjects = data.projects || [];
        renderRnProjects();
    } catch (e) {
        document.getElementById('rnProjectList').innerHTML =
            '<div class="text-sm text-red-400 py-4 text-center">Failed to load projects</div>';
    }
}

function renderRnProjects() {
    const container = document.getElementById('rnProjectList');
    if (!rnProjects.length) {
        container.innerHTML = `
            <div class="card text-center py-8">
                <p class="text-slate-400 text-sm">No release notes projects configured yet.</p>
                <p class="text-xs text-slate-600 mt-1">Add a project by pointing to a local OneDrive-synced Excel file.</p>
                <button onclick="showAddProject()" class="btn btn-primary btn-sm mt-3">+ Add Project</button>
            </div>`;
        return;
    }

    container.innerHTML = rnProjects.map(p => {
        const modeLabel = p.mode === 'local'
            ? `<span class="text-[10px] px-2 py-0.5 rounded-full bg-emerald-900/50 text-emerald-400">Local File</span>`
            : `<span class="text-[10px] px-2 py-0.5 rounded-full bg-blue-900/50 text-blue-400">Graph API</span>`;

        const pathDisplay = p.mode === 'local'
            ? `<div class="text-xs text-slate-500 mt-1.5 font-mono truncate" title="${esc(p.local_path)}">${esc(p.local_path)}</div>`
            : `<div class="text-xs text-slate-500 mt-1.5">Drive Item: <span class="font-mono text-slate-400">${esc(p.drive_item_id)}</span></div>`;

        const entName = enterprises.find(e => e.id === p.enterprise_id)?.name || p.enterprise_id || '(none)';
        const repoDisplay = p.repo_owner && p.repo_name
            ? `${esc(p.repo_owner)}/${esc(p.repo_name)}`
            : '(not mapped)';

        return `
        <div class="card">
            <div class="flex items-center justify-between">
                <div class="flex items-center gap-3">
                    <h3 class="text-sm font-bold text-white">${esc(p.project_name)}</h3>
                    ${modeLabel}
                </div>
                <div class="flex items-center gap-1.5">
                    <button onclick="showEditProject('${p.id}')" class="btn btn-secondary btn-sm p-1" title="Edit">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"/></svg>
                    </button>
                    <button onclick="deleteRnProject('${p.id}')" class="btn btn-sm p-1 text-red-400 hover:bg-red-500/20" title="Delete">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                    </button>
                </div>
            </div>
            ${pathDisplay}
            <div class="mt-2 pt-2 border-t border-surface-light flex items-center gap-4 text-xs text-slate-500">
                <span>Sheet format: <span class="text-slate-400">${esc(p.sheet_name_format)}</span></span>
                <span>Enterprise: <span class="text-slate-400">${esc(entName)}</span></span>
                <span>Repo: <span class="text-slate-400 font-mono">${repoDisplay}</span></span>
            </div>
        </div>`;
    }).join('');
}

function populateEnterpriseDropdown() {
    const sel = document.getElementById('rnModalEnterprise');
    sel.innerHTML = '<option value="">Select enterprise...</option>' +
        enterprises.map(e => `<option value="${e.id}">${esc(e.name)}</option>`).join('');
}

function showAddProject() {
    document.getElementById('rnModalTitle').textContent = 'Add Release Notes Project';
    document.getElementById('rnModalId').value = '';
    document.getElementById('rnModalName').value = '';
    document.getElementById('rnModalMode').value = 'local';
    document.getElementById('rnModalPath').value = '';
    document.getElementById('rnModalDriveId').value = '';
    document.getElementById('rnModalSheetFmt').value = '%B %Y';
    document.getElementById('rnModalEnterprise').value = '';
    document.getElementById('rnModalRepoOwner').value = '';
    document.getElementById('rnModalRepoName').value = '';
    document.getElementById('rnModalColPR').value = '';
    document.getElementById('rnModalColPRUrl').value = '';
    document.getElementById('rnPathValidation').innerHTML = '';
    populateEnterpriseDropdown();
    toggleRnMode();
    document.getElementById('rnProjectModal').style.display = 'flex';
}

function showEditProject(id) {
    const p = rnProjects.find(x => x.id === id);
    if (!p) return;
    document.getElementById('rnModalTitle').textContent = 'Edit Release Notes Project';
    document.getElementById('rnModalId').value = id;
    document.getElementById('rnModalName').value = p.project_name;
    document.getElementById('rnModalMode').value = p.mode;
    document.getElementById('rnModalPath').value = p.local_path;
    document.getElementById('rnModalDriveId').value = p.drive_item_id;
    document.getElementById('rnModalSheetFmt').value = p.sheet_name_format;
    document.getElementById('rnModalRepoOwner').value = p.repo_owner;
    document.getElementById('rnModalRepoName').value = p.repo_name;
    document.getElementById('rnModalColPR').value = colIndexToLetter(p.col_pr_number);
    document.getElementById('rnModalColPRUrl').value = colIndexToLetter(p.col_pr_url);
    document.getElementById('rnPathValidation').innerHTML = '';
    populateEnterpriseDropdown();
    document.getElementById('rnModalEnterprise').value = p.enterprise_id;
    toggleRnMode();
    document.getElementById('rnProjectModal').style.display = 'flex';
}

function hideRnModal() {
    document.getElementById('rnProjectModal').style.display = 'none';
}

function toggleRnMode() {
    const mode = document.getElementById('rnModalMode').value;
    document.getElementById('rnLocalFields').style.display = mode === 'local' ? '' : 'none';
    document.getElementById('rnGraphFields').style.display = mode === 'graph' ? '' : 'none';
    document.getElementById('rnModeHint').textContent = mode === 'local'
        ? 'Reads the Excel file directly from your local OneDrive-synced folder. No Azure credentials needed.'
        : 'Reads the Excel file via Microsoft Graph API. Requires Azure AD app registration.';
}

async function validateRnPath() {
    const path = document.getElementById('rnModalPath').value.trim();
    const el = document.getElementById('rnPathValidation');
    if (!path) {
        el.innerHTML = '<span class="text-xs text-red-400">Please enter a file path</span>';
        return;
    }
    el.innerHTML = '<span class="text-xs text-slate-400">Checking...</span>';
    try {
        const resp = await fetch('/api/v1/release-notes/validate-file', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path }),
        });
        const data = await resp.json();
        if (data.valid) {
            el.innerHTML = `<span class="text-xs text-green-400">Valid! Sheets found: ${data.sheets.map(s => '<code class="bg-surface-dark px-1 py-0.5 rounded text-slate-300">' + esc(s) + '</code>').join(', ')}</span>`;
        } else {
            el.innerHTML = `<span class="text-xs text-red-400">${esc(data.error)}</span>`;
        }
    } catch {
        el.innerHTML = '<span class="text-xs text-red-400">Validation failed</span>';
    }
}

async function saveRnProject() {
    const id = document.getElementById('rnModalId').value;
    const payload = {
        project_name: document.getElementById('rnModalName').value.trim(),
        mode: document.getElementById('rnModalMode').value,
        local_path: document.getElementById('rnModalPath').value.trim(),
        drive_item_id: document.getElementById('rnModalDriveId').value.trim(),
        sheet_name_format: document.getElementById('rnModalSheetFmt').value,
        enterprise_id: document.getElementById('rnModalEnterprise').value,
        repo_owner: document.getElementById('rnModalRepoOwner').value.trim(),
        repo_name: document.getElementById('rnModalRepoName').value.trim(),
        col_pr_number: colLetterToIndex(document.getElementById('rnModalColPR').value),
        col_pr_url: colLetterToIndex(document.getElementById('rnModalColPRUrl').value),
    };
    if (!payload.project_name) return;

    if (id) {
        await fetch(`/api/v1/release-notes/projects/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
    } else {
        await fetch('/api/v1/release-notes/projects', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
    }
    hideRnModal();
    await loadRnProjects();
}

async function deleteRnProject(id) {
    if (!confirm('Delete this release notes project?')) return;
    await fetch(`/api/v1/release-notes/projects/${id}`, { method: 'DELETE' });
    await loadRnProjects();
}

function esc(str) {
    if (!str) return '';
    const d = document.createElement('div');
    d.textContent = String(str);
    return d.innerHTML;
}

/* Init */
document.addEventListener('DOMContentLoaded', () => {
    loadEnterprises();
    loadRnProjects();
});
