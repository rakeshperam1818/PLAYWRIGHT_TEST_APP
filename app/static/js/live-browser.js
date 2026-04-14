/**
 * Live browser streaming via WebSocket + CDP screencast.
 * Renders frames on a <canvas> element.
 */

const _params = new URLSearchParams(typeof window !== 'undefined' ? window.location.search : '');
/* var so UI Testing (next script) shares the same session id; ?session=pr-test matches PR Analyser OTP */
var SESSION_ID = _params.get('session') || _params.get('session_id') || 'default';
let ws = null;
let canvas, ctx;
let connected = false;

function initBrowserStream() {
    canvas = document.getElementById('browserCanvas');
    if (!canvas) return;
    ctx = canvas.getContext('2d');

    connectWebSocket();
}

function connectWebSocket() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${location.host}/ws/browser/${SESSION_ID}`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        connected = true;
        updateConnectionStatus(true);
        logConsole('info', 'Browser stream connected');
    };

    ws.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            handleMessage(msg);
        } catch (e) {
            // ignore parse errors
        }
    };

    ws.onclose = () => {
        connected = false;
        updateConnectionStatus(false);
        logConsole('warn', 'Browser stream disconnected');
        setTimeout(connectWebSocket, 3000);
    };

    ws.onerror = () => {
        connected = false;
        updateConnectionStatus(false);
    };
}

function handleMessage(msg) {
    switch (msg.type) {
        case 'frame':
            renderFrame(msg.data);
            break;
        case 'navigated':
            document.getElementById('browserUrl').textContent = msg.url;
            logConsole('info', `Navigated to ${msg.url}`);
            break;
        case 'screenshot':
            logConsole('info', 'Screenshot captured');
            break;
        case 'error':
            logConsole('error', msg.message);
            break;
        case 'step_complete':
            logConsole(
                msg.status === 'passed' ? 'info' : 'error',
                `Step ${msg.step_index + 1}: ${msg.action} - ${msg.status}`
            );
            break;
    }
}

function renderFrame(base64Data) {
    const img = new Image();
    img.onload = () => {
        canvas.width = img.width;
        canvas.height = img.height;
        ctx.drawImage(img, 0, 0);
        const placeholder = document.getElementById('browserPlaceholder');
        if (placeholder) placeholder.style.display = 'none';
    };
    img.src = 'data:image/jpeg;base64,' + base64Data;
}

function sendWsMessage(data) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(data));
    }
}

function wsSendNavigate(url) {
    sendWsMessage({ action: 'navigate', url: url });
}

function updateConnectionStatus(isConnected) {
    const dot = document.getElementById('statusDot');
    const text = document.getElementById('statusText');
    if (dot && text) {
        dot.className = `w-2 h-2 rounded-full ${isConnected ? 'bg-green-400' : 'bg-slate-500'}`;
        text.textContent = isConnected ? 'Connected' : 'Disconnected';
    }
}

function logConsole(level, message) {
    const output = document.getElementById('consoleOutput');
    if (!output) return;
    const colors = { info: 'text-slate-300', warn: 'text-yellow-400', error: 'text-red-400' };
    const time = new Date().toLocaleTimeString();
    const line = document.createElement('div');
    line.className = colors[level] || 'text-slate-300';
    line.textContent = `[${time}] ${message}`;
    output.appendChild(line);
    output.scrollTop = output.scrollHeight;
}

function clearConsole() {
    const output = document.getElementById('consoleOutput');
    if (output) output.innerHTML = '';
}

document.addEventListener('DOMContentLoaded', initBrowserStream);
