/* PR Test Analyser frontend logic */

let currentAnalysisId = null;
let currentAnalysisText = '';
let currentPrInfo = {};
let ws = null;

let _rnReturnProject = null;
let _rnReturnRow = null;

const PR_TARGET_URL_KEY = 'UI_LAST_TARGET_URL';

function persistPrTargetUrl(val) {
    const t = (val || '').trim();
    try { localStorage.setItem(PR_TARGET_URL_KEY, t); } catch (_) {}
}

function restorePrTargetUrl() {
    try {
        const saved = localStorage.getItem(PR_TARGET_URL_KEY) || '';
        const inp = document.getElementById('prTargetUrlInput');
        if (inp && saved) inp.value = saved;
    } catch (_) {}
}

/* ── Init ────────────────────────────────────────────────────────────── */

document.addEventListener('DOMContentLoaded', () => {
    restorePrTargetUrl();
    loadEnterprises().then(() => {
        prefillFromQueryParams();
    });
    loadHistory();
});

/* ── Enterprise / Repo dropdowns ─────────────────────────────────────── */

async function loadEnterprises() {
    try {
        const resp = await fetch('/api/v1/pr/enterprises');
        const data = await resp.json();
        const sel = document.getElementById('enterpriseSelect');
        sel.innerHTML = '<option value="">Select enterprise...</option>';
        (data.enterprises || []).forEach(e => {
            sel.innerHTML += `<option value="${e.id}" data-name="${e.name}">${e.name}</option>`;
        });
    } catch (e) {
        console.error('Failed to load enterprises:', e);
    }
}

async function prefillFromQueryParams() {
    const params = new URLSearchParams(window.location.search);
    const entId = params.get('enterprise_id');
    const repoOwner = params.get('repo_owner');
    const repoName = params.get('repo_name');
    const prNum = params.get('pr_number');
    const rnProject = params.get('rn_project');
    const rnRow = params.get('rn_row');

    if (!entId) return;

    _rnReturnProject = rnProject;
    _rnReturnRow = rnRow;

    window.history.replaceState({}, '', window.location.pathname);

    const entSel = document.getElementById('enterpriseSelect');
    entSel.value = entId;

    await onEnterpriseChange();

    const repoSel = document.getElementById('repoSelect');
    if (repoOwner && repoName) {
        repoSel.value = `${repoOwner}/${repoName}`;
    } else if (repoName) {
        const match = Array.from(repoSel.options).find(o =>
            o.value.toLowerCase().endsWith('/' + repoName.toLowerCase())
        );
        if (match) repoSel.value = match.value;
    }

    if (prNum) {
        document.getElementById('prNumber').value = prNum;
    }

    if (prNum && repoSel.value) {
        startAnalysis();
    }
}

async function onEnterpriseChange() {
    const entId = document.getElementById('enterpriseSelect').value;
    const repoSel = document.getElementById('repoSelect');
    repoSel.innerHTML = '<option value="">Select repo...</option>';
    repoSel.disabled = true;
    if (!entId) return;

    try {
        const resp = await fetch(`/api/v1/pr/enterprises/${entId}/repos`);
        const data = await resp.json();
        (data.repos || []).forEach(r => {
            repoSel.innerHTML += `<option value="${r.owner}/${r.name}">${r.owner}/${r.name}</option>`;
        });
        repoSel.disabled = false;
    } catch (e) {
        console.error('Failed to load repos:', e);
    }
}

/* ── Analysis ────────────────────────────────────────────────────────── */

function startAnalysis() {
    const entId = document.getElementById('enterpriseSelect').value;
    const repoVal = document.getElementById('repoSelect').value;
    const prNum = document.getElementById('prNumber').value;

    if (!entId || !repoVal || !prNum) {
        alert('Please select enterprise, repository and enter a PR number.');
        return;
    }

    const [repoOwner, repoName] = repoVal.split('/');

    currentPrInfo = {
        enterprise_id: entId,
        repo_owner: repoOwner,
        repo_name: repoName,
        pr_number: parseInt(prNum),
    };

    resetUI();
    connectWebSocket(currentPrInfo);
}

function resetUI() {
    currentAnalysisId = null;
    currentAnalysisText = '';

    document.getElementById('emptyState').style.display = 'none';
    document.getElementById('prInfoCard').style.display = 'none';
    document.getElementById('analysisCard').style.display = 'none';
    document.getElementById('errorCard').style.display = 'none';
    document.getElementById('actionBar').style.display = 'none';
    document.getElementById('analysisContent').innerHTML = '';

    document.getElementById('statusBar').style.display = 'block';
    document.getElementById('statusText').textContent = 'Connecting...';
    document.getElementById('statusSpinner').style.display = 'block';

    document.getElementById('analyseBtn').disabled = true;
    document.getElementById('analyseBtn').classList.add('opacity-50');
}

function connectWebSocket(prInfo) {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const sessionId = 'pr-' + Date.now();
    ws = new WebSocket(`${proto}://${location.host}/ws/pr-analysis/${sessionId}`);

    ws.onopen = () => {
        ws.send(JSON.stringify({
            action: 'analyse',
            ...prInfo,
        }));
    };

    ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        handleWSMessage(msg);
    };

    ws.onerror = () => {
        showError('WebSocket connection failed. Falling back to REST API...');
        fallbackToREST(prInfo);
    };

    ws.onclose = () => {
        enableAnalyseBtn();
    };
}

function handleWSMessage(msg) {
    switch (msg.type) {
        case 'status':
            document.getElementById('statusText').textContent = msg.message;
            break;

        case 'pr_info':
            showPRInfo(msg);
            break;

        case 'chunk':
            currentAnalysisText += msg.text;
            renderAnalysis();
            break;

        case 'complete':
            currentAnalysisId = msg.analysis_id;
            document.getElementById('statusBar').style.display = 'none';
            document.getElementById('analysisDuration').textContent = `Completed in ${msg.duration_s}s`;
            document.getElementById('actionBar').style.display = 'flex';
            document.getElementById('actionBarInfo').textContent = `Analysis ${msg.analysis_id} completed in ${msg.duration_s}s`;
            showRnReturnButton(msg.analysis_id, msg.duration_s);
            enableAnalyseBtn();
            loadHistory();
            break;

        case 'error':
            showError(msg.message);
            enableAnalyseBtn();
            break;
    }
}

async function fallbackToREST(prInfo) {
    document.getElementById('statusText').textContent = 'Running analysis (this may take 30-60s)...';

    try {
        const resp = await fetch('/api/v1/pr/analyse', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(prInfo),
        });
        const data = await resp.json();

        if (data.error) {
            showError(data.error);
            return;
        }

        currentAnalysisId = data.analysis_id;
        currentAnalysisText = data.analysis_text;

        showPRInfo({
            title: data.pr_title,
            author: data.pr_author,
            base_branch: data.base_branch,
            head_branch: data.head_branch,
            changed_files: data.changed_files,
            file_count: data.changed_files.length,
        });

        renderAnalysis();
        document.getElementById('statusBar').style.display = 'none';
        document.getElementById('analysisDuration').textContent = `Completed in ${data.duration_s}s`;
        document.getElementById('actionBar').style.display = 'flex';
        document.getElementById('actionBarInfo').textContent = `Analysis ${data.analysis_id} completed in ${data.duration_s}s`;
        showRnReturnButton(data.analysis_id, data.duration_s);
        loadHistory();
    } catch (e) {
        showError('Analysis failed: ' + e.message);
    }
    enableAnalyseBtn();
}

function showPRInfo(info) {
    document.getElementById('prInfoCard').style.display = 'block';
    document.getElementById('prTitle').textContent = info.title || '--';
    document.getElementById('prNumberBadge').textContent = `#${currentPrInfo.pr_number}`;
    document.getElementById('prAuthor').textContent = info.author || '--';
    document.getElementById('prBase').textContent = info.base_branch || '--';
    document.getElementById('prHead').textContent = info.head_branch || '--';
    document.getElementById('prFileCount').textContent = info.file_count || '--';

    const fileList = document.getElementById('prFileList');
    fileList.innerHTML = (info.changed_files || []).map(f =>
        `<span class="text-[10px] px-2 py-0.5 rounded bg-surface-dark text-slate-400 font-mono">${f}</span>`
    ).join('');
}

function renderAnalysis() {
    document.getElementById('analysisCard').style.display = 'block';
    const content = document.getElementById('analysisContent');
    try {
        content.innerHTML = marked.parse(currentAnalysisText);
    } catch {
        content.textContent = currentAnalysisText;
    }
    content.scrollTop = content.scrollHeight;
}

function showError(message) {
    document.getElementById('statusBar').style.display = 'none';
    document.getElementById('errorCard').style.display = 'block';
    document.getElementById('errorText').textContent = message;
    enableAnalyseBtn();
}

function enableAnalyseBtn() {
    const btn = document.getElementById('analyseBtn');
    btn.disabled = false;
    btn.classList.remove('opacity-50');
}

/* ── Release Notes Return ────────────────────────────────────────────── */

function showRnReturnButton(analysisId, durationS) {
    if (_rnReturnProject === null || _rnReturnRow === null) return;

    const existing = document.getElementById('rnReturnBtn');
    if (existing) existing.remove();

    const params = new URLSearchParams({
        rn_action: 'mark_tested',
        rn_project: _rnReturnProject,
        rn_row: _rnReturnRow,
        analysis_id: analysisId || '',
        duration: durationS || '',
    });

    const btn = document.createElement('a');
    btn.id = 'rnReturnBtn';
    btn.href = `/?${params.toString()}`;
    btn.className = 'btn btn-sm px-4 py-2 text-white font-semibold no-underline inline-flex items-center';
    btn.style.background = '#059669';
    btn.onmouseover = function() { this.style.background = '#10b981'; };
    btn.onmouseout = function() { this.style.background = '#059669'; };
    btn.innerHTML = `
        <svg class="w-4 h-4 mr-1.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/></svg>
        Mark Tested & Return to Dashboard
    `;

    const actionBtns = document.querySelector('#actionBar .flex.items-center.gap-2');
    if (actionBtns) {
        actionBtns.insertBefore(btn, actionBtns.firstChild);
    }
}

/* ── Run Tests (opens UI Testing manual page with shared pr-test session) ─ */

function runTestsFromAnalysis() {
    if (!currentAnalysisId) return;
    const inpEl = document.getElementById('prTargetUrlInput');
    const inpUrl = inpEl ? inpEl.value.trim() : '';
    if (!inpUrl) {
        inpEl && inpEl.focus();
        inpEl && (inpEl.style.borderColor = '#f87171');
        setTimeout(() => { if (inpEl) inpEl.style.borderColor = ''; }, 2000);
        alert('Enter the App URL to test before running (see the field above the button).');
        return;
    }
    persistPrTargetUrl(inpUrl);
    const q = new URLSearchParams({
        session: 'pr-test',
        pr_run: '1',
        analysis_id: currentAnalysisId,
        target_url: inpUrl,
    });
    window.location.href = '/ui?' + q.toString();
}

/* ── Post to PR ──────────────────────────────────────────────────────── */

function postToPR() {
    if (!currentAnalysisId || !currentAnalysisText) return;

    const commentBody = `## Playwright Test Hub — PR Analysis\n\n${currentAnalysisText}\n\n---\n_Generated by [Playwright Test Hub](${location.origin}) at ${new Date().toISOString()}_`;
    document.getElementById('prCommentBody').value = commentBody;
    document.getElementById('postPrModal').style.display = 'flex';
}

async function confirmPostToPR() {
    const btn = document.getElementById('confirmPostBtn');
    btn.disabled = true;
    btn.textContent = 'Posting...';

    try {
        const resp = await fetch('/api/v1/pr/comment', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                enterprise_id: currentPrInfo.enterprise_id,
                repo_owner: currentPrInfo.repo_owner,
                repo_name: currentPrInfo.repo_name,
                pr_number: currentPrInfo.pr_number,
                comment_body: document.getElementById('prCommentBody').value,
            }),
        });
        const data = await resp.json();

        if (data.error) {
            alert('Error: ' + data.error);
        } else if (data.posted) {
            document.getElementById('postPrModal').style.display = 'none';
            const url = data.comment_url;
            if (url) {
                const open = confirm('Comment posted successfully! Open in browser?');
                if (open) window.open(url, '_blank');
            } else {
                alert('Comment posted successfully!');
            }
        }
    } catch (e) {
        alert('Failed to post comment: ' + e.message);
    }

    btn.disabled = false;
    btn.textContent = 'Post Comment';
}

/* ── History ─────────────────────────────────────────────────────────── */

async function loadHistory() {
    try {
        const resp = await fetch('/api/v1/pr/analyses');
        const data = await resp.json();
        const items = data.analyses || [];
        const drawer = document.getElementById('historyDrawer');
        const list = document.getElementById('historyList');

        if (!items.length) {
            drawer.style.display = 'none';
            return;
        }

        drawer.style.display = 'block';
        list.innerHTML = items.map(a => `
            <div class="flex items-center justify-between py-1 px-2 rounded hover:bg-surface-light cursor-pointer" onclick="loadPastAnalysis('${a.id}')">
                <div class="flex items-center gap-2">
                    <span class="text-slate-400">${a.repo}</span>
                    <span class="text-accent">#${a.pr_number}</span>
                    <span class="text-slate-500 truncate max-w-[250px]">${a.pr_title}</span>
                </div>
                <span class="text-slate-600 text-[10px]">${a.duration_s}s</span>
            </div>
        `).join('');
    } catch (e) {
        console.error('Failed to load history:', e);
    }
}

function toggleHistory() {
    const body = document.getElementById('historyBody');
    const chevron = document.getElementById('historyChevron');
    if (body.style.display === 'none') {
        body.style.display = 'block';
        chevron.classList.remove('rotate-180');
    } else {
        body.style.display = 'none';
        chevron.classList.add('rotate-180');
    }
}

async function loadPastAnalysis(analysisId) {
    try {
        const resp = await fetch(`/api/v1/pr/analyses/${analysisId}`);
        const data = await resp.json();
        if (data.error) return;

        currentAnalysisId = data.id;
        currentAnalysisText = data.analysis_text;
        currentPrInfo = {
            enterprise_id: data.enterprise_id,
            repo_owner: data.repo_owner,
            repo_name: data.repo_name,
            pr_number: data.pr_number,
        };

        document.getElementById('emptyState').style.display = 'none';
        document.getElementById('statusBar').style.display = 'none';
        document.getElementById('errorCard').style.display = 'none';

        showPRInfo({
            title: data.pr_title,
            author: data.pr_author,
            base_branch: data.base_branch,
            head_branch: data.head_branch,
            changed_files: data.changed_files,
            file_count: data.changed_files.length,
        });
        renderAnalysis();

        document.getElementById('analysisDuration').textContent = `Completed in ${data.duration_s}s`;
        document.getElementById('actionBar').style.display = 'flex';
        document.getElementById('actionBarInfo').textContent = `Analysis ${data.id} — ${data.duration_s}s`;
    } catch (e) {
        console.error('Failed to load analysis:', e);
    }
}
