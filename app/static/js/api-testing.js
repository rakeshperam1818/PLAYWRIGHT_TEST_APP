/**
 * API Testing page interactivity:
 * - Send single requests
 * - Build request chains
 * - Display responses and assertion results
 */

let chainRequests = [];

// --- Tabs ---

function switchTab(btn, tabId) {
    btn.parentElement.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    btn.closest('.card').querySelectorAll('.tab-content').forEach(t => t.style.display = 'none');
    document.getElementById(tabId).style.display = 'block';
}

function switchResTab(btn, tabId) {
    document.querySelectorAll('.res-tab').forEach(t => t.style.display = 'none');
    btn.parentElement.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById(tabId).style.display = 'block';
}

// --- Headers ---

function addHeader(key, val) {
    const list = document.getElementById('headersList');
    const row = document.createElement('div');
    row.className = 'flex gap-1.5 items-center header-row';
    row.innerHTML = `
        <input type="text" class="input input-sm flex-1 header-key" placeholder="Header name" value="${escapeHtml(key || '')}">
        <input type="text" class="input input-sm flex-1 header-value" placeholder="Header value" value="${escapeHtml(val || '')}">
        <button onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-300 px-1 text-sm">&times;</button>
    `;
    list.appendChild(row);
}

function getHeaders() {
    const headers = {};
    document.querySelectorAll('.header-row').forEach(row => {
        const key = row.querySelector('.header-key').value.trim();
        const val = row.querySelector('.header-value').value.trim();
        if (key) headers[key] = val;
    });
    return headers;
}

// --- Params ---

function addParam(key, val) {
    const list = document.getElementById('paramsList');
    const row = document.createElement('div');
    row.className = 'flex gap-1.5 items-center param-row';
    row.innerHTML = `
        <input type="text" class="input input-sm flex-1 param-key" placeholder="Param name" value="${escapeHtml(key || '')}">
        <input type="text" class="input input-sm flex-1 param-value" placeholder="Param value" value="${escapeHtml(val || '')}">
        <button onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-300 px-1 text-sm">&times;</button>
    `;
    list.appendChild(row);
}

function buildUrlWithParams() {
    let url = document.getElementById('reqUrl').value.trim();
    const params = [];
    document.querySelectorAll('.param-row').forEach(row => {
        const key = row.querySelector('.param-key').value.trim();
        const val = row.querySelector('.param-value').value.trim();
        if (key) params.push(`${encodeURIComponent(key)}=${encodeURIComponent(val)}`);
    });
    if (params.length > 0) {
        const separator = url.includes('?') ? '&' : '?';
        url += separator + params.join('&');
    }
    return url;
}

// --- Auth ---

function toggleAuthFields() {
    const authType = document.getElementById('authType').value;
    document.getElementById('authFields').style.display = authType === 'none' ? 'none' : 'block';
}

// --- Assertions ---

function addAssertion() {
    const list = document.getElementById('assertionsList');
    const row = document.createElement('div');
    row.className = 'flex gap-1.5 items-center assertion-row';
    row.innerHTML = `
        <select class="input input-sm w-36 assertion-type">
            <option value="status_code">Status Code</option>
            <option value="body_contains">Body Contains</option>
            <option value="header_exists">Header Exists</option>
            <option value="json_path">JSON Path</option>
            <option value="response_time">Response Time (ms)</option>
        </select>
        <input type="text" class="input input-sm flex-1 assertion-path" placeholder="JSON path (for json_path)">
        <input type="text" class="input input-sm flex-1 assertion-expected" placeholder="Expected value">
        <input type="text" class="input input-sm w-28 assertion-extract" placeholder="Extract as">
        <button onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-300 px-1 text-sm">&times;</button>
    `;
    list.appendChild(row);
}

function getAssertions() {
    const assertions = [];
    document.querySelectorAll('.assertion-row').forEach(row => {
        const type = row.querySelector('.assertion-type').value;
        const expected = row.querySelector('.assertion-expected').value.trim();
        const jsonPath = row.querySelector('.assertion-path').value.trim();
        const extractVar = row.querySelector('.assertion-extract').value.trim();
        assertions.push({ type, expected, json_path: jsonPath, extract_var: extractVar });
    });
    return assertions;
}

// --- Send Request ---

async function sendRequest() {
    const method = document.getElementById('reqMethod').value;
    const url = buildUrlWithParams();
    if (!url) return;

    const btn = document.getElementById('sendBtn');
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div>';

    try {
        const res = await fetch('/api/v1/api-test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                method: method,
                url: url,
                headers: getHeaders(),
                body: document.getElementById('reqBody').value,
                body_type: document.getElementById('bodyType').value,
                auth_type: document.getElementById('authType').value,
                auth_value: document.getElementById('authValue')?.value || '',
                assertions: getAssertions(),
            }),
        });
        const data = await res.json();
        displayResponse(data);
    } catch (e) {
        displayResponseError(e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Send';
    }
}

function displayResponse(data) {
    document.getElementById('resPlaceholder').style.display = 'none';
    document.getElementById('resBody').style.display = 'block';
    document.getElementById('resActions').style.display = 'flex';

    // Status badge
    const statusEl = document.getElementById('resStatus');
    statusEl.style.display = 'inline-flex';
    const statusCode = data.status_code || 0;
    const statusClass = statusCode >= 200 && statusCode < 300 ? 'badge-passed' :
                        statusCode >= 400 ? 'badge-failed' : 'badge-pending';
    statusEl.className = `badge ${statusClass}`;
    statusEl.textContent = statusCode;

    // Duration
    const durEl = document.getElementById('resDuration');
    durEl.style.display = 'inline';
    durEl.textContent = `${data.duration_ms}ms`;

    // Body
    let body = data.body || '';
    try {
        body = JSON.stringify(JSON.parse(body), null, 2);
    } catch (e) { /* not JSON */ }
    document.getElementById('resBody').textContent = body;

    // Headers
    const headersList = document.getElementById('resHeadersList');
    headersList.innerHTML = '';
    Object.entries(data.headers || {}).forEach(([k, v]) => {
        const row = document.createElement('div');
        row.className = 'flex gap-2 py-1 border-b border-surface-light';
        row.innerHTML = `<span class="text-indigo-300 font-medium w-48 shrink-0">${escapeHtml(k)}</span><span class="text-slate-300 break-all">${escapeHtml(v)}</span>`;
        headersList.appendChild(row);
    });

    // Assertions
    const assertionsList = document.getElementById('resAssertionsList');
    assertionsList.innerHTML = '';
    (data.assertions || []).forEach(a => {
        const cls = a.passed ? 'border-green-500/30 bg-green-500/5' : 'border-red-500/30 bg-red-500/5';
        const icon = a.passed ? '<span class="text-green-400">PASS</span>' : '<span class="text-red-400">FAIL</span>';
        const div = document.createElement('div');
        div.className = `p-2 rounded border ${cls}`;
        div.innerHTML = `
            <div class="flex items-center justify-between">
                <span class="text-slate-300">${a.type}</span>
                ${icon}
            </div>
            <div class="text-[10px] text-slate-400 mt-1">Expected: ${escapeHtml(a.expected)} | Actual: ${escapeHtml(a.actual)}</div>
        `;
        assertionsList.appendChild(div);
    });

    if (data.error) {
        const errDiv = document.createElement('div');
        errDiv.className = 'p-2 rounded border border-red-500/30 bg-red-500/5 text-red-300 text-xs mt-2';
        errDiv.textContent = data.error;
        assertionsList.appendChild(errDiv);
    }
}

function displayResponseError(message) {
    document.getElementById('resPlaceholder').style.display = 'none';
    document.getElementById('resBody').style.display = 'block';
    document.getElementById('resBody').textContent = `Error: ${message}`;
}

function copyResponse() {
    const body = document.getElementById('resBody').textContent;
    navigator.clipboard.writeText(body);
}

function formatResponse() {
    const el = document.getElementById('resBody');
    try {
        const obj = JSON.parse(el.textContent);
        el.textContent = JSON.stringify(obj, null, 2);
    } catch (e) { /* not JSON */ }
}

function updateMethodColor() {
    const method = document.getElementById('reqMethod').value;
    const select = document.getElementById('reqMethod');
    select.className = `input w-28 shrink-0 method-${method.toLowerCase()}`;
}

// --- Chain Builder ---

function addToChain() {
    const method = document.getElementById('reqMethod').value;
    const url = buildUrlWithParams();
    if (!url) return;

    chainRequests.push({
        id: `req-${chainRequests.length + 1}`,
        method: method,
        url: url,
        headers: getHeaders(),
        body: document.getElementById('reqBody').value,
        body_type: document.getElementById('bodyType').value,
        auth_type: document.getElementById('authType').value,
        auth_value: document.getElementById('authValue')?.value || '',
        assertions: getAssertions(),
    });

    renderChain();
    document.getElementById('chainVars').style.display = 'block';
}

function removeFromChain(idx) {
    chainRequests.splice(idx, 1);
    renderChain();
}

function renderChain() {
    const list = document.getElementById('chainList');
    list.innerHTML = '';
    chainRequests.forEach((req, idx) => {
        const div = document.createElement('div');
        div.className = 'flex items-center justify-between p-2 rounded bg-surface-dark';
        const methodClass = `method-${req.method.toLowerCase()}`;
        div.innerHTML = `
            <div class="flex items-center gap-2">
                <span class="text-xs font-bold ${methodClass}">${req.method}</span>
                <span class="text-slate-300 truncate max-w-[250px]">${escapeHtml(req.url)}</span>
            </div>
            <button onclick="removeFromChain(${idx})" class="text-red-400 hover:text-red-300 text-sm">&times;</button>
        `;
        list.appendChild(div);
    });
}

async function runChain() {
    if (chainRequests.length === 0) return;

    let variables = {};
    try {
        variables = JSON.parse(document.getElementById('chainVariables').value || '{}');
    } catch (e) { /* ignore */ }

    try {
        const res = await fetch('/api/v1/api-chain', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: `API Chain ${new Date().toLocaleTimeString()}`,
                requests: chainRequests,
                variables: variables,
            }),
        });
        const data = await res.json();
        displayChainResults(data);
    } catch (e) {
        console.error('Chain failed:', e);
    }
}

function displayChainResults(data) {
    const panel = document.getElementById('chainResultsPanel');
    panel.style.display = 'block';

    const list = document.getElementById('chainResults');
    list.innerHTML = '';

    (data.results || []).forEach((r, idx) => {
        const cls = r.passed ? 'border-l-green-400' : 'border-l-red-400';
        const div = document.createElement('div');
        div.className = `p-2 rounded bg-surface border-l-2 ${cls}`;
        div.innerHTML = `
            <div class="flex justify-between">
                <span>Request ${idx + 1} - Status ${r.status_code}</span>
                <span class="${r.passed ? 'text-green-400' : 'text-red-400'}">${r.passed ? 'PASS' : 'FAIL'}</span>
            </div>
            <div class="text-[10px] text-slate-500 mt-0.5">${r.duration_ms}ms ${r.error ? '| ' + r.error : ''}</div>
        `;
        list.appendChild(div);
    });

    const reportLink = document.getElementById('chainReportLink');
    if (data.report_id) {
        reportLink.innerHTML = `<a href="/reports/view/${data.report_id}" target="_blank" class="text-xs text-indigo-400 hover:underline">View Report</a>`;
    }
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str || '';
    return div.innerHTML;
}

document.addEventListener('DOMContentLoaded', () => {
    addHeader('Content-Type', 'application/json');
    updateMethodColor();
});
