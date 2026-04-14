/**
 * Release Notes Tracker — Dashboard integration.
 * Fetches release-note data from Excel (local/SharePoint) via the backend API
 * and renders interactive project cards + item tables.
 */

(function () {
  "use strict";

  let _projects = [];
  let _activeProjectIndex = null;
  let _activeItems = [];

  document.addEventListener("DOMContentLoaded", () => {
    initReleaseNotes();
    handleReturnFromAnalyser();
  });

  async function initReleaseNotes() {
    try {
      const res = await fetch("/api/v1/release-notes/summary");
      const data = await res.json();

      if (!data.configured) {
        document.getElementById("releaseNotesUnconfigured").style.display = "";
        return;
      }

      _projects = data.projects || [];
      document.getElementById("releaseNotesSection").style.display = "";
      document.getElementById("rnMonthLabel").textContent = data.month || "Current Month";
      renderProjectCards();
    } catch (err) {
      console.error("Failed to load release notes:", err);
      document.getElementById("releaseNotesUnconfigured").style.display = "";
    }
  }

  // ── Return from PR Analyser auto-mark flow ────────────────────────

  function handleReturnFromAnalyser() {
    const params = new URLSearchParams(window.location.search);
    const action = params.get("rn_action");
    if (action === "mark_tested") {
      const projIdx = parseInt(params.get("rn_project"));
      const row = parseInt(params.get("rn_row"));
      const analysisId = params.get("analysis_id") || "";
      const duration = params.get("duration") || "";

      window.history.replaceState({}, "", window.location.pathname);

      if (!isNaN(projIdx) && !isNaN(row)) {
        const comment = analysisId
          ? `Tested via PR Analyser | Analysis: ${analysisId} | Duration: ${duration}s`
          : `Tested manually on ${new Date().toISOString().slice(0, 16).replace("T", " ")}`;
        doMarkComplete(projIdx, row, comment);
      }
    }
  }

  async function doMarkComplete(projIdx, row, comment) {
    try {
      const res = await fetch(`/api/v1/release-notes/${projIdx}/items/${row}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comment }),
      });
      const data = await res.json();
      if (data.error) {
        showToast(`Error: ${data.error}`, "error");
      } else {
        showToast("Marked as Tested. Excel updated.", "success");
        await refreshSummary();
        if (_activeProjectIndex !== null) await expandProject(_activeProjectIndex);
      }
    } catch (err) {
      showToast("Failed to update status.", "error");
    }
  }

  // ── Project Cards ──────────────────────────────────────────────────

  function renderProjectCards() {
    const container = document.getElementById("rnProjectCards");
    container.innerHTML = "";

    _projects.forEach((proj, idx) => {
      const pct = proj.total > 0 ? Math.round((proj.completed / proj.total) * 100) : 0;
      const colors = idx % 2 === 0
        ? { ring: "border-indigo-500", bg: "bg-indigo-500", text: "text-indigo-400", dim: "bg-indigo-500/20" }
        : { ring: "border-purple-500", bg: "bg-purple-500", text: "text-purple-400", dim: "bg-purple-500/20" };

      const card = document.createElement("div");
      card.className = "card hover:border-slate-500 transition cursor-pointer";
      card.onclick = () => expandProject(idx);
      card.innerHTML = `
        <div class="flex items-center justify-between mb-3">
          <h4 class="text-sm font-semibold text-white truncate">${esc(proj.project_name)}</h4>
          ${proj.error ? '<span class="badge badge-error">Error</span>' : ""}
        </div>
        <div class="flex items-center gap-4">
          <div class="relative flex items-center justify-center shrink-0">
            <div class="w-16 h-16 rounded-full border-4 ${colors.ring} ${colors.dim} flex items-center justify-center"
                 title="Click to view items">
              <span class="text-2xl font-bold ${colors.text}">${proj.total}</span>
            </div>
          </div>
          <div class="flex-1 min-w-0">
            <div class="text-xs text-slate-400 mb-1">Items to Test</div>
            <div class="w-full bg-surface-dark rounded-full h-2 mb-1">
              <div class="${colors.bg} h-2 rounded-full transition-all duration-500" style="width:${pct}%"></div>
            </div>
            <div class="text-xs text-slate-400">
              <span class="text-green-400 font-medium">${proj.completed}</span> of ${proj.total} completed
            </div>
          </div>
        </div>`;
      container.appendChild(card);
    });
  }

  // ── Expand / Collapse Items ────────────────────────────────────────

  async function expandProject(idx) {
    const panel = document.getElementById("rnItemsPanel");
    const loadEl = document.getElementById("rnItemsLoading");
    const tableEl = document.getElementById("rnItemsTable");

    _activeProjectIndex = idx;
    const proj = _projects[idx];

    document.getElementById("rnItemsTitle").textContent = `${proj.project_name} — Items`;

    panel.style.display = "";
    loadEl.style.display = "";
    tableEl.style.display = "none";
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });

    try {
      const res = await fetch(`/api/v1/release-notes/${idx}/items`);
      const data = await res.json();
      _activeItems = data.items || [];
      renderItems(data);
    } catch (err) {
      console.error("Failed to load items:", err);
      document.getElementById("rnItemsBody").innerHTML =
        '<tr><td colspan="5" class="text-center py-4 text-red-400">Failed to load items</td></tr>';
    } finally {
      loadEl.style.display = "none";
      tableEl.style.display = "";
    }
  }

  function renderItems(data) {
    const tbody = document.getElementById("rnItemsBody");
    tbody.innerHTML = "";

    if (!_activeItems.length) {
      tbody.innerHTML =
        '<tr><td colspan="5" class="text-center py-6 text-slate-400 text-sm">No items found for this month.</td></tr>';
      return;
    }

    _activeItems.forEach((item) => {
      const isDone = item.is_done;
      const tr = document.createElement("tr");
      tr.id = `rn-row-${item.row}`;
      tr.className = "border-b border-surface-light/50 hover:bg-surface-dark/50 transition";

      const statusIcon = isDone
        ? '<svg class="w-5 h-5 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>'
        : '<div class="w-5 h-5 rounded-full border-2 border-slate-600"></div>';

      const statusBadgeClass = isDone ? "badge-passed" : "badge-pending";
      const statusLabel = esc(item.status);

      // PR column — clickable link
      let prCell = '<span class="text-slate-600 text-xs">—</span>';
      if (item.pr_number) {
        const prUrl = item.pr_url || "#";
        prCell = `<a href="${esc(prUrl)}" target="_blank" rel="noopener"
                     class="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-accent/10 text-accent hover:bg-accent/20 hover:text-accent-hover font-semibold text-xs transition"
                     title="Open PR #${item.pr_number} on GitHub">
                    <svg class="w-3.5 h-3.5" fill="currentColor" viewBox="0 0 16 16"><path d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z"/></svg>
                    #${item.pr_number}
                  </a>`;
      }

      tr.innerHTML = `
        <td class="py-2.5 px-3">${statusIcon}</td>
        <td class="py-2.5 px-3">
          <div class="text-sm text-white font-medium">${esc(item.title)}</div>
          ${item.description ? `<div class="text-xs text-slate-500 mt-0.5 truncate max-w-md">${esc(item.description)}</div>` : ""}
          ${item.qa_notes ? `<div class="text-[10px] text-slate-600 mt-0.5 truncate max-w-md">QA: ${esc(item.qa_notes)}</div>` : ""}
        </td>
        <td class="py-2.5 px-3 text-center">${prCell}</td>
        <td class="py-2.5 px-3">
          <span class="badge ${statusBadgeClass}">${statusLabel}</span>
        </td>
        <td class="py-2.5 px-3 text-right">
          ${isDone ? '' : buildActionButtons(item, data)}
        </td>`;
      tbody.appendChild(tr);
    });
  }

  function buildActionButtons(item, data) {
    let analyserBtn = "";
    if (data.enterprise_id) {
      const params = new URLSearchParams({
        enterprise_id: data.enterprise_id,
        repo_owner: data.repo_owner || "",
        repo_name: data.repo_name || "",
        rn_project: _activeProjectIndex,
        rn_row: item.row,
      });
      if (item.pr_number) {
        params.set("pr_number", item.pr_number);
      }
      analyserBtn = `
        <a href="/pr-analyser?${params.toString()}"
           class="btn btn-sm px-3 py-1.5 text-white font-semibold no-underline inline-flex items-center"
           style="background:#7c3aed;"
           onmouseover="this.style.background='#8b5cf6'"
           onmouseout="this.style.background='#7c3aed'">
          <svg class="w-3.5 h-3.5 mr-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/></svg>
          Test with PR Analyser
        </a>`;
    }

    return `
      <div class="flex items-center gap-1.5 justify-end">
        ${analyserBtn}
        <button onclick="markItemComplete(${_activeProjectIndex}, ${item.row})"
                class="btn btn-sm btn-success" title="Mark as Tested"
                id="complete-btn-${item.row}">
          <svg class="w-3.5 h-3.5 mr-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/></svg>
          Mark Tested
        </button>
      </div>`;
  }

  // ── Actions ────────────────────────────────────────────────────────

  window.markItemComplete = async function (projIdx, row) {
    const btn = document.getElementById(`complete-btn-${row}`);
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<div class="spinner mr-1"></div> Updating...';
    }

    try {
      const timestamp = new Date().toISOString().slice(0, 16).replace("T", " ");
      const res = await fetch(`/api/v1/release-notes/${projIdx}/items/${row}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comment: `Manually tested on ${timestamp}` }),
      });
      const data = await res.json();

      if (data.error) {
        showToast(`Error: ${data.error}`, "error");
        if (btn) { btn.disabled = false; btn.innerHTML = "Mark Tested"; }
        return;
      }

      showToast("Marked as Tested. Excel updated.", "success");
      updateRowToComplete(row);
      refreshSummary();
    } catch (err) {
      console.error("Mark complete failed:", err);
      showToast("Failed to update status.", "error");
      if (btn) { btn.disabled = false; btn.innerHTML = "Mark Tested"; }
    }
  };

  function updateRowToComplete(row) {
    const tr = document.getElementById(`rn-row-${row}`);
    if (!tr) return;

    const statusCell = tr.querySelector("td:first-child");
    if (statusCell) {
      statusCell.innerHTML =
        '<svg class="w-5 h-5 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>';
    }

    const cells = tr.querySelectorAll("td");
    const badgeCell = cells[3];
    if (badgeCell) {
      badgeCell.innerHTML = '<span class="badge badge-passed">Testing Completed</span>';
    }

    const actionCell = tr.querySelector("td:last-child");
    if (actionCell) actionCell.innerHTML = "";

    const item = _activeItems.find((i) => i.row === row);
    if (item) { item.status = "Testing Completed"; item.is_done = true; }
  }

  async function refreshSummary() {
    try {
      const res = await fetch("/api/v1/release-notes/summary");
      const data = await res.json();
      if (data.configured) {
        _projects = data.projects || [];
        renderProjectCards();
      }
    } catch (err) {
      console.error("Failed to refresh summary:", err);
    }
  }

  window.refreshReleaseNotes = async function () {
    const btn = document.getElementById("rnRefreshBtn");
    if (btn) btn.disabled = true;
    await refreshSummary();
    if (_activeProjectIndex !== null) await expandProject(_activeProjectIndex);
    if (btn) btn.disabled = false;
  };

  window.closeItemsPanel = function () {
    document.getElementById("rnItemsPanel").style.display = "none";
    _activeProjectIndex = null;
    _activeItems = [];
  };

  // ── Toast ──────────────────────────────────────────────────────────

  function showToast(message, type) {
    const existing = document.getElementById("rn-toast");
    if (existing) existing.remove();

    const bg = { success: "bg-green-600", error: "bg-red-600", info: "bg-indigo-600" };
    const icon = type === "success"
      ? '<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/></svg>'
      : '<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>';

    const toast = document.createElement("div");
    toast.id = "rn-toast";
    toast.className = `fixed bottom-6 right-6 ${bg[type] || bg.info} text-white text-sm px-5 py-3 rounded-lg shadow-xl z-50 flex items-center gap-2 fade-in`;
    toast.innerHTML = `${icon}<span>${esc(message)}</span>`;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.3s";
      setTimeout(() => toast.remove(), 300);
    }, 4000);
  }

  function esc(str) {
    if (!str) return "";
    const d = document.createElement("div");
    d.textContent = String(str);
    return d.innerHTML;
  }
})();
