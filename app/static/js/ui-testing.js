/**
 * UI Testing page interactivity:
 * - Mode toggle (Manual / Full E2E)
 * - Navigate, scan, build steps, run new/all, display results
 * - Suggested tests after scan
 * - Full E2E autonomous crawl
 */

let detectedElements = [];
let pageLocators = [];
let pageLocatorsUrl = '';
let locatorsDrawerOpen = true;
let testSteps = [];
let suggestedTests = [];
let currentMode = 'manual';

/** PR Analyser run-tests / otp-login must use the same session as the live browser for this flow */
const PR_ANALYSER_SESSION_ID = 'pr-test';
const UI_LAST_TARGET_URL_KEY = 'UI_LAST_TARGET_URL';
let uiPrRunAnalysisId = null;
let _uiPrOtpCredentialsSent = false;

function persistUiLastTargetUrl(url) {
    const t = (url || '').trim();
    if (!t) return;
    try {
        localStorage.setItem(UI_LAST_TARGET_URL_KEY, t);
    } catch (_) {
        /* ignore */
    }
}

// ---------- Mode Toggle ----------

function switchMode(mode) {
    currentMode = mode;
    const manualPanel = document.getElementById('manualModePanel');
    const e2ePanel = document.getElementById('e2eModePanel');
    const manualBtn = document.getElementById('modeManualBtn');
    const e2eBtn = document.getElementById('modeE2eBtn');

    if (mode === 'manual') {
        manualPanel.style.display = 'block';
        e2ePanel.style.display = 'none';
        manualBtn.className = 'flex-1 btn btn-sm text-center btn-primary';
        e2eBtn.className = 'flex-1 btn btn-sm text-center btn-secondary';
    } else {
        manualPanel.style.display = 'none';
        e2ePanel.style.display = 'block';
        manualBtn.className = 'flex-1 btn btn-sm text-center btn-secondary';
        e2eBtn.className = 'flex-1 btn btn-sm text-center btn-primary';
    }
}

// ---------- Navigation ----------

function navigateTo() {
    const url = document.getElementById('targetUrl').value.trim();
    if (!url) return;
    persistUiLastTargetUrl(url);
    wsSendNavigate(url);
    document.getElementById('browserUrl').textContent = url;
    logConsole('info', `Navigating to ${url}...`);
}

// ---------- Scan from Target URL ----------

async function scanSelectors() {
    const url = document.getElementById('targetUrl').value.trim();
    if (!url) {
        logConsole('error', 'Enter a URL first');
        return;
    }
    logConsole('info', 'Scanning page for selectors...');

    try {
        const res = await fetch('/api/v1/selectors/scan', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, session_id: SESSION_ID }),
        });
        const data = await res.json();
        detectedElements = data.elements || [];
        logConsole('info', `Found ${detectedElements.length} interactive elements`);
        showPageLocators(data.url, detectedElements);
        await fetchSuggestedTests();
    } catch (e) {
        logConsole('error', `Scan failed: ${e.message}`);
    }
}

// ---------- Scan Current Page ----------

async function scanCurrentPage() {
    const btn = document.getElementById('scanPageBtn');
    const origHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Scanning...';
    logConsole('info', 'Scanning current page for locators...');

    try {
        const res = await fetch('/api/v1/selectors/scan-current', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: SESSION_ID }),
        });
        const data = await res.json();
        const elements = data.elements || [];

        detectedElements = elements;
        showPageLocators(data.url, elements);
        logConsole('info', `Scanned ${elements.length} locators on ${data.url}`);
        await fetchSuggestedTests();
    } catch (e) {
        logConsole('error', `Scan failed: ${e.message}`);
    } finally {
        btn.disabled = false;
        btn.innerHTML = origHtml;
    }
}

// ---------- Suggested Tests ----------

async function fetchSuggestedTests() {
    try {
        const res = await fetch('/api/v1/selectors/suggest-tests', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: SESSION_ID }),
        });
        const data = await res.json();
        suggestedTests = data.suggestions || [];
        renderSuggested();
    } catch (e) {
        logConsole('error', `Suggest tests failed: ${e.message}`);
    }
}

function renderSuggested() {
    const panel = document.getElementById('suggestedPanel');
    const list = document.getElementById('suggestedList');
    if (!suggestedTests.length) {
        panel.style.display = 'none';
        return;
    }
    panel.style.display = 'block';
    list.innerHTML = '';
    suggestedTests.forEach((s, idx) => {
        const div = document.createElement('div');
        div.className = 'flex items-center justify-between p-1.5 bg-surface-dark rounded hover:bg-surface-light transition cursor-pointer';
        div.innerHTML = `
            <div class="flex-1 min-w-0">
                <span class="text-slate-300 truncate block">${escapeHtml(s.name)}</span>
                ${s.description ? `<span class="text-[10px] text-slate-500">${escapeHtml(s.description)}</span>` : ''}
            </div>
            <button onclick="event.stopPropagation(); addSuggested(${idx})" class="btn btn-success btn-sm text-[10px] py-0.5 px-2 shrink-0 ml-2">Add</button>
        `;
        list.appendChild(div);
    });
}

function addSuggested(idx) {
    const s = suggestedTests[idx];
    if (!s || !s.steps) return;
    s.steps.forEach(step => {
        testSteps.push({ action: step.action, selector: step.selector || '', value: step.value || '' });
    });
    renderSteps();
    logConsole('info', `Added ${s.steps.length} step(s) from: ${s.name}`);
}

function addAllSuggested() {
    let count = 0;
    suggestedTests.forEach(s => {
        (s.steps || []).forEach(step => {
            testSteps.push({ action: step.action, selector: step.selector || '', value: step.value || '' });
            count++;
        });
    });
    renderSteps();
    logConsole('info', `Added ${count} steps from ${suggestedTests.length} suggestions`);
}

// ---------- Page Locators Drawer ----------

function showPageLocators(url, elements) {
    pageLocators = elements;
    pageLocatorsUrl = url;

    const drawer = document.getElementById('pageLocatorsDrawer');
    drawer.style.display = 'block';

    document.getElementById('pageLocatorUrl').textContent = url;
    document.getElementById('pageLocatorCount').textContent = `${elements.length} locators`;
    document.getElementById('pageLocatorFilter').value = '';

    renderPageLocators(elements);
}

function toggleLocatorsDrawer() {
    locatorsDrawerOpen = !locatorsDrawerOpen;
    const body = document.getElementById('pageLocatorsBody');
    const chevron = document.getElementById('locatorChevron');
    body.style.maxHeight = locatorsDrawerOpen ? '220px' : '0px';
    chevron.style.transform = locatorsDrawerOpen ? 'rotate(0deg)' : 'rotate(-90deg)';
}

function renderPageLocators(elements) {
    const container = document.getElementById('pageLocatorsList');
    container.innerHTML = '';

    elements.forEach((el) => {
        const row = document.createElement('div');
        row.className = 'element-row flex items-center gap-2 p-1 rounded cursor-pointer transition';
        row.onclick = () => useSelector(el);

        const vis = el.is_visible
            ? '<span class="w-1.5 h-1.5 rounded-full bg-green-400 shrink-0"></span>'
            : '<span class="w-1.5 h-1.5 rounded-full bg-slate-500 shrink-0"></span>';

        const selectorPreview = el.element_id
            ? `#${el.element_id}`
            : el.css_selector.length > 50
                ? el.css_selector.substring(0, 47) + '...'
                : el.css_selector;

        row.innerHTML = `
            ${vis}
            <span class="px-1.5 py-0.5 bg-surface-light rounded text-[10px] font-mono text-indigo-300 shrink-0">${el.tag}</span>
            <span class="truncate text-slate-300 flex-1" title="${escapeAttr(el.css_selector)}">${el.text || selectorPreview}</span>
            <span class="text-[9px] text-slate-500 font-mono shrink-0 max-w-[140px] truncate" title="${escapeAttr(el.xpath)}">${selectorPreview}</span>
        `;
        container.appendChild(row);
    });
}

function filterPageLocators() {
    const query = document.getElementById('pageLocatorFilter').value.toLowerCase();
    const filtered = pageLocators.filter(el =>
        el.tag.includes(query) ||
        (el.text || '').toLowerCase().includes(query) ||
        el.css_selector.toLowerCase().includes(query) ||
        el.xpath.toLowerCase().includes(query) ||
        (el.element_id || '').toLowerCase().includes(query)
    );
    renderPageLocators(filtered);
}

async function generatePomForCurrentPage() {
    if (!pageLocatorsUrl) return;
    try {
        const res = await fetch('/api/v1/selectors/pom', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: pageLocatorsUrl, class_name: 'GeneratedPage', session_id: SESSION_ID }),
        });
        const data = await res.json();
        document.getElementById('pomPanel').style.display = 'block';
        document.getElementById('pomCode').textContent = data.code;
        logConsole('info', `POM generated for ${pageLocatorsUrl}`);
    } catch (e) {
        logConsole('error', `POM generation failed: ${e.message}`);
    }
}

function copyLocatorsJson() {
    const json = JSON.stringify(pageLocators.map(el => ({
        tag: el.tag, text: el.text,
        css: el.css_selector, xpath: el.xpath,
        id: el.element_id, visible: el.is_visible,
    })), null, 2);
    navigator.clipboard.writeText(json);
    logConsole('info', `Copied ${pageLocators.length} locators as JSON`);
}

function useSelector(el) {
    addStep(el.css_selector);
}

async function generatePom() {
    const url = document.getElementById('targetUrl').value.trim();
    if (!url) return;

    try {
        const res = await fetch('/api/v1/selectors/pom', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, class_name: 'GeneratedPage', session_id: SESSION_ID }),
        });
        const data = await res.json();
        document.getElementById('pomPanel').style.display = 'block';
        document.getElementById('pomCode').textContent = data.code;
        logConsole('info', 'POM class generated');
    } catch (e) {
        logConsole('error', `POM generation failed: ${e.message}`);
    }
}

function copyPom() {
    const code = document.getElementById('pomCode').textContent;
    navigator.clipboard.writeText(code);
    logConsole('info', 'POM code copied to clipboard');
}

// ---------- Test Step Builder ----------

const ACTIONS = [
    'navigate', 'click', 'fill', 'select', 'hover', 'wait',
    'assert_text', 'assert_visible', 'assert_url', 'assert_title',
    'screenshot', 'press_key', 'check', 'uncheck'
];

function addStep(prefilledSelector) {
    const step = { action: 'click', selector: prefilledSelector || '', value: '', executed: false };
    testSteps.push(step);
    renderSteps();
}

function removeStep(idx) {
    testSteps.splice(idx, 1);
    renderSteps();
}

function moveStep(idx, direction) {
    const newIdx = idx + direction;
    if (newIdx < 0 || newIdx >= testSteps.length) return;
    [testSteps[idx], testSteps[newIdx]] = [testSteps[newIdx], testSteps[idx]];
    renderSteps();
}

function renderSteps() {
    const container = document.getElementById('stepsList');
    container.innerHTML = '';

    testSteps.forEach((step, idx) => {
        const row = document.createElement('div');
        const bgClass = step.executed ? 'bg-green-900/20 border border-green-500/20' : 'bg-surface-dark';
        row.className = `flex items-start gap-1.5 p-2 ${bgClass} rounded-lg fade-in`;

        const actionOptions = ACTIONS.map(a =>
            `<option value="${a}" ${a === step.action ? 'selected' : ''}>${a}</option>`
        ).join('');

        const checkmark = step.executed
            ? '<span class="text-green-400 text-xs" title="Executed">&#10003;</span>'
            : '';

        row.innerHTML = `
            <span class="text-xs text-slate-500 pt-2 w-5 shrink-0">${idx + 1}${checkmark}</span>
            <div class="flex-1 space-y-1">
                <select class="input input-sm" onchange="testSteps[${idx}].action = this.value">${actionOptions}</select>
                <input type="text" class="input input-sm" placeholder="Selector" value="${escapeHtml(step.selector)}"
                       onchange="testSteps[${idx}].selector = this.value">
                <input type="text" class="input input-sm" placeholder="Value" value="${escapeHtml(step.value)}"
                       onchange="testSteps[${idx}].value = this.value">
            </div>
            <div class="flex flex-col gap-0.5 shrink-0">
                <button onclick="moveStep(${idx}, -1)" class="text-slate-500 hover:text-white text-xs px-1" title="Move up">&#9650;</button>
                <button onclick="removeStep(${idx})" class="text-red-400 hover:text-red-300 text-xs px-1" title="Remove">&#10005;</button>
                <button onclick="moveStep(${idx}, 1)" class="text-slate-500 hover:text-white text-xs px-1" title="Move down">&#9660;</button>
            </div>
        `;
        container.appendChild(row);
    });
}

function clearSteps() {
    testSteps = [];
    renderSteps();
    document.getElementById('resultsPanel').style.display = 'none';
}

// ---------- Run Test (New / All) ----------

async function runNewSteps() {
    const newSteps = testSteps.filter(s => !s.executed);
    if (newSteps.length === 0) {
        logConsole('info', 'No new steps to run. Use "Run All" to re-execute.');
        return;
    }
    await _executeSteps(newSteps, 'runNewBtn', true);
}

async function runAllSteps() {
    if (testSteps.length === 0) {
        logConsole('error', 'Add at least one test step');
        return;
    }
    testSteps.forEach(s => s.executed = false);
    await _executeSteps(testSteps, 'runAllBtn', false);
}

async function _executeSteps(steps, btnId, onlyNew) {
    const url = document.getElementById('targetUrl').value.trim();
    const name = document.getElementById('testName').value.trim();

    const btn = document.getElementById(btnId);
    btn.disabled = true;
    const origHtml = btn.innerHTML;
    btn.innerHTML = '<div class="spinner"></div> Running...';
    logConsole('info', `Running ${steps.length} step(s)...`);

    try {
        const payload = steps.map(s => ({ action: s.action, selector: s.selector, value: s.value }));
        const res = await fetch('/api/v1/run', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: name,
                target_url: url,
                session_id: SESSION_ID,
                steps: payload,
                stop_on_failure: false,
            }),
        });
        const data = await res.json();
        displayResults(data);

        steps.forEach(s => s.executed = true);
        renderSteps();

        logConsole('info', `Test completed: ${data.passed} passed, ${data.failed} failed (${data.duration_ms}ms)`);
    } catch (e) {
        logConsole('error', `Test failed: ${e.message}`);
    } finally {
        btn.disabled = false;
        btn.innerHTML = origHtml;
    }
}

async function runSmokeTest() {
    const url = document.getElementById('targetUrl').value.trim();
    if (!url) {
        logConsole('error', 'Enter a URL first');
        return;
    }
    logConsole('info', `Starting smoke test for ${url}...`);

    try {
        const res = await fetch('/api/v1/smoke-test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target_url: url, session_id: SESSION_ID }),
        });
        const data = await res.json();
        displayResults(data);
        logConsole('info', `Smoke test completed: ${data.passed} passed, ${data.failed} failed`);
    } catch (e) {
        logConsole('error', `Smoke test failed: ${e.message}`);
    }
}

function displayResults(data) {
    const panel = document.getElementById('resultsPanel');
    panel.style.display = 'block';

    const badge = document.getElementById('resultsBadge');
    badge.className = `badge badge-${data.status}`;
    badge.textContent = data.status.toUpperCase();

    document.getElementById('resultsSummary').textContent =
        `${data.passed || 0} passed / ${data.failed || 0} failed / ${data.duration_ms || 0}ms`;

    const list = document.getElementById('resultsList');
    list.innerHTML = '';

    const results = data.results || [];
    results.forEach((r, idx) => {
        const statusColor = r.status === 'passed' ? 'text-green-400' : 'text-red-400';
        const div = document.createElement('div');
        div.className = 'flex items-center justify-between p-2 rounded bg-surface-dark fade-in';
        div.innerHTML = `
            <div class="flex items-center gap-2">
                <span class="text-slate-500">${idx + 1}.</span>
                <span class="text-slate-300">${r.action}</span>
                <span class="text-slate-500 text-[10px] font-mono truncate max-w-[150px]">${r.selector || ''}</span>
            </div>
            <div class="flex items-center gap-2">
                <span class="text-[10px] text-slate-500">${r.duration_ms}ms</span>
                <span class="${statusColor} text-xs font-semibold">${r.status}</span>
            </div>
        `;
        if (r.error) {
            const errDiv = document.createElement('div');
            errDiv.className = 'text-[10px] text-red-300 px-6 py-1';
            errDiv.textContent = r.error;
            div.appendChild(errDiv);
        }
        list.appendChild(div);
    });

    const reportLink = document.getElementById('reportLink');
    if (data.report_id) {
        reportLink.innerHTML = `<a href="/reports/view/${data.report_id}" target="_blank" class="btn btn-secondary btn-sm w-full justify-center mt-1">View Full Report</a>`;
    }
}

// ---------- Full E2E Mode ----------

function toggleOtpFields() {
    const checked = document.getElementById('e2eOtpLogin').checked;
    document.getElementById('otpFieldsPanel').style.display = checked ? 'block' : 'none';
}

let _pendingE2EConfig = null;

async function startFullE2E() {
    const startUrl = document.getElementById('e2eStartUrl').value.trim();
    if (!startUrl) {
        logConsole('error', 'Enter a start URL for E2E testing');
        return;
    }

    const testForms = document.getElementById('e2eTestForms').checked;
    const testButtons = document.getElementById('e2eTestButtons').checked;
    const otpLogin = document.getElementById('e2eOtpLogin').checked;

    const btn = document.getElementById('startE2eBtn');
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Running...';

    if (otpLogin) {
        const email = document.getElementById('otpEmail').value.trim();
        const customer = document.getElementById('otpCustomer').value.trim();
        if (!email) {
            logConsole('error', 'Enter an email address for OTP login');
            btn.disabled = false;
            btn.innerHTML = 'Start Full E2E Test';
            return;
        }

        _pendingE2EConfig = { startUrl, testForms, testButtons };

        logConsole('info', `Signing in with OTP at ${startUrl}...`);
        document.getElementById('e2eCurrentPage').textContent = 'Signing in...';
        document.getElementById('e2eProgressPanel').style.display = 'block';
        document.getElementById('e2eResultsPanel').style.display = 'none';

        try {
            const res = await fetch('/api/v1/otp-login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    login_url: startUrl,
                    email: email,
                    customer: customer,
                    session_id: SESSION_ID,
                }),
            });
            const data = await res.json();
            const tbMsg = data.toolbar_hidden ? ', toolbar hidden' : '';
            logConsole('info', `Credentials filled (email: ${data.email_filled}, customer: ${data.customer_filled}${tbMsg}). Complete login in the browser.`);
            document.getElementById('e2eCurrentPage').textContent = 'Waiting for you to complete login...';
            document.getElementById('otpWaitPanel').style.display = 'block';
        } catch (e) {
            logConsole('error', `OTP login failed: ${e.message}`);
            btn.disabled = false;
            btn.innerHTML = 'Start Full E2E Test';
        }
    } else {
        await _runFullE2ECrawl(startUrl, testForms, testButtons, false);
    }
}

async function continueAfterLogin() {
    document.getElementById('otpWaitPanel').style.display = 'none';
    const cfg = _pendingE2EConfig;
    logConsole('info', 'Login confirmed. Fetching current browser URL...');

    try {
        const res = await fetch(`/api/v1/current-url?session_id=${SESSION_ID}`);
        const data = await res.json();
        const currentUrl = data.url;
        logConsole('info', `Browser is at: ${currentUrl}. Starting E2E crawl...`);
        await _runFullE2ECrawl(currentUrl, cfg.testForms, cfg.testButtons, true);
    } catch (e) {
        logConsole('error', `Failed to get current URL: ${e.message}`);
        const btn = document.getElementById('startE2eBtn');
        btn.disabled = false;
        btn.innerHTML = 'Start Full E2E Test';
    }
}

let _progressWs = null;

function _connectProgressWs() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${location.host}/ws/test-run/${SESSION_ID}`;
    _progressWs = new WebSocket(wsUrl);

    _progressWs.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            _handleProgressMsg(msg);
        } catch (e) {}
    };
    _progressWs.onerror = () => {};
    _progressWs.onclose = () => { _progressWs = null; };
}

function _handleProgressMsg(msg) {
    if (msg.type === 'crawl_start') {
        const total = msg.total_pages || 0;
        document.getElementById('e2eTotalPages').textContent = ` / ${total}`;
        logConsole('info', `Detected ${total} navigation pages`);
    }
    if (msg.type === 'crawl_progress') {
        const tested = msg.tested || 0;
        const total = msg.total || 1;
        const pct = Math.round((tested / total) * 100);
        document.getElementById('e2ePagesTested').textContent = tested;
        document.getElementById('e2eTotalPages').textContent = ` / ${total}`;
        document.getElementById('e2eProgressBar').style.width = `${pct}%`;
        document.getElementById('e2eCurrentPageName').textContent = msg.page_name || '';
        document.getElementById('e2eCurrentPage').textContent = msg.page || '';
        document.getElementById('e2ePassCount').textContent = `${msg.passed || 0} passed`;
        document.getElementById('e2eFailCount').textContent = `${msg.failed || 0} failed`;
        document.getElementById('e2eIssueCount').textContent = `${msg.issues || 0} issues`;
    }
    if (msg.type === 'crawl_complete') {
        document.getElementById('e2eProgressBar').style.width = '100%';
        document.getElementById('e2eCurrentPageName').textContent = 'Complete';
        document.getElementById('e2eCurrentPage').textContent = 'All pages tested';
        logConsole('info', `Crawl complete: ${msg.pages_tested} pages, ${msg.passed} passed, ${msg.failed} failed`);
    }
    if (msg.type === 'crawl_stopped') {
        document.getElementById('e2eCurrentPageName').textContent = 'Stopped by user';
        document.getElementById('e2eCurrentPage').textContent = 'Generating partial report...';
        logConsole('info', `Test stopped by user after ${msg.tested} of ${msg.total} pages`);
    }
}

async function stopFullE2E() {
    const btn = document.getElementById('stopE2eBtn');
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Stopping...';
    logConsole('info', 'Sending stop signal...');
    try {
        await fetch(`/api/v1/full-e2e/stop?session_id=${SESSION_ID}`, { method: 'POST' });
        document.getElementById('e2eCurrentPageName').textContent = 'Stopping...';
        document.getElementById('e2eCurrentPage').textContent = 'Finishing current page and generating partial report...';
    } catch (e) {
        logConsole('error', `Stop failed: ${e.message}`);
    }
}

async function _runFullE2ECrawl(startUrl, testForms, testButtons, skipFirstNav = false) {
    const progressPanel = document.getElementById('e2eProgressPanel');
    progressPanel.style.display = 'block';
    document.getElementById('e2eResultsPanel').style.display = 'none';
    document.getElementById('e2ePagesTested').textContent = '0';
    document.getElementById('e2eTotalPages').textContent = '';
    document.getElementById('e2eProgressBar').style.width = '0%';
    document.getElementById('e2eCurrentPageName').textContent = '';
    document.getElementById('e2eCurrentPage').textContent = `Starting E2E on ${startUrl}...`;
    document.getElementById('e2ePassCount').textContent = '0 passed';
    document.getElementById('e2eFailCount').textContent = '0 failed';
    document.getElementById('e2eIssueCount').textContent = '0 issues';

    const stopBtn = document.getElementById('stopE2eBtn');
    stopBtn.style.display = 'inline-flex';
    stopBtn.disabled = false;
    stopBtn.innerHTML = '<svg class="w-3.5 h-3.5 mr-1 inline" fill="none" stroke="currentColor" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="1" stroke-width="2"/></svg> Stop Tests';

    _connectProgressWs();
    logConsole('info', `Starting Full E2E from ${startUrl}...`);

    try {
        const res = await fetch('/api/v1/full-e2e', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                start_url: startUrl,
                max_pages: 200,
                test_forms: testForms,
                test_buttons: testButtons,
                skip_first_navigate: skipFirstNav,
                session_id: SESSION_ID,
            }),
        });
        const data = await res.json();

        const isStopped = data.status === 'stopped';
        document.getElementById('e2ePagesTested').textContent = data.pages_tested;
        document.getElementById('e2eProgressBar').style.width = '100%';
        document.getElementById('e2eCurrentPageName').textContent = isStopped ? 'Stopped by user' : 'Complete';
        document.getElementById('e2eCurrentPage').textContent = isStopped
            ? `Partial report generated (${data.pages_tested} pages tested)`
            : 'All pages tested';
        document.getElementById('e2ePassCount').textContent = `${data.pages_passed} passed`;
        document.getElementById('e2eFailCount').textContent = `${data.pages_failed} failed`;
        document.getElementById('e2eIssueCount').textContent = `${data.total_issues} issues`;

        const resultsPanel = document.getElementById('e2eResultsPanel');
        resultsPanel.style.display = 'block';

        const badge = document.getElementById('e2eResultBadge');
        badge.className = `badge badge-${data.status}`;
        badge.textContent = data.status.toUpperCase();

        const stoppedNote = isStopped ? ' (stopped early)' : '';
        document.getElementById('e2eResultSummary').textContent =
            `${data.pages_tested} pages tested / ${data.pages_passed} passed / ${data.pages_failed} failed / ${data.total_issues} issues / ${data.duration_ms}ms${stoppedNote}`;

        let reportHtml = '';
        if (data.report_id) {
            reportHtml += `<a href="/reports/view/${data.report_id}" target="_blank" class="btn btn-primary w-full justify-center mb-1">View Full E2E Report</a>`;
            reportHtml += `<a href="/reports/download/${data.report_id}" class="btn btn-secondary w-full justify-center mb-1">Download Report (HTML)</a>`;
        }
        if (data.video_path) {
            reportHtml += `<a href="/static/../${data.video_path}" target="_blank" class="btn btn-secondary w-full justify-center">Download Video Recording</a>`;
        }
        document.getElementById('e2eReportLink').innerHTML = reportHtml;

        const statusLabel = isStopped ? 'stopped' : 'complete';
        logConsole('info', `Full E2E ${statusLabel}: ${data.pages_tested} pages, ${data.pages_passed} passed, ${data.pages_failed} failed, ${data.total_issues} issues (${data.duration_ms}ms)`);

    } catch (e) {
        logConsole('error', `Full E2E failed: ${e.message}`);
    } finally {
        const btn = document.getElementById('startE2eBtn');
        btn.disabled = false;
        btn.innerHTML = 'Start Full E2E Test';
        stopBtn.style.display = 'none';
        if (_progressWs && _progressWs.readyState === WebSocket.OPEN) {
            _progressWs.close();
        }
    }
}

// ---------- Helpers ----------

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str || '';
    return div.innerHTML;
}

function escapeAttr(str) {
    return (str || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;').replace(/</g, '&lt;');
}

// ---------- PR Analyser Integration ----------

let _prData = null;

function checkPRSteps() {
    const params = new URLSearchParams(window.location.search);
    const prStepsParam = params.get('pr_steps');
    if (!prStepsParam) return;

    try {
        _prData = JSON.parse(decodeURIComponent(prStepsParam));
        const steps = _prData.steps || [];
        const targetUrl = _prData.target_url || '';
        const prInfo = _prData.pr_info || {};
        const otp = _prData.otp || null;

        if (targetUrl) {
            document.getElementById('targetUrl').value = targetUrl;
        }

        if (prInfo.pr_title) {
            document.getElementById('testName').value =
                `PR #${prInfo.pr_number} - ${prInfo.pr_title}`;
        }

        steps.forEach(s => {
            testSteps.push({
                action: s.action || 'click',
                selector: s.selector || '',
                value: s.value || '',
                executed: false,
            });
        });
        renderSteps();
        switchMode('manual');

        // Show PR login panel
        const loginPanel = document.getElementById('prLoginPanel');
        loginPanel.style.display = 'block';
        document.getElementById('prLoginBadge').textContent = `PR #${prInfo.pr_number || '?'}`;
        document.getElementById('prLoginTitle').textContent = prInfo.pr_title || 'PR Analysis Test';

        if (otp) {
            // OTP login required — show login flow
            document.getElementById('prOtpSection').style.display = 'block';
            document.getElementById('prDirectRunSection').style.display = 'none';
            if (otp.email) document.getElementById('prLoginEmail').value = otp.email;
            if (otp.customer) document.getElementById('prLoginCustomer').value = otp.customer;
            logConsole('info', `Loaded ${steps.length} test steps from PR analysis (PR #${prInfo.pr_number || '?'}). OTP login required — sign in first.`);
        } else {
            // No OTP — show direct run button
            document.getElementById('prOtpSection').style.display = 'none';
            document.getElementById('prDirectRunSection').style.display = 'block';
            logConsole('info', `Loaded ${steps.length} test steps from PR analysis (PR #${prInfo.pr_number || '?'}). Click "Run All Test Steps" to start.`);
        }

        // Clean the URL so a refresh doesn't re-import
        window.history.replaceState({}, '', window.location.pathname);
    } catch (e) {
        console.error('Failed to parse PR steps:', e);
    }
}

async function prStartLogin() {
    if (!_prData) return;
    const email = document.getElementById('prLoginEmail').value.trim();
    const customer = document.getElementById('prLoginCustomer').value.trim();
    const loginUrl = _prData.otp?.login_url || _prData.target_url || '';

    if (!email) {
        logConsole('error', 'Enter an email address for OTP login');
        return;
    }

    const btn = document.getElementById('prLoginBtn');
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Signing in...';
    logConsole('info', `Signing in with OTP at ${loginUrl}...`);

    try {
        const res = await fetch('/api/v1/otp-login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                login_url: loginUrl,
                email: email,
                customer: customer,
                session_id: SESSION_ID,
            }),
        });
        const data = await res.json();

        const tbMsg = data.toolbar_hidden ? ', toolbar hidden' : '';
        logConsole('info', `Credentials filled (email: ${data.email_filled}, customer: ${data.customer_filled}${tbMsg}). Complete OTP in the live browser.`);

        // Show step 2: wait for user to complete OTP
        document.getElementById('prOtpSection').style.display = 'none';
        document.getElementById('prOtpWaitSection').style.display = 'block';
    } catch (e) {
        logConsole('error', `OTP login failed: ${e.message}`);
        btn.disabled = false;
        btn.innerHTML = 'Fill Credentials & Send OTP';
    }
}

async function prConfirmLogin() {
    const btn = document.getElementById('prConfirmLoginBtn');
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Starting tests...';

    logConsole('info', 'Login confirmed. Fetching current browser URL...');

    try {
        const res = await fetch(`/api/v1/current-url?session_id=${SESSION_ID}`);
        const data = await res.json();
        const currentUrl = data.url;
        logConsole('info', `Browser is at: ${currentUrl}`);

        document.getElementById('prOtpWaitSection').style.display = 'none';
        document.getElementById('prRunningSection').style.display = 'block';

        // Skip leading navigate steps — we're already logged in and on the app.
        // A navigate would reload the page and lose the authenticated session.
        const stepsToRun = _skipLeadingNavigateSteps(testSteps, currentUrl);
        await _executePRSteps(stepsToRun);
    } catch (e) {
        logConsole('error', `Failed: ${e.message}`);
    }
}

function _skipLeadingNavigateSteps(steps, currentUrl) {
    // Only skip the FIRST navigate if it goes to a URL we're already at
    // (the login/root URL). Keep navigates to specific app pages — those are
    // needed to reach the page under test.
    if (!steps.length || steps[0].action !== 'navigate') {
        return steps;
    }

    const firstNav = steps[0];
    const navUrl = firstNav.value || '';

    // Normalize URLs for comparison (strip trailing slashes)
    const normalise = u => {
        try { return new URL(u).href.replace(/\/+$/, ''); } catch { return u.replace(/\/+$/, ''); }
    };
    const currentNorm = normalise(currentUrl);
    const navNorm = normalise(navUrl);

    // Only skip if: navigating to the exact URL we're on, OR to the root/login page
    const currentOrigin = (() => { try { return new URL(currentUrl).origin; } catch { return ''; } })();
    const navIsCurrentPage = navNorm === currentNorm;
    const navIsRootOnly = navNorm === currentOrigin;
    const navIsLoginUrl = navUrl.includes('/login') || navUrl.includes('/completelogin') || navUrl.includes('/signin');

    if (navIsCurrentPage || navIsRootOnly || navIsLoginUrl) {
        firstNav.executed = true;
        logConsole('info', `Skipping navigate to ${navUrl} (already logged in at ${currentUrl})`);

        // Also skip a "wait" immediately after the skipped navigate
        if (steps.length > 1 && steps[1].action === 'wait') {
            steps[1].executed = true;
            logConsole('info', 'Skipping post-navigate wait (already on page)');
        }
    }

    renderSteps();
    return steps.filter(s => !s.executed);
}

async function _executePRSteps(steps) {
    if (steps.length === 0) {
        logConsole('info', 'No steps to run after skipping navigates.');
        return;
    }

    const url = document.getElementById('targetUrl').value.trim();
    const name = document.getElementById('testName').value.trim();

    logConsole('info', `Running ${steps.length} step(s) on authenticated session...`);

    try {
        const payload = steps.map(s => ({ action: s.action, selector: s.selector, value: s.value }));
        const res = await fetch('/api/v1/run', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: name,
                target_url: url,
                session_id: SESSION_ID,
                steps: payload,
                stop_on_failure: false,
            }),
        });
        const data = await res.json();
        displayResults(data);

        steps.forEach(s => s.executed = true);
        renderSteps();

        logConsole('info', `Test completed: ${data.passed} passed, ${data.failed} failed (${data.duration_ms}ms)`);
        document.getElementById('prRunningSection').querySelector('.text-white').textContent = 'Tests complete!';
    } catch (e) {
        logConsole('error', `Test failed: ${e.message}`);
    }
}

async function prRunDirectly() {
    const targetUrl = document.getElementById('targetUrl').value.trim();

    document.getElementById('prDirectRunSection').style.display = 'none';
    document.getElementById('prRunningSection').style.display = 'block';

    // For non-OTP flow, keep the navigate step (it's needed to go to the page)
    if (testSteps.length === 0) {
        logConsole('error', 'No test steps to run');
        return;
    }

    testSteps.forEach(s => s.executed = false);
    const url = document.getElementById('targetUrl').value.trim();
    const name = document.getElementById('testName').value.trim();

    logConsole('info', `Running ${testSteps.length} step(s)...`);

    try {
        const payload = testSteps.map(s => ({ action: s.action, selector: s.selector, value: s.value }));
        const res = await fetch('/api/v1/run', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: name,
                target_url: url,
                session_id: SESSION_ID,
                steps: payload,
                stop_on_failure: false,
            }),
        });
        const data = await res.json();
        displayResults(data);

        testSteps.forEach(s => s.executed = true);
        renderSteps();

        logConsole('info', `Test completed: ${data.passed} passed, ${data.failed} failed (${data.duration_ms}ms)`);
        document.getElementById('prRunningSection').querySelector('.text-white').textContent = 'Tests complete!';
    } catch (e) {
        logConsole('error', `Test failed: ${e.message}`);
    }
}

// ---------- PR Analyser: run from analysis (redirect from /pr) ----------

function syncUiPrTargetToMainUrl() {
    const v = document.getElementById('uiPrTargetAppUrl').value.trim();
    if (v) {
        document.getElementById('targetUrl').value = v;
        persistUiLastTargetUrl(v);
    }
}

function toggleUiPrOtpFields() {
    const on = document.getElementById('uiPrOtpBeforeRun').checked;
    document.getElementById('uiPrOtpFields').style.display = on ? 'block' : 'none';
}

function resetUiPrOtpRunUi() {
    _uiPrOtpCredentialsSent = false;
    const step1 = document.getElementById('uiPrModalStep1');
    const waitEl = document.getElementById('uiPrOtpWaitPanel');
    const btn = document.getElementById('uiPrConfirmRunBtn');
    if (step1) step1.style.display = 'block';
    if (waitEl) waitEl.style.display = 'none';
    if (btn) {
        btn.textContent = 'Scan & Load Steps';
        btn.disabled = false;
    }
}

function dismissPrAnalyserRunPanel() {
    document.getElementById('prAnalyserRunPanel').style.display = 'none';
    uiPrRunAnalysisId = null;
    resetUiPrOtpRunUi();
    document.getElementById('uiPrOtpBeforeRun').checked = false;
    document.getElementById('uiPrOtpFields').style.display = 'none';
    document.getElementById('uiPrRunProgress').style.display = 'none';
}

function checkPrAnalyserRunParams() {
    const params = new URLSearchParams(window.location.search);
    if (params.get('pr_run') !== '1') return;
    const aid = params.get('analysis_id');
    if (!aid) return;

    if (params.get('session') !== PR_ANALYSER_SESSION_ID) {
        const next = new URLSearchParams(window.location.search);
        next.set('session', PR_ANALYSER_SESSION_ID);
        window.location.replace(window.location.pathname + '?' + next.toString());
        return;
    }

    uiPrRunAnalysisId = aid;
    switchMode('manual');
    document.getElementById('prAnalyserRunPanel').style.display = 'block';
    document.getElementById('uiPrAnalysisIdDisplay').textContent = aid;

    // Resolve target URL: prefer query param, fall back to localStorage, then the main URL field.
    let resolvedUrl = '';
    const fromQuery = params.get('target_url');
    if (fromQuery) {
        try { resolvedUrl = decodeURIComponent(fromQuery.trim()); } catch (_) { resolvedUrl = fromQuery.trim(); }
    }
    if (!resolvedUrl) {
        try { resolvedUrl = localStorage.getItem(UI_LAST_TARGET_URL_KEY) || ''; } catch (_) {}
    }
    if (!resolvedUrl) {
        resolvedUrl = document.getElementById('targetUrl').value.trim();
    }
    if (resolvedUrl) {
        document.getElementById('targetUrl').value = resolvedUrl;
        document.getElementById('uiPrTargetAppUrl').value = resolvedUrl;
    }

    resetUiPrOtpRunUi();
    document.getElementById('uiPrOtpBeforeRun').checked = false;
    document.getElementById('uiPrOtpFields').style.display = 'none';
    document.getElementById('uiPrTestResultsCard').style.display = 'none';

    const clean = new URLSearchParams();
    clean.set('session', PR_ANALYSER_SESSION_ID);
    window.history.replaceState({}, '', window.location.pathname + '?' + clean.toString());

    if (resolvedUrl) {
        logConsole('info', `PR Analysis ${aid} — auto-scanning and loading test steps for ${resolvedUrl} …`);
        setTimeout(() => executeUiPrAnalyserRunTests(resolvedUrl), 400);
    } else {
        // No URL yet — try fetching it from the server (stored when analysis was run).
        logConsole('info', `PR Analysis ${aid} — fetching stored target URL from server…`);
        fetch(`/api/v1/pr/analysis/${aid}`)
            .then(r => r.json())
            .then(d => {
                const stored = (d && d.target_url) ? d.target_url.trim() : '';
                if (stored) {
                    document.getElementById('targetUrl').value = stored;
                    document.getElementById('uiPrTargetAppUrl').value = stored;
                    persistUiLastTargetUrl(stored);
                    logConsole('info', `Target URL restored from analysis: ${stored}`);
                    setTimeout(() => executeUiPrAnalyserRunTests(stored), 200);
                } else {
                    logConsole('warn', 'No target URL found. Enter the app URL in the field above and click Scan & Load Steps.');
                }
            })
            .catch(() => {
                logConsole('warn', 'Could not retrieve target URL from server. Enter it manually and click Scan & Load Steps.');
            });
    }
}

async function confirmUiPrAnalyserRunTests() {
    const targetUrl = document.getElementById('uiPrTargetAppUrl').value.trim();
    if (!targetUrl) {
        alert('Please enter the target application URL.');
        return;
    }
    syncUiPrTargetToMainUrl();

    const otpLogin = document.getElementById('uiPrOtpBeforeRun').checked;
    const email = document.getElementById('uiPrOtpEmail').value.trim();
    const customer = document.getElementById('uiPrOtpCustomer').value.trim();
    const btn = document.getElementById('uiPrConfirmRunBtn');

    if (otpLogin && !_uiPrOtpCredentialsSent) {
        if (!email) {
            alert('Enter an email address for OTP login, or turn off Sign in with OTP.');
            return;
        }
        btn.disabled = true;
        btn.textContent = 'Sending credentials...';
        try {
            const res = await fetch('/api/v1/otp-login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    login_url: targetUrl,
                    email,
                    customer,
                    session_id: PR_ANALYSER_SESSION_ID,
                }),
            });
            const d = await res.json();
            if (!d.submitted) {
                alert(d.message || 'Could not submit login form. Check the URL.');
                btn.disabled = false;
                btn.textContent = 'Scan & Load Steps';
                return;
            }
            _uiPrOtpCredentialsSent = true;
            document.getElementById('uiPrModalStep1').style.display = 'none';
            document.getElementById('uiPrOtpWaitPanel').style.display = 'block';
            btn.textContent = "I'm Logged In — Load Steps";
            btn.disabled = false;
        } catch (e) {
            alert('OTP login failed: ' + e.message);
            btn.disabled = false;
            btn.textContent = 'Scan & Load Steps';
        }
        return;
    }

    if (otpLogin && _uiPrOtpCredentialsSent) {
        btn.disabled = true;
        btn.textContent = 'Checking session...';
        try {
            const res = await fetch(`/api/v1/current-url?session_id=${PR_ANALYSER_SESSION_ID}`);
            const data = await res.json();
            const currentUrl = data.url || targetUrl;
            await executeUiPrAnalyserRunTests(currentUrl);
        } catch (e) {
            alert('Could not read browser URL: ' + e.message);
            btn.disabled = false;
            btn.textContent = "I'm Logged In — Load Steps";
        }
        return;
    }

    await executeUiPrAnalyserRunTests(targetUrl);
}

async function executeUiPrAnalyserRunTests(targetUrl) {
    const btn = document.getElementById('uiPrConfirmRunBtn');
    if (!uiPrRunAnalysisId) {
        logConsole('error', 'Missing analysis id for PR run.');
        return;
    }
    document.getElementById('uiPrModalStep1').style.display = 'none';
    document.getElementById('uiPrOtpWaitPanel').style.display = 'none';
    btn.disabled = true;
    btn.textContent = 'Scanning & Loading...';

    const progress = document.getElementById('uiPrRunProgress');
    const progressText = document.getElementById('uiPrRunProgressText');
    progress.style.display = 'block';
    progressText.textContent = 'Scanning live pages for selectors and generating test steps for manual verification...';
    progress.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

    let preparedOk = false;
    try {
        const resp = await fetch('/api/v1/pr/run-tests', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                analysis_id: uiPrRunAnalysisId,
                target_url: targetUrl,
                prepare_only: true,
            }),
        });
        const rawText = await resp.text();
        let data = {};
        try {
            data = rawText ? JSON.parse(rawText) : {};
        } catch (_) {
            progress.style.display = 'none';
            const hint = rawText ? rawText.slice(0, 240) : resp.statusText;
            logConsole('error', `PR prepare: bad response (${resp.status})`);
            alert(`Step preparation failed (${resp.status}): ${hint}`);
            return;
        }
        progress.style.display = 'none';

        if (!resp.ok) {
            const msg = data.error || `HTTP ${resp.status}`;
            logConsole('error', msg);
            alert(msg);
            return;
        }

        if (data.error) {
            logConsole('error', data.error);
            alert(data.error);
            return;
        }

        loadPreparedPrStepsIntoManual(data, targetUrl);
        preparedOk = true;
    } catch (e) {
        progress.style.display = 'none';
        logConsole('error', 'PR prepare failed: ' + e.message);
        alert('Step preparation failed: ' + e.message);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Scan & Load Steps';
        _uiPrOtpCredentialsSent = false;
        document.getElementById('uiPrOtpWaitPanel').style.display = 'none';
        if (preparedOk) {
            // Collapse the PR panel so user immediately sees the Test Steps list.
            document.getElementById('prAnalyserRunPanel').style.display = 'none';
        } else {
            document.getElementById('uiPrModalStep1').style.display = 'block';
        }
    }
}

function loadPreparedPrStepsIntoManual(data, targetUrl) {
    const rawSteps = Array.isArray(data.steps) ? data.steps : [];
    if (!rawSteps.length) {
        logConsole('error', 'No steps were prepared from PR analysis.');
        alert('No test steps were prepared. Check warnings and target URL.');
        return;
    }

    testSteps = rawSteps.map(s => ({
        action: s.action || 'click',
        selector: s.selector || '',
        value: s.value || '',
        executed: false,
    }));
    renderSteps();

    if (targetUrl) {
        document.getElementById('targetUrl').value = targetUrl;
        persistUiLastTargetUrl(targetUrl);
    }
    const tn = document.getElementById('testName');
    if (tn && !tn.value.trim()) {
        tn.value = `PR Analysis ${uiPrRunAnalysisId} - Manual Verification`;
    }

    document.getElementById('resultsPanel').style.display = 'none';
    document.getElementById('uiPrTestResultsCard').style.display = 'none';

    const warns = data.warnings || [];
    const hardFails = data.hard_fail_reasons || [];
    if (hardFails.length) {
        logConsole('warn', `PR hard gates found during prepare: ${hardFails.length}. Review warnings before run.`);
    }
    if (warns.length) {
        logConsole('warn', `PR prepare warnings: ${warns.slice(0, 3).join(' | ')}`);
    }
    logConsole('info', `Loaded ${testSteps.length} PR step(s) into Manual Testing. Review/edit, then click Run New or Run All.`);
    document.getElementById('stepsList').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function displayUiPrRunResults(data) {
    const card = document.getElementById('uiPrTestResultsCard');
    card.style.display = 'block';

    document.getElementById('uiPrTsTotal').textContent = data.total_steps;
    document.getElementById('uiPrTsPassed').textContent = data.passed;
    document.getElementById('uiPrTsFailed').textContent = data.failed;
    document.getElementById('uiPrTsDuration').textContent = (data.duration_ms / 1000).toFixed(1) + 's';

    document.getElementById('uiPrDownloadReportBtn').href = `/reports/download/${data.report_id}`;

    const hardFailEl = document.getElementById('uiPrHardFailBanner');
    const hardFails = data.hard_fail_reasons || [];
    if (hardFails.length) {
        hardFailEl.style.display = 'block';
        hardFailEl.innerHTML = '<strong class="text-red-100">Hard Fail Reasons</strong><ul class="list-disc ml-4 mt-1 space-y-0.5 text-red-200/90">' +
            hardFails.map(w => `<li>${String(w).replace(/</g, '&lt;')}</li>`).join('') + '</ul>';
    } else {
        hardFailEl.style.display = 'none';
        hardFailEl.innerHTML = '';
    }

    const warnEl = document.getElementById('uiPrTestWarningsBanner');
    const warns = data.warnings || [];
    if (warns.length) {
        warnEl.style.display = 'block';
        warnEl.innerHTML = '<strong class="text-amber-100">Warnings</strong><ul class="list-disc ml-4 mt-1 space-y-0.5 text-amber-200/90">' +
            warns.map(w => `<li>${String(w).replace(/</g, '&lt;')}</li>`).join('') + '</ul>';
    } else {
        warnEl.style.display = 'none';
        warnEl.innerHTML = '';
    }

    const reqEl = document.getElementById('uiPrRequiredInputsBanner');
    const req = data.required_inputs || {};
    const missing = req.missing || [];
    const provided = req.provided || [];
    if (missing.length || provided.length) {
        reqEl.style.display = 'block';
        reqEl.innerHTML = '<strong class="text-blue-100">Autonomous Readiness Inputs</strong>' +
            `<div class="mt-1">Provided: ${provided.length ? provided.map(v => String(v).replace(/</g, '&lt;')).join(', ') : '(none)'}</div>` +
            `<div class="mt-0.5">Missing: ${missing.length ? missing.map(v => String(v).replace(/</g, '&lt;')).join(', ') : '(none)'}</div>`;
    } else {
        reqEl.style.display = 'none';
        reqEl.innerHTML = '';
    }

    const container = document.getElementById('uiPrTestStepResults');
    container.innerHTML = '';

    (data.results || []).forEach((r, idx) => {
        const isPassed = r.status === 'passed';
        const borderColor = isPassed ? 'border-green-500/50' : 'border-red-500/50';
        const badgeCls = isPassed ? 'bg-green-900/50 text-green-400' : 'bg-red-900/50 text-red-400';
        const badgeText = r.status.toUpperCase();

        let errorHtml = '';
        if (r.error) {
            const safeErr = r.error.replace(/</g, '&lt;').replace(/>/g, '&gt;');
            errorHtml = `<div class="mt-1.5 p-2 rounded bg-red-950/50 text-xs text-red-300 font-mono break-all">${safeErr}</div>`;
        }

        container.innerHTML += `
            <div class="p-2.5 rounded-lg bg-surface border-l-2 ${borderColor}">
                <div class="flex items-center justify-between">
                    <span class="text-xs text-white font-medium">Step ${idx + 1}: ${r.action}</span>
                    <span class="text-[10px] px-2 py-0.5 rounded-full font-semibold ${badgeCls}">${badgeText}</span>
                </div>
                <div class="text-[10px] text-slate-500 mt-0.5">
                    ${r.selector ? 'Selector: <code class="text-slate-400">' + r.selector.replace(/</g, '&lt;') + '</code>' : ''}
                    ${r.value ? ' | Value: <code class="text-slate-400">' + r.value.replace(/</g, '&lt;') + '</code>' : ''}
                    | ${r.duration_ms}ms
                </div>
                ${errorHtml}
            </div>`;
    });

    const overall = (data.status || '').toUpperCase() || (data.failed > 0 ? 'FAILED' : 'PASSED');
    logConsole('info', `PR run complete: ${overall} | ${data.passed} passed, ${data.failed} failed (${(data.duration_ms / 1000).toFixed(1)}s)`);
    card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

document.addEventListener('DOMContentLoaded', () => {
    checkPRSteps();
    checkPrAnalyserRunParams();
    const tu = document.getElementById('targetUrl');
    if (tu) {
        tu.addEventListener('blur', () => persistUiLastTargetUrl(tu.value));
    }
});
