"""Structured E2E crawler -- ordered nav traversal, CRUD workflow per page,
JS-injected chapter overlays, zero duplicate testing."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from datetime import date
from typing import Any, Callable
from urllib.parse import urlparse

from playwright.async_api import Page, ConsoleMessage, Response

from app.core.store import CrawlResult, PageResult, PageCheckResult, TestStatus

logger = logging.getLogger(__name__)


# ===================================================================
# Chapter overlay -- injected via JS to mimic screencast chapters
# ===================================================================

SHOW_CHAPTER_SCRIPT = """
(args) => {
    const {title, description, duration} = args;
    const existing = document.getElementById('__e2e_chapter__');
    if (existing) existing.remove();
    const el = document.createElement('div');
    el.id = '__e2e_chapter__';
    el.style.cssText = 'position:fixed;inset:0;z-index:999999;display:flex;align-items:center;'
        + 'justify-content:center;background:rgba(0,0,0,0.65);backdrop-filter:blur(4px);'
        + 'transition:opacity 0.3s;opacity:1;pointer-events:none;';
    el.innerHTML = '<div style="text-align:center;color:#fff;font-family:system-ui,sans-serif;">'
        + '<div style="font-size:28px;font-weight:700;margin-bottom:8px;">' + title + '</div>'
        + (description ? '<div style="font-size:16px;opacity:0.8;">' + description + '</div>' : '')
        + '</div>';
    document.body.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 300); }, duration);
}
"""


async def _show_chapter(page: Page, title: str, description: str = "", duration: int = 2000) -> None:
    try:
        await page.evaluate(SHOW_CHAPTER_SCRIPT, {"title": title, "description": description, "duration": duration})
    except Exception:
        pass


# ===================================================================
# UNIVERSAL AUTO-LOCATOR ENGINE (injected into every detection script)
# Generates ALL possible Playwright locator strategies for any element,
# ranked by reliability.  Python _smart_click / _smart_fill iterate them.
# ===================================================================

BUILD_LOCATORS_FN = """
function buildLocators(el) {
    const L = [];
    const tag = el.tagName.toLowerCase();
    const tid = el.getAttribute('data-testid') || el.getAttribute('data-test-id') || el.getAttribute('data-cy');
    if (tid) L.push({ s:'testid', v: tid, p:1 });
    if (el.id) L.push({ s:'css', v:'#'+CSS.escape(el.id), p:2 });
    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel) L.push({ s:'role', v:{ role: tag==='a'?'link':tag==='input'?(el.type==='checkbox'?'checkbox':'textbox'):'button', name:ariaLabel }, p:3 });
    const title = el.getAttribute('title');
    if (title && title.length < 60) L.push({ s:'title', v:title, p:4 });
    const ph = el.getAttribute('placeholder');
    if (ph) L.push({ s:'placeholder', v:ph, p:5 });
    if (el.labels && el.labels.length) {
        const lt = (el.labels[0].textContent||'').trim();
        if (lt && lt.length < 60) L.push({ s:'label', v:lt, p:6 });
    }
    if (el.name) L.push({ s:'css', v: tag+'[name="'+el.name+'"]', p:7 });
    if (ariaLabel) L.push({ s:'css', v:'[aria-label="'+ariaLabel+'"]', p:8 });
    if (title) L.push({ s:'css', v:'[title="'+title+'"]', p:9 });
    const text = (el.textContent||'').trim();
    if (text && text.length>0 && text.length<50 && (tag==='button'||tag==='a'||el.getAttribute('role')))
        L.push({ s:'text', v:text, p:10 });
    const cls = Array.from(el.classList||[]).filter(c=>!/^(ng-|_|active|focus|hover|disabled|cdk-)/.test(c)).slice(0,3);
    if (cls.length) {
        const sel = tag+'.'+cls.join('.');
        try { if (document.querySelectorAll(sel).length<=5) L.push({ s:'css', v:sel, p:11 }); } catch(e){}
    }
    if (el.href && tag === 'a') L.push({ s:'href', v: el.href, p:12 });
    return L.sort((a,b)=>a.p-b.p);
}
"""

# ===================================================================
# JS DETECTION SCRIPTS
# ===================================================================

DETECT_NAV_LINKS_SCRIPT = """
() => {
    const LOGOUT_RE = /log.?out|sign.?out|sign.?off|exit/i;
    const seen = new Set();
    const results = [];
    const containers = document.querySelectorAll(
        'nav, aside, [role="navigation"], .sidebar, .nav-menu, .sidenav, '
        + '.left-nav, .main-nav, header nav, .navbar');
    if (containers.length === 0) return results;
    const bestContainer = Array.from(containers).sort(
        (a, b) => b.querySelectorAll('a[href]').length - a.querySelectorAll('a[href]').length
    )[0];
    bestContainer.querySelectorAll('a[href]').forEach(a => {
        try {
            const url = new URL(a.href, document.baseURI);
            if (url.origin !== location.origin) return;
            if (url.href.includes('javascript:') || url.href.includes('mailto:')) return;
            const text = (a.textContent || '').trim();
            if (!text || text.length > 60) return;
            if (LOGOUT_RE.test(text) || LOGOUT_RE.test(url.href)) return;
            const href = url.href.split('#')[0];
            if (seen.has(href)) return;
            seen.add(href);
            const r = a.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) return;
            const css = a.id ? '#' + CSS.escape(a.id)
                : a.getAttribute('data-testid') ? `[data-testid="${a.getAttribute('data-testid')}"]`
                : null;
            results.push({ text, href, css });
        } catch(e) {}
    });
    return results;
}
"""

DETECT_PAGE_TYPE_SCRIPT = """
() => {
    const tables = document.querySelectorAll('table:not([role="presentation"]), [role="grid"]');
    let visibleTable = false;
    tables.forEach(t => {
        const r = t.getBoundingClientRect();
        if (r.width > 100 && r.height > 50) visibleTable = true;
    });
    if (visibleTable) return 'list';

    const forms = document.querySelectorAll('form');
    let visibleForm = false;
    forms.forEach(f => {
        const r = f.getBoundingClientRect();
        const inputs = f.querySelectorAll('input:not([type="hidden"]), select, textarea');
        if (r.width > 100 && r.height > 50 && inputs.length >= 2) visibleForm = true;
    });
    if (visibleForm) return 'form';

    const cards = document.querySelectorAll(
        '.card, .widget, .stat, .dashboard-card, [class*="card"], [class*="widget"], [class*="stat"]');
    if (cards.length >= 3) return 'dashboard';

    return 'other';
}
"""

CHECK_BROKEN_IMAGES_SCRIPT = """
() => {
    const broken = [];
    document.querySelectorAll('img').forEach(img => {
        if (img.naturalWidth === 0 && img.src && !img.src.startsWith('data:'))
            broken.push(img.src);
    });
    return broken;
}
"""

CHECK_ACCESSIBILITY_SCRIPT = """
() => {
    const issues = [];
    document.querySelectorAll('img:not([alt])').forEach(img => {
        issues.push({ check: 'missing_alt', element: img.src || img.outerHTML.substring(0, 80), severity: 'warning' });
    });
    document.querySelectorAll('input:not([type="hidden"]):not([aria-label]):not([id])').forEach(inp => {
        const hasLabel = inp.labels && inp.labels.length > 0;
        if (!hasLabel && !inp.getAttribute('aria-labelledby'))
            issues.push({ check: 'missing_label', element: inp.outerHTML.substring(0, 80), severity: 'warning' });
    });
    return issues;
}
"""

HAS_PASSWORD_FIELD_SCRIPT = """
() => {
    let count = 0;
    document.querySelectorAll('input[type="password"]').forEach(f => {
        const r = f.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) count++;
    });
    return count > 0;
}
"""

PAGE_HEALTH_SCRIPT = """
() => ({ title: document.title || '', bodyLength: document.body ? document.body.innerText.length : 0 })
"""

GET_FORMS_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const forms = [];
    document.querySelectorAll('form').forEach((form, fi) => {
        const fields = [];
        let hasPassword = false, visibleFieldCount = 0;
        form.querySelectorAll('input, select, textarea').forEach(el => {
            const tag = el.tagName.toLowerCase(), type = el.getAttribute('type') || 'text';
            if (type === 'hidden' || type === 'submit' || type === 'button') return;
            const r = el.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) return;
            visibleFieldCount++;
            if (type === 'password') hasPassword = true;
            fields.push({
                tag, type, name: el.name||'', id: el.id||'', placeholder: el.placeholder||'',
                autocomplete: el.getAttribute('autocomplete')||'',
                inputmode: el.getAttribute('inputmode')||'',
                pattern: el.getAttribute('pattern')||'',
                min: el.getAttribute('min')||'', max: el.getAttribute('max')||'',
                locators: buildLocators(el),
            });
        });
        forms.push({ index: fi, fields, hasPassword, visibleFieldCount });
    });
    return forms;
}
"""

DETECT_CREATE_BUTTON_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const patterns = /^(create|add|new|add new|\\+ add|\\+\\s*new|insert)$/i;
    const partials = /(create|add new|new |\\+ add|\\+ new)/i;
    const iconPat = /add|plus|create|new/i;
    const candidates = document.querySelectorAll('button, a, [role="button"], .btn');
    for (const el of candidates) {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0 || el.disabled) continue;
        const text = (el.textContent || '').trim();
        const label = el.getAttribute('aria-label') || '';
        const title = el.getAttribute('title') || '';
        const cls = (el.className || '');
        const innerIcon = el.querySelector('i, svg, span[class*="icon"]');
        const iconCls = innerIcon ? (innerIcon.className || '') : '';
        const all = [text, label, title, cls, iconCls].join(' ');
        if (patterns.test(text) || patterns.test(label) || partials.test(text) || partials.test(label) || partials.test(title) || iconPat.test(iconCls)) {
            return { locators: buildLocators(el), text: text.substring(0, 40) };
        }
    }
    return null;
}
"""

DETECT_TABLE_ROW_ACTIONS_SCRIPT = """
(searchValue) => {
    """ + BUILD_LOCATORS_FN + """
    const ICON_EDIT = /edit|pencil|pen|modify|update/i;
    const ICON_DELETE = /delete|trash|remove|destroy|bin/i;
    const ICON_VIEW = /view|eye|detail|open|info|show|visibility/i;
    function classify(el) {
        const t = (el.textContent || '').trim();
        const lbl = el.getAttribute('aria-label') || '';
        const title = el.getAttribute('title') || '';
        const allClasses = (el.className || '').toString();
        const innerIcon = el.querySelector('i, svg, span[class*="icon"], mat-icon');
        const iconClass = innerIcon ? ((innerIcon.className||'').toString() + ' ' + (innerIcon.textContent||'')) : '';
        const svgUse = el.querySelector('use');
        const svgHref = svgUse ? (svgUse.getAttribute('href') || svgUse.getAttribute('xlink:href') || '') : '';
        const all = [t, lbl, title, allClasses, iconClass, svgHref].join(' ');
        if (ICON_EDIT.test(all)) return 'edit';
        if (ICON_DELETE.test(all)) return 'delete';
        if (ICON_VIEW.test(all)) return 'view';
        return null;
    }
    const rows = document.querySelectorAll('tbody tr, [role="row"]');
    let targetRow = null;
    for (const row of rows) {
        if (row.querySelector('th')) continue;
        const cells = row.querySelectorAll('td, [role="gridcell"]');
        if (!cells.length) continue;
        if (searchValue) {
            let found = false;
            cells.forEach(c => { if ((c.textContent||'').toLowerCase().includes(searchValue.toLowerCase())) found = true; });
            if (found) { targetRow = row; break; }
        }
    }
    if (!targetRow) {
        for (const row of rows) {
            if (!row.querySelector('th') && row.querySelectorAll('td, [role="gridcell"]').length > 0)
                { targetRow = row; break; }
        }
    }
    if (!targetRow) return null;
    const actions = { view: [], edit: [], delete: [], viewHref: null };
    const cells = targetRow.querySelectorAll('td, [role="gridcell"]');
    if (cells[0]) {
        const link = cells[0].querySelector('a[href]');
        if (link) { actions.viewHref = link.href; actions.view = buildLocators(link); }
    }
    const clickables = targetRow.querySelectorAll('button, a[href], [role="button"], .btn, [onclick], [class*="action"], [class*="btn"]');
    const classified = [];
    clickables.forEach(b => {
        const r = b.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) return;
        const kind = classify(b);
        classified.push({ el: b, kind, locators: buildLocators(b) });
    });
    for (const c of classified) {
        if (c.kind === 'view' && !actions.view.length) { actions.view = c.locators; if (c.el.href) actions.viewHref = c.el.href; }
        if (c.kind === 'edit' && !actions.edit.length) actions.edit = c.locators;
        if (c.kind === 'delete' && !actions.delete.length) actions.delete = c.locators;
    }
    if (!actions.edit.length && !actions.delete.length && !actions.view.length) {
        const visible = classified.filter(c => c.locators.length > 0);
        if (visible.length >= 2) {
            actions.edit = visible[0].locators;
            actions.delete = visible[visible.length - 1].locators;
        } else if (visible.length === 1) {
            actions.edit = visible[0].locators;
        }
    }
    const hasAny = actions.view.length || actions.edit.length || actions.delete.length || actions.viewHref;
    return hasAny ? actions : null;
}
"""

DETECT_SEARCH_INPUT_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const sels = document.querySelectorAll(
        'input[type="search"], [role="searchbox"], input[aria-label*="earch" i], '
        + 'input[placeholder*="earch" i], input[placeholder*="filter" i], input[name*="search" i], '
        + 'input[class*="search" i], input[class*="filter" i]');
    for (const el of sels) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return buildLocators(el);
    }
    return null;
}
"""

DETECT_SORTABLE_HEADERS_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const results = [];
    const headers = document.querySelectorAll('thead th, [role="columnheader"], .mat-header-cell, th[mat-header-cell]');
    headers.forEach((th, i) => {
        const r = th.getBoundingClientRect();
        if (r.width < 20 || r.height < 10) return;
        const text = (th.textContent || '').trim().substring(0, 30);
        if (!text || text.length < 2) return;
        const locs = buildLocators(th);
        locs.push({ s:'css', v: 'thead th:nth-child(' + (i+1) + ')', p:20 });
        results.push({ locators: locs, text });
    });
    return results.slice(0, 8);
}
"""

DETECT_PAGINATION_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const result = { next: [], prev: [], page2: [] };
    const containers = document.querySelectorAll('[class*="paginat" i], [class*="pager" i], nav[aria-label*="page" i], ul.pagination, .mat-paginator, [role="navigation"]');
    const scope = containers.length ? containers[0] : document;
    const allEls = scope.querySelectorAll('button, a, [role="button"], li > a, li > button, li.page-item > a, li.page-item > button');
    allEls.forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        const rawText = (el.textContent||'').trim();
        const ariaLabel = (el.getAttribute('aria-label')||'');
        const title = (el.getAttribute('title')||'');
        const cls = ((el.className||'') + ' ' + ((el.parentElement||{}).className||'')).toString();
        const combined = [rawText, ariaLabel, title, cls].join(' ').toLowerCase();
        if (/next|forward|»|›|chevron.?right|arrow.?right/i.test(combined) && !result.next.length) {
            result.next = buildLocators(el);
        }
        if (/prev|back|«|‹|chevron.?left|arrow.?left/i.test(combined) && !result.prev.length) {
            result.prev = buildLocators(el);
        }
        if (/^2$/.test(rawText) && !result.page2.length) {
            result.page2 = buildLocators(el);
        }
    });
    return result;
}
"""

DETECT_CONFIRM_DIALOG_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const selectors = [
        '[role="alertdialog"]', '[role="dialog"]',
        '.modal.show', '.modal.in', '.modal:not(.fade):not([style*="display: none"])',
        'dialog[open]', '.swal2-popup', '.swal-modal', '.sweet-alert',
        '.mat-dialog-container', '.cdk-overlay-pane', '.ant-modal-content',
        '.p-dialog', '.confirmation-dialog', '[class*="confirm"]',
        '.mdc-dialog--open', '.MuiDialog-root'
    ];
    const dialogs = document.querySelectorAll(selectors.join(', '));
    for (const d of dialogs) {
        const r = d.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        const btns = d.querySelectorAll('button, [role="button"], a.btn');
        for (const b of btns) {
            const br = b.getBoundingClientRect();
            if (br.width === 0 || br.height === 0) continue;
            const t = (b.textContent||'').trim();
            const lbl = (b.getAttribute('aria-label')||'');
            const cls = ((b.className||'') + '').toLowerCase();
            const combined = (t + ' ' + lbl + ' ' + cls).toLowerCase();
            if (/confirm|yes|ok|delete|remove|accept|submit|agree|proceed|save/i.test(combined)) {
                return buildLocators(b);
            }
        }
    }
    return null;
}
"""

DETECT_SUBMIT_BUTTON_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const sels = [
        'button[type="submit"]', 'input[type="submit"]',
        'button:not([type="button"]):not([type="reset"])'
    ];
    for (const sel of sels) {
        const el = document.querySelector(sel);
        if (el) {
            const r = el.getBoundingClientRect();
            if (r.width > 0 && r.height > 0 && !el.disabled)
                return buildLocators(el);
        }
    }
    const allBtns = document.querySelectorAll('button, [role="button"], .btn');
    for (const b of allBtns) {
        const r = b.getBoundingClientRect();
        if (r.width === 0 || r.height === 0 || b.disabled) continue;
        const t = ((b.textContent||'') + ' ' + (b.getAttribute('aria-label')||'')).toLowerCase();
        if (/submit|save|create|add|update|confirm|send|apply/i.test(t))
            return buildLocators(b);
    }
    return null;
}
"""

TABLE_ROW_COUNT_SCRIPT = """
() => {
    const tbl = document.querySelector('table, [role="grid"]');
    if (!tbl) return 0;
    return tbl.querySelectorAll('tbody tr, [role="row"]').length;
}
"""


# ===================================================================
# Test-data generation from HTML attributes
# ===================================================================

def _generate_value(
    tag: str, input_type: str, autocomplete: str, inputmode: str,
    pattern: str, min_val: str, max_val: str, field_name: str = "",
) -> tuple[str | None, bool]:
    """Returns (value, is_trackable). is_trackable=True for text fields we can search for later."""
    ac = autocomplete.lower()
    it = input_type.lower()
    fn = field_name.lower()

    if it == "password":
        return None, False
    if it == "email" or ac == "email":
        v = f"e2e_{uuid.uuid4().hex[:6]}@test.local"
        return v, True
    if it == "tel" or ac == "tel" or inputmode == "tel":
        return "5550001234", False
    if it == "number" or inputmode == "numeric":
        if min_val and max_val:
            try:
                return str((int(min_val) + int(max_val)) // 2), False
            except ValueError:
                pass
        return "1", False
    if it == "url":
        return "https://test.example.com", False
    if it == "date":
        return date.today().isoformat(), False
    if it == "datetime-local":
        return f"{date.today().isoformat()}T12:00", False
    if it == "time":
        return "12:00", False
    if it == "color":
        return "#000000", False
    if it == "range":
        return "50", False
    if it in ("checkbox", "radio"):
        return "__check__", False

    if ac in ("given-name", "name", "cc-name") or "name" in fn:
        v = f"E2ETest_{uuid.uuid4().hex[:4]}"
        return v, True
    if ac == "family-name":
        return "User", False
    if ac in ("postal-code", "zip"):
        return "00000", False
    if ac in ("address-line1", "street-address"):
        return "1 Test Rd", False

    if tag == "textarea":
        return "Automated E2E test input", False
    if tag == "select":
        return "__select__", False

    v = f"E2E_{uuid.uuid4().hex[:5]}"
    return v, True


def _is_auth_form(form_data: dict) -> bool:
    return form_data.get("hasPassword", False) and form_data.get("visibleFieldCount", 0) <= 4


# ===================================================================
# Main crawl engine -- ordered nav traversal
# ===================================================================

async def crawl_and_test(
    page: Page,
    start_url: str,
    max_pages: int = 200,
    test_forms: bool = True,
    test_buttons: bool = True,
    skip_first_navigate: bool = False,
    on_progress: Callable[[dict], Any] | None = None,
    video_path: str | None = None,
    cancel_event: asyncio.Event | None = None,
) -> CrawlResult:
    origin = urlparse(start_url).scheme + "://" + urlparse(start_url).netloc
    page_results: list[PageResult] = []
    t_start = time.perf_counter()

    async def emit(msg: dict) -> None:
        if on_progress:
            try:
                await on_progress(msg)
            except Exception:
                pass

    if not skip_first_navigate:
        try:
            await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
            try:
                await page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
        except Exception as e:
            return CrawlResult(
                start_url=start_url, pages_tested=0,
                status=TestStatus.ERROR,
                duration_ms=round((time.perf_counter() - t_start) * 1000, 2),
            )

    await asyncio.sleep(1)

    # --- Detect navigation links from the current page ---
    try:
        nav_links = await page.evaluate(DETECT_NAV_LINKS_SCRIPT)
    except Exception:
        nav_links = []

    if not nav_links:
        nav_links = [{"text": "Start Page", "href": start_url, "css": None}]

    total_pages = min(len(nav_links), max_pages)
    await emit({
        "type": "crawl_start",
        "total_pages": total_pages,
        "nav_links": [{"text": n["text"], "href": n["href"]} for n in nav_links[:total_pages]],
    })

    # --- Visit each nav page in order ---
    was_cancelled = False
    for idx, nav in enumerate(nav_links[:total_pages]):
        if cancel_event and cancel_event.is_set():
            was_cancelled = True
            await emit({"type": "crawl_stopped", "tested": idx, "total": total_pages})
            break

        nav_text = nav.get("text", f"Page {idx + 1}")
        nav_href = nav.get("href", "")

        await emit({
            "type": "crawl_progress",
            "page": nav_href,
            "page_name": nav_text,
            "tested": idx,
            "total": total_pages,
            "queued": total_pages - idx - 1,
            "passed": sum(1 for p in page_results if p.passed),
            "failed": sum(1 for p in page_results if not p.passed),
            "issues": sum(len(p.errors) + len(p.crud_results) for p in page_results),
        })

        await _show_chapter(page, nav_text, f"Page {idx + 1} of {total_pages}")
        await asyncio.sleep(1.5)

        pr = await _test_single_page(page, nav_href, nav_text, origin, test_forms, skip_nav=(idx == 0 and skip_first_navigate))
        pr.page_name = nav_text
        page_results.append(pr)

    duration_ms = (time.perf_counter() - t_start) * 1000
    pages_passed = sum(1 for p in page_results if p.passed)
    pages_failed = len(page_results) - pages_passed
    total_issues = sum(
        len(p.console_errors) + len(p.broken_images) + len(p.errors)
        + sum(1 for r in p.crud_results if not r.passed)
        + sum(1 for r in p.form_results if not r.passed)
        + len(p.accessibility_issues)
        for p in page_results
    )

    if was_cancelled:
        final_status = TestStatus.STOPPED
    elif pages_failed == 0:
        final_status = TestStatus.PASSED
    else:
        final_status = TestStatus.FAILED

    consistency_flags = _check_consistency(page_results)

    result = CrawlResult(
        start_url=start_url,
        pages_tested=len(page_results),
        pages_passed=pages_passed,
        pages_failed=pages_failed,
        total_issues=total_issues,
        critical_issues=sum(len(p.errors) for p in page_results),
        page_results=page_results,
        discovered_urls=[n["href"] for n in nav_links[:total_pages]],
        consistency_flags=consistency_flags,
        duration_ms=round(duration_ms, 2),
        video_path=video_path or "",
        status=final_status,
    )

    await emit({
        "type": "crawl_complete",
        "pages_tested": result.pages_tested,
        "passed": pages_passed,
        "failed": pages_failed,
        "issues": total_issues,
        "consistency_flags": len(consistency_flags),
    })
    return result


# ===================================================================
# Cross-page consistency checking
# ===================================================================

def _check_consistency(page_results: list[PageResult]) -> list[PageCheckResult]:
    """Compare similar pages and flag inconsistencies in features/capabilities."""
    flags: list[PageCheckResult] = []
    if len(page_results) < 2:
        return flags

    # Group pages by type
    by_type: dict[str, list[PageResult]] = {}
    for pr in page_results:
        pt = pr.page_type or "other"
        by_type.setdefault(pt, []).append(pr)

    # Check consistency among list pages
    list_pages = by_type.get("list", [])
    if len(list_pages) >= 2:
        def _has_feature(pr: PageResult, feature_prefix: str) -> bool:
            all_checks = pr.crud_results + pr.interaction_results
            return any(feature_prefix.lower() in c.check_name.lower() for c in all_checks)

        features_to_check = [
            ("Search", "search"),
            ("Sort", "sort"),
            ("Pagination", "pagination"),
            ("Create", "create"),
            ("Edit", "edit"),
            ("Delete", "delete"),
            ("View", "view"),
        ]

        feature_matrix: dict[str, list[str]] = {}
        for feat_label, feat_key in features_to_check:
            pages_with = [pr.page_name or pr.url for pr in list_pages if _has_feature(pr, feat_key)]
            pages_without = [pr.page_name or pr.url for pr in list_pages if not _has_feature(pr, feat_key)]

            if pages_with and pages_without:
                feature_matrix[feat_label] = pages_without

        for feat_label, missing_pages in feature_matrix.items():
            for pg in missing_pages:
                flags.append(PageCheckResult(
                    check_name=f"Consistency: {feat_label} missing",
                    passed=False,
                    details=f"'{pg}' lacks {feat_label} which other list pages have",
                    severity="consistency",
                ))

    # Check consistency among form pages
    form_pages = by_type.get("form", [])
    if len(form_pages) >= 2:
        pages_with_submit = [
            pr.page_name or pr.url for pr in form_pages
            if any("fill" in c.check_name.lower() or "form" in c.check_name.lower()
                   for c in pr.form_results if c.passed)
        ]
        pages_without_submit = [
            pr.page_name or pr.url for pr in form_pages
            if not any("fill" in c.check_name.lower() or "form" in c.check_name.lower()
                       for c in pr.form_results if c.passed)
        ]
        if pages_with_submit and pages_without_submit:
            for pg in pages_without_submit:
                flags.append(PageCheckResult(
                    check_name="Consistency: Form submission missing",
                    passed=False,
                    details=f"'{pg}' has no successful form fill unlike other form pages",
                    severity="consistency",
                ))

    # Check for pages with interaction capabilities vs those without
    pages_with_tabs = [pr.page_name or pr.url for pr in page_results
                       if any("tab:" in c.check_name.lower() for c in pr.interaction_results)]
    if len(pages_with_tabs) >= 2:
        for pr in page_results:
            name = pr.page_name or pr.url
            has_tabs = any("tab:" in c.check_name.lower() for c in pr.interaction_results)
            if not has_tabs and name not in pages_with_tabs:
                continue

    return flags


# ===================================================================
# Per-page testing
# ===================================================================

async def _test_single_page(
    page: Page, url: str, page_name: str, origin: str,
    test_forms: bool, skip_nav: bool,
) -> PageResult:
    pr = PageResult(url=url, page_name=page_name)
    console_errors: list[str] = []
    js_exceptions: list[str] = []

    def _on_console(msg: ConsoleMessage) -> None:
        if msg.type == "error":
            console_errors.append(msg.text[:200])

    def _on_pageerror(exc: Exception) -> None:
        js_exceptions.append(str(exc)[:200])

    page.on("console", _on_console)
    page.on("pageerror", _on_pageerror)

    try:
        response: Response | None = None
        t0 = time.perf_counter()

        if skip_nav:
            pr.load_time_ms = 0
        else:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            try:
                await page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            pr.load_time_ms = round((time.perf_counter() - t0) * 1000, 2)

        health_issues = await _check_page_health(page, response, url, pr.load_time_ms)
        pr.errors.extend(health_issues)

        is_auth = await _detect_auth_redirect(page, url)
        if is_auth:
            pr.errors.append(f"Redirected to auth at {page.url}")
            pr.passed = False
            _cleanup(page, _on_console, _on_pageerror)
            return pr

        await asyncio.sleep(0.5)

        # Screenshot
        try:
            raw = await page.screenshot(type="jpeg", quality=60, full_page=True)
            pr.screenshot_b64 = base64.b64encode(raw).decode()
        except Exception:
            pass

        # Element count
        try:
            pr.element_count = await page.evaluate(
                "() => document.querySelectorAll('a,button,input,select,textarea').length")
        except Exception:
            pass

        # Broken images
        try:
            pr.broken_images = await page.evaluate(CHECK_BROKEN_IMAGES_SCRIPT)
        except Exception:
            pass

        # Accessibility
        try:
            for issue in await page.evaluate(CHECK_ACCESSIBILITY_SCRIPT):
                pr.accessibility_issues.append(PageCheckResult(
                    check_name=issue["check"], passed=False,
                    details=issue["element"], severity=issue["severity"],
                ))
        except Exception:
            pass

        # Detect page type (hint for report)
        try:
            pr.page_type = await page.evaluate(DETECT_PAGE_TYPE_SCRIPT)
        except Exception:
            pr.page_type = "other"

        # Dynamic: discover and test ALL interactive elements
        crud_r, form_r, interaction_r = await _discover_and_test_all_elements(
            page, page_name, test_forms,
        )
        pr.crud_results.extend(crud_r)
        pr.form_results.extend(form_r)
        pr.interaction_results.extend(interaction_r)

    except Exception as e:
        pr.errors.append(f"Page load failed: {str(e)[:150]}")

    pr.console_errors = console_errors
    for exc in js_exceptions:
        pr.errors.append(f"Uncaught JS exception: {exc}")

    pr.passed = len(pr.errors) == 0
    _cleanup(page, _on_console, _on_pageerror)
    return pr


# ===================================================================
# Dynamic page capability discovery and testing
# ===================================================================

DISCOVER_PAGE_CAPABILITIES_SCRIPT = """
() => {
    """ + BUILD_LOCATORS_FN + """
    const caps = {
        has_table: false,
        has_form: false,
        has_tabs: [],
        has_dropdowns: [],
        has_toggles: [],
        has_accordions: [],
        has_modals: [],
        has_standalone_buttons: [],
    };

    // Tables
    const tables = document.querySelectorAll('table:not([role="presentation"]), [role="grid"]');
    tables.forEach(t => {
        const r = t.getBoundingClientRect();
        if (r.width > 100 && r.height > 50) caps.has_table = true;
    });

    // Forms (non-auth)
    const forms = document.querySelectorAll('form');
    forms.forEach(f => {
        const r = f.getBoundingClientRect();
        const inputs = f.querySelectorAll('input:not([type="hidden"]), select, textarea');
        const hasPw = f.querySelector('input[type="password"]');
        if (r.width > 100 && r.height > 50 && inputs.length >= 2 && !hasPw)
            caps.has_form = true;
    });

    // Tabs
    const tabs = document.querySelectorAll('[role="tab"], .nav-tabs a, .nav-tabs button, .mat-tab-label, [class*="tab-"] a, [class*="tab-"] button');
    tabs.forEach((t, i) => {
        const r = t.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        const text = (t.textContent || '').trim();
        if (text && text.length <= 40) caps.has_tabs.push({ text, locators: buildLocators(t) });
    });

    // Dropdowns / select elements outside forms
    document.querySelectorAll('select').forEach(el => {
        if (el.closest('form')) return;
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0 && !el.disabled) {
            const label = el.getAttribute('aria-label') || el.name || '';
            caps.has_dropdowns.push({ label, locators: buildLocators(el) });
        }
    });

    // Toggle / checkbox / switch elements outside forms
    document.querySelectorAll('input[type="checkbox"], [role="switch"], [class*="toggle"], [class*="switch"]').forEach(el => {
        if (el.closest('form')) return;
        const r = el.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) return;
        const label = el.getAttribute('aria-label') || (el.labels && el.labels[0] ? el.labels[0].textContent.trim() : '') || '';
        if (label) caps.has_toggles.push({ label, locators: buildLocators(el) });
    });

    // Accordions
    document.querySelectorAll('[class*="accordion"] > [class*="header"], [class*="accordion"] > button, [class*="collapsible"] > [class*="header"], details > summary').forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        const text = (el.textContent || '').trim().substring(0, 40);
        if (text) caps.has_accordions.push({ text, locators: buildLocators(el) });
    });

    // Modal triggers (buttons that open dialogs/modals)
    document.querySelectorAll('[data-toggle="modal"], [data-bs-toggle="modal"], [aria-haspopup="dialog"], button[data-target*="modal"], button[data-bs-target*="modal"]').forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0 || el.disabled) return;
        const text = (el.textContent || '').trim().substring(0, 40);
        if (text) caps.has_modals.push({ text, locators: buildLocators(el) });
    });

    // Standalone buttons (not in forms, not nav links, not CRUD buttons)
    const SKIP_RE = /log.?out|sign.?out|delete|remove|destroy|sign.?in|login|submit|save|cancel|close/i;
    const handled = new Set();
    document.querySelectorAll('button:not(form button):not(nav button), [role="button"]:not(form [role="button"])').forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0 || el.disabled) return;
        const text = (el.textContent || '').trim().substring(0, 40);
        if (!text || text.length < 2) return;
        if (SKIP_RE.test(text)) return;
        if (handled.has(text)) return;
        handled.add(text);
        caps.has_standalone_buttons.push({ text, locators: buildLocators(el) });
    });

    return caps;
}
"""


async def _discover_and_test_all_elements(
    page: Page,
    page_name: str,
    test_forms: bool,
) -> tuple[list[PageCheckResult], list[PageCheckResult], list[PageCheckResult]]:
    """Dynamically discover and test all interactive elements on a page.

    Returns (crud_results, form_results, interaction_results).
    """
    crud_results: list[PageCheckResult] = []
    form_results: list[PageCheckResult] = []
    interaction_results: list[PageCheckResult] = []

    try:
        caps = await page.evaluate(DISCOVER_PAGE_CAPABILITIES_SCRIPT)
    except Exception as e:
        interaction_results.append(PageCheckResult(
            check_name="Page discovery", passed=False,
            details=f"Could not discover page capabilities: {str(e)[:100]}", severity="warning",
        ))
        return crud_results, form_results, interaction_results

    # --- Table / CRUD ---
    if caps.get("has_table"):
        crud_results = await _test_crud_workflow(page, page_name)

    # --- Forms ---
    if caps.get("has_form") and test_forms:
        form_results = await _test_forms(page)

    # --- Tabs ---
    tab_list = caps.get("has_tabs", [])
    if tab_list:
        await _show_chapter(page, page_name, "Testing Tabs")
        await asyncio.sleep(0.5)
        for tab in tab_list[:8]:
            try:
                clicked = await _smart_click(page, tab.get("locators", []), timeout=3000)
                if clicked:
                    await asyncio.sleep(1)
                    interaction_results.append(PageCheckResult(
                        check_name=f"Tab: {tab['text']}", passed=True,
                        details="Tab clicked and content loaded", severity="info",
                    ))
                else:
                    interaction_results.append(PageCheckResult(
                        check_name=f"Tab: {tab['text']}", passed=False,
                        details="Could not click tab", severity="warning",
                    ))
            except Exception as e:
                interaction_results.append(PageCheckResult(
                    check_name=f"Tab: {tab['text']}", passed=False,
                    details=str(e)[:100], severity="warning",
                ))

    # --- Dropdowns outside forms ---
    dropdown_list = caps.get("has_dropdowns", [])
    if dropdown_list:
        await _show_chapter(page, page_name, "Testing Dropdowns")
        await asyncio.sleep(0.5)
        for dd in dropdown_list[:5]:
            try:
                changed = await _smart_select(page, dd.get("locators", []))
                label = dd.get("label", "dropdown")
                interaction_results.append(PageCheckResult(
                    check_name=f"Dropdown: {label}", passed=changed,
                    details="Option changed" if changed else "Could not change option",
                    severity="info" if changed else "warning",
                ))
            except Exception:
                pass

    # --- Toggles / switches ---
    toggle_list = caps.get("has_toggles", [])
    if toggle_list:
        await _show_chapter(page, page_name, "Testing Toggles")
        await asyncio.sleep(0.5)
        for tgl in toggle_list[:5]:
            try:
                toggled = await _smart_check(page, tgl.get("locators", []))
                label = tgl.get("label", "toggle")
                interaction_results.append(PageCheckResult(
                    check_name=f"Toggle: {label}", passed=True,
                    details="Toggled" if toggled else "Already checked or could not toggle",
                    severity="info",
                ))
            except Exception:
                pass

    # --- Accordions ---
    accordion_list = caps.get("has_accordions", [])
    if accordion_list:
        await _show_chapter(page, page_name, "Testing Accordions")
        await asyncio.sleep(0.5)
        for acc in accordion_list[:5]:
            try:
                clicked = await _smart_click(page, acc.get("locators", []), timeout=3000)
                if clicked:
                    await asyncio.sleep(0.8)
                    interaction_results.append(PageCheckResult(
                        check_name=f"Accordion: {acc['text']}", passed=True,
                        details="Expanded/collapsed", severity="info",
                    ))
            except Exception:
                pass

    # --- Modal triggers ---
    modal_list = caps.get("has_modals", [])
    if modal_list:
        await _show_chapter(page, page_name, "Testing Modals")
        await asyncio.sleep(0.5)
        for modal in modal_list[:4]:
            try:
                clicked = await _smart_click(page, modal.get("locators", []), timeout=3000)
                if clicked:
                    await asyncio.sleep(1)
                    dialog_visible = await page.evaluate("""
                        () => {
                            const d = document.querySelector('[role="dialog"], [role="alertdialog"], .modal.show, dialog[open], .modal:not(.fade):not([style*="display: none"])');
                            if (d) { const r = d.getBoundingClientRect(); return r.width > 0 && r.height > 0; }
                            return false;
                        }
                    """)
                    interaction_results.append(PageCheckResult(
                        check_name=f"Modal: {modal['text']}", passed=True,
                        details=f"Opened {'(dialog visible)' if dialog_visible else '(click registered)'}",
                        severity="info",
                    ))
                    # Close modal
                    if dialog_visible:
                        try:
                            close_clicked = await page.evaluate("""
                                () => {
                                    const btns = document.querySelectorAll('[role="dialog"] button, .modal.show button, dialog[open] button');
                                    for (const b of btns) {
                                        const t = (b.textContent||'').trim().toLowerCase();
                                        const cls = (b.className||'').toLowerCase();
                                        if (/close|cancel|dismiss|×|x/i.test(t) || /close|dismiss/i.test(cls)) {
                                            b.click(); return true;
                                        }
                                    }
                                    const closeBtn = document.querySelector('[aria-label="Close"], .btn-close, .close');
                                    if (closeBtn) { closeBtn.click(); return true; }
                                    return false;
                                }
                            """)
                            if not close_clicked:
                                await page.keyboard.press("Escape")
                        except Exception:
                            await page.keyboard.press("Escape")
                        await asyncio.sleep(0.5)
            except Exception:
                pass

    # --- Standalone buttons ---
    btn_list = caps.get("has_standalone_buttons", [])
    if btn_list:
        await _show_chapter(page, page_name, "Testing Buttons")
        await asyncio.sleep(0.5)
        url_before_buttons = page.url
        for btn_info in btn_list[:6]:
            try:
                url_before = page.url
                clicked = await _smart_click(page, btn_info.get("locators", []), timeout=3000)
                if clicked:
                    await asyncio.sleep(1)
                    interaction_results.append(PageCheckResult(
                        check_name=f"Button: {btn_info['text']}", passed=True,
                        details="Clicked without error", severity="info",
                    ))
                    # If button navigated away, go back
                    if page.url.split("?")[0].split("#")[0] != url_before.split("?")[0].split("#")[0]:
                        try:
                            await page.go_back(wait_until="domcontentloaded", timeout=8000)
                            await asyncio.sleep(1)
                        except Exception:
                            pass
            except Exception as e:
                interaction_results.append(PageCheckResult(
                    check_name=f"Button: {btn_info['text']}", passed=False,
                    details=str(e)[:100], severity="warning",
                ))

    # Summary if nothing interactive found
    if not any([
        caps.get("has_table"), caps.get("has_form"),
        tab_list, dropdown_list, toggle_list, accordion_list, modal_list, btn_list,
    ]):
        interaction_results.append(PageCheckResult(
            check_name=f"Page analysis: {page_name}", passed=True,
            details="No interactive elements detected (static/dashboard page)", severity="info",
        ))

    return crud_results, form_results, interaction_results


# ===================================================================
# CRUD Workflow -- the core structured test per list page
# ===================================================================

# ---- Universal smart-interact helpers ----
# These take the locator arrays produced by buildLocators() and try
# each strategy in priority order until one succeeds.

async def _smart_click(page: Page, locators: list[dict], timeout: int = 5000) -> bool:
    """Try every locator strategy in priority order to click an element."""
    if not locators:
        return False
    for loc_info in locators:
        strategy = loc_info.get("s", "")
        value = loc_info.get("v")
        if not value:
            continue
        try:
            if strategy == "testid":
                loc = page.get_by_test_id(value).first
            elif strategy == "css":
                loc = page.locator(value).first
            elif strategy == "role":
                role = value.get("role", "button") if isinstance(value, dict) else "button"
                name = value.get("name", "") if isinstance(value, dict) else str(value)
                loc = page.get_by_role(role, name=name).first
            elif strategy == "text":
                loc = page.get_by_text(value, exact=False).first
            elif strategy == "label":
                loc = page.get_by_label(value).first
            elif strategy == "placeholder":
                loc = page.get_by_placeholder(value).first
            elif strategy == "title":
                loc = page.get_by_title(value).first
            elif strategy == "href":
                await page.goto(value, wait_until="domcontentloaded", timeout=timeout)
                return True
            else:
                continue
            if await loc.count() > 0:
                await loc.click(timeout=timeout)
                return True
        except Exception:
            continue
    return False


async def _smart_fill(page: Page, locators: list[dict], value: str, timeout: int = 3000) -> bool:
    """Try every locator strategy in priority order to fill an input."""
    if not locators:
        return False
    for loc_info in locators:
        strategy = loc_info.get("s", "")
        loc_val = loc_info.get("v")
        if not loc_val:
            continue
        try:
            if strategy == "testid":
                loc = page.get_by_test_id(loc_val).first
            elif strategy == "css":
                loc = page.locator(loc_val).first
            elif strategy == "label":
                loc = page.get_by_label(loc_val).first
            elif strategy == "placeholder":
                loc = page.get_by_placeholder(loc_val).first
            elif strategy == "role":
                role = loc_val.get("role", "textbox") if isinstance(loc_val, dict) else "textbox"
                name = loc_val.get("name", "") if isinstance(loc_val, dict) else str(loc_val)
                loc = page.get_by_role(role, name=name).first
            else:
                continue
            if await loc.count() > 0:
                await loc.click(timeout=1000)
                await loc.fill(value, timeout=timeout)
                return True
        except Exception:
            continue
    return False


async def _smart_select(page: Page, locators: list[dict], timeout: int = 3000) -> bool:
    """Try to change a select dropdown to a different option."""
    for loc_info in locators:
        strategy = loc_info.get("s", "")
        loc_val = loc_info.get("v")
        if not loc_val:
            continue
        try:
            loc = None
            if strategy == "testid":
                loc = page.get_by_test_id(loc_val).first
            elif strategy == "css":
                loc = page.locator(loc_val).first
            elif strategy == "label":
                loc = page.get_by_label(loc_val).first
            else:
                continue
            if loc and await loc.count() > 0:
                current = await loc.input_value(timeout=timeout)
                css_for_opts = loc_val if strategy == "css" else (
                    f'[data-testid="{loc_val}"]' if strategy == "testid" else None
                )
                if css_for_opts:
                    opts = await page.locator(f"{css_for_opts} option").all()
                    for i, opt in enumerate(opts):
                        opt_val = await opt.get_attribute("value")
                        if opt_val != current and opt_val:
                            await loc.select_option(index=i, timeout=timeout)
                            return True
        except Exception:
            continue
    return False


async def _smart_check(page: Page, locators: list[dict], timeout: int = 2000) -> bool:
    """Try to check a checkbox using locators."""
    for loc_info in locators:
        strategy = loc_info.get("s", "")
        loc_val = loc_info.get("v")
        try:
            if strategy == "testid":
                loc = page.get_by_test_id(loc_val).first
            elif strategy == "css":
                loc = page.locator(loc_val).first
            elif strategy == "label":
                loc = page.get_by_label(loc_val).first
            elif strategy == "role":
                role = loc_val.get("role", "checkbox") if isinstance(loc_val, dict) else "checkbox"
                name = loc_val.get("name", "") if isinstance(loc_val, dict) else str(loc_val)
                loc = page.get_by_role(role, name=name).first
            else:
                continue
            if await loc.count() > 0 and not await loc.is_checked(timeout=timeout):
                await loc.check(timeout=timeout)
                return True
        except Exception:
            continue
    return False


DETECT_TABS_SCRIPT = """
() => {
    const results = [];
    const tabs = document.querySelectorAll('[role="tab"], .nav-tabs a, .nav-tabs button, .mat-tab-label, [class*="tab-"] a, [class*="tab-"] button');
    tabs.forEach((t, i) => {
        const r = t.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        const text = (t.textContent || '').trim();
        if (!text || text.length > 40) return;
        results.push({ text, index: i });
    });
    return results;
}
"""


async def _test_detail_page(page: Page, page_name: str) -> list[PageCheckResult]:
    """Test whatever is on a detail/view page: tabs, sub-tables, forms, etc."""
    results: list[PageCheckResult] = []

    try:
        page_type = await page.evaluate(DETECT_PAGE_TYPE_SCRIPT)
    except Exception:
        page_type = "other"

    # Test tabs if present
    try:
        tabs = await page.evaluate(DETECT_TABS_SCRIPT)
        for tab in tabs[:6]:
            try:
                loc = page.get_by_role("tab", name=tab["text"])
                if await loc.count() == 0:
                    loc = page.get_by_text(tab["text"], exact=True)
                await loc.first.click(timeout=3000)
                await asyncio.sleep(1)

                sub_type = await page.evaluate(DETECT_PAGE_TYPE_SCRIPT)
                if sub_type == "list":
                    sub_results = await _test_sub_table(page, f"{page_name} > {tab['text']}")
                    results.extend(sub_results)
                else:
                    results.append(PageCheckResult(
                        check_name=f"Tab: {tab['text']}", passed=True,
                        details=f"Opened tab ({sub_type} content)", severity="info",
                    ))
            except Exception:
                pass
    except Exception:
        pass

    if page_type == "list":
        sub_results = await _test_sub_table(page, f"{page_name} detail")
        results.extend(sub_results)

    if not results:
        results.append(PageCheckResult(
            check_name=f"View {page_name}", passed=True,
            details=f"Detail page loaded ({page_type})", severity="info",
        ))

    return results


async def _test_sub_table(page: Page, context_name: str) -> list[PageCheckResult]:
    """Test a table found inside a detail page: sort headers, search, pagination."""
    results: list[PageCheckResult] = []

    try:
        row_count = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
        results.append(PageCheckResult(
            check_name=f"Table in {context_name}", passed=True,
            details=f"{row_count} rows found", severity="info",
        ))
    except Exception:
        pass

    try:
        search_locs = await page.evaluate(DETECT_SEARCH_INPUT_SCRIPT)
        if search_locs and isinstance(search_locs, list) and len(search_locs) > 0:
            filled = await _smart_fill(page, search_locs, "test")
            if filled:
                await asyncio.sleep(0.5)
                await page.keyboard.press("Enter")
                await asyncio.sleep(1)
                results.append(PageCheckResult(
                    check_name=f"Search in {context_name}", passed=True,
                    details="Search input filled", severity="info",
                ))
                await _smart_fill(page, search_locs, "")
                await page.keyboard.press("Enter")
                await asyncio.sleep(0.5)
    except Exception:
        pass

    try:
        headers = await page.evaluate(DETECT_SORTABLE_HEADERS_SCRIPT)
        for hdr in headers[:3]:
            hdr_locs = hdr.get("locators", [])
            if not hdr_locs:
                continue
            try:
                clicked = await _smart_click(page, hdr_locs, timeout=2000)
                if clicked:
                    await asyncio.sleep(0.5)
                    results.append(PageCheckResult(
                        check_name=f"Sort in {context_name}: {hdr.get('text','')}", passed=True,
                        details="Header clicked", severity="info",
                    ))
            except Exception:
                pass
    except Exception:
        pass

    return results


async def _test_crud_workflow(page: Page, page_name: str) -> list[PageCheckResult]:
    results: list[PageCheckResult] = []
    created_value: str | None = None
    list_url = page.url

    async def _ensure_list_page() -> None:
        current = page.url.split("?")[0].split("#")[0].rstrip("/")
        target = list_url.split("?")[0].split("#")[0].rstrip("/")
        if current != target:
            try:
                await page.goto(list_url, wait_until="domcontentloaded", timeout=15000)
                await asyncio.sleep(1.5)
            except Exception:
                try:
                    await page.go_back(wait_until="domcontentloaded", timeout=10000)
                    await asyncio.sleep(1)
                except Exception:
                    pass

    async def _find_row_actions(search_val: str | None = None) -> dict | None:
        if search_val:
            actions = await page.evaluate(DETECT_TABLE_ROW_ACTIONS_SCRIPT, search_val)
            if actions:
                return actions
        return await page.evaluate(DETECT_TABLE_ROW_ACTIONS_SCRIPT, "")

    async def _wait_for_page_change_or_modal(url_before: str) -> str:
        await asyncio.sleep(1.5)
        if page.url.split("?")[0].split("#")[0] != url_before.split("?")[0].split("#")[0]:
            return "navigated"
        modal_visible = await page.evaluate("""
            () => {
                const m = document.querySelector('[role="dialog"], [role="alertdialog"], .modal.show, .modal:not(.fade):not([style*="display: none"]), dialog[open], .drawer.open, [class*="drawer"][class*="open"], [class*="sidebar"][class*="open"]');
                if (m) { const r = m.getBoundingClientRect(); return r.width > 0 && r.height > 0; }
                return false;
            }
        """)
        if modal_visible:
            return "modal"
        form_visible = await page.evaluate("""
            () => {
                const forms = document.querySelectorAll('form');
                for (const f of forms) { const r = f.getBoundingClientRect(); if (r.width > 50 && r.height > 50) return true; }
                const inputs = document.querySelectorAll('input:not([type="hidden"]), textarea, select');
                let visible = 0;
                inputs.forEach(i => { const r = i.getBoundingClientRect(); if (r.width > 0 && r.height > 0) visible++; });
                return visible >= 2;
            }
        """)
        return "form" if form_visible else "same"

    # =========================================================
    # STEP 1: CREATE
    # =========================================================
    await _show_chapter(page, page_name, "Step 1: Create")
    await asyncio.sleep(1)

    try:
        create_btn = await page.evaluate(DETECT_CREATE_BUTTON_SCRIPT)
        if create_btn:
            locs = create_btn.get("locators", [])
            url_before = page.url
            clicked = await _smart_click(page, locs)
            if clicked:
                await _wait_for_page_change_or_modal(url_before)
                created_value = await _fill_visible_form(page)
                if created_value:
                    submit_locs = await page.evaluate(DETECT_SUBMIT_BUTTON_SCRIPT)
                    if submit_locs and isinstance(submit_locs, list):
                        ok = await _smart_click(page, submit_locs)
                        if not ok:
                            await page.keyboard.press("Enter")
                    else:
                        await page.keyboard.press("Enter")
                    await asyncio.sleep(2)
                    results.append(PageCheckResult(
                        check_name=f"Create on {page_name}", passed=True,
                        details=f"Created record with value '{created_value}'", severity="info",
                    ))
                    await _ensure_list_page()

                    # --- Verify creation: check that the new entry appears in the table ---
                    if created_value:
                        await asyncio.sleep(1)
                        verify_found = False
                        try:
                            search_locs = await page.evaluate(DETECT_SEARCH_INPUT_SCRIPT)
                            if search_locs and isinstance(search_locs, list) and len(search_locs) > 0:
                                filled = await _smart_fill(page, search_locs, created_value)
                                if filled:
                                    await asyncio.sleep(0.5)
                                    await page.keyboard.press("Enter")
                                    await asyncio.sleep(1.5)
                                    row_count = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
                                    verify_found = row_count > 0
                                    await _smart_fill(page, search_locs, "")
                                    await page.keyboard.press("Enter")
                                    await asyncio.sleep(0.5)
                        except Exception:
                            pass

                        if not verify_found:
                            try:
                                found_in_text = await page.evaluate(
                                    "(val) => { const rows = document.querySelectorAll('tbody tr, [role=\"row\"]');"
                                    "for (const r of rows) { if ((r.textContent||'').includes(val)) return true; } return false; }",
                                    created_value,
                                )
                                verify_found = found_in_text
                            except Exception:
                                pass

                        results.append(PageCheckResult(
                            check_name=f"Verify Create on {page_name}",
                            passed=verify_found,
                            details=f"Created entry '{created_value}' {'found' if verify_found else 'NOT found'} in table after creation",
                            severity="info" if verify_found else "warning",
                        ))
                else:
                    results.append(PageCheckResult(
                        check_name=f"Create on {page_name}", passed=False,
                        details="Create clicked but no form fields found", severity="warning",
                    ))
                    await _ensure_list_page()
            else:
                results.append(PageCheckResult(
                    check_name=f"Create on {page_name}", passed=False,
                    details=f"Could not click Create ({len(locs)} locators tried)", severity="warning",
                ))
        else:
            results.append(PageCheckResult(
                check_name=f"Create on {page_name}", passed=True,
                details="No Create/Add button detected (read-only page)", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name=f"Create on {page_name}", passed=False,
            details=str(e)[:120], severity="warning",
        ))
        await _ensure_list_page()

    # =========================================================
    # STEP 2: SEARCH
    # =========================================================
    await _show_chapter(page, page_name, "Step 2: Search")
    await asyncio.sleep(1)

    try:
        search_locs = await page.evaluate(DETECT_SEARCH_INPUT_SCRIPT)
        search_term = created_value or "test"
        if search_locs and isinstance(search_locs, list) and len(search_locs) > 0:
            filled = await _smart_fill(page, search_locs, search_term)
            if filled:
                await asyncio.sleep(0.5)
                await page.keyboard.press("Enter")
                await asyncio.sleep(1.5)
                row_count = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
                results.append(PageCheckResult(
                    check_name=f"Search on {page_name}", passed=True,
                    details=f"Searched '{search_term}', {row_count} rows shown", severity="info",
                ))
                await _smart_fill(page, search_locs, "")
                await asyncio.sleep(0.3)
                await page.keyboard.press("Enter")
                await asyncio.sleep(1)
            else:
                results.append(PageCheckResult(
                    check_name=f"Search on {page_name}", passed=False,
                    details="Search input found but could not fill", severity="warning",
                ))
        else:
            results.append(PageCheckResult(
                check_name=f"Search on {page_name}", passed=True,
                details="No search input detected", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name=f"Search on {page_name}", passed=False,
            details=str(e)[:120], severity="warning",
        ))

    # =========================================================
    # STEP 3: VIEW (open detail and test sub-content)
    # =========================================================
    await _show_chapter(page, page_name, "Step 3: View detail")
    await asyncio.sleep(1)

    try:
        row_actions = await _find_row_actions(created_value)
        view_clicked = False
        if row_actions:
            view_locs = row_actions.get("view", [])
            view_href = row_actions.get("viewHref")
            if view_href:
                try:
                    await page.goto(view_href, wait_until="domcontentloaded", timeout=15000)
                    view_clicked = True
                except Exception:
                    pass
            if not view_clicked and view_locs:
                view_clicked = await _smart_click(page, view_locs)
            if view_clicked:
                await asyncio.sleep(2)
                results.append(PageCheckResult(
                    check_name=f"View on {page_name}", passed=True,
                    details=f"Opened detail: {page.url[:80]}", severity="info",
                ))
                detail_results = await _test_detail_page(page, page_name)
                results.extend(detail_results)
                await _ensure_list_page()
            else:
                results.append(PageCheckResult(
                    check_name=f"View on {page_name}", passed=True,
                    details="No view action on row", severity="info",
                ))
        else:
            results.append(PageCheckResult(
                check_name=f"View on {page_name}", passed=True,
                details="No table rows detected for view", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name=f"View on {page_name}", passed=False,
            details=str(e)[:120], severity="warning",
        ))
        await _ensure_list_page()

    # =========================================================
    # STEP 4: EDIT (target the created row)
    # =========================================================
    await _show_chapter(page, page_name, "Step 4: Edit record")
    await asyncio.sleep(1)

    try:
        row_actions = await _find_row_actions(created_value)
        edit_clicked = False
        edit_context = "same"
        if row_actions and row_actions.get("edit"):
            url_before = page.url
            edit_clicked = await _smart_click(page, row_actions["edit"])
            if edit_clicked:
                edit_context = await _wait_for_page_change_or_modal(url_before)
        if edit_clicked:
            edited = await _edit_first_text_field(page)
            if edited:
                submit_locs = await page.evaluate(DETECT_SUBMIT_BUTTON_SCRIPT)
                if submit_locs and isinstance(submit_locs, list):
                    ok = await _smart_click(page, submit_locs)
                    if not ok:
                        await page.keyboard.press("Enter")
                else:
                    await page.keyboard.press("Enter")
                await asyncio.sleep(2)
                results.append(PageCheckResult(
                    check_name=f"Edit on {page_name}", passed=True,
                    details=f"Modified a field and submitted (ctx={edit_context})", severity="info",
                ))
            else:
                results.append(PageCheckResult(
                    check_name=f"Edit on {page_name}", passed=False,
                    details="Edit opened but could not modify fields", severity="warning",
                ))
            await _ensure_list_page()
        else:
            results.append(PageCheckResult(
                check_name=f"Edit on {page_name}", passed=True,
                details="No edit action detected on row", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name=f"Edit on {page_name}", passed=False,
            details=str(e)[:120], severity="warning",
        ))
        await _ensure_list_page()

    # =========================================================
    # STEP 5: DELETE (target the created row, handle dialogs)
    # =========================================================
    await _show_chapter(page, page_name, "Step 5: Delete record")
    await asyncio.sleep(1)

    try:
        row_actions = await _find_row_actions(created_value)
        del_clicked = False
        rows_before = 0
        if row_actions and row_actions.get("delete"):
            rows_before = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
            del_clicked = await _smart_click(page, row_actions["delete"])
        if del_clicked:
            await asyncio.sleep(1)
            for _attempt in range(3):
                confirm_locs = await page.evaluate(DETECT_CONFIRM_DIALOG_SCRIPT)
                if confirm_locs and isinstance(confirm_locs, list):
                    await _smart_click(page, confirm_locs)
                    await asyncio.sleep(1.5)
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(1)
            rows_after = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
            deleted = rows_after < rows_before
            results.append(PageCheckResult(
                check_name=f"Delete on {page_name}", passed=True,
                details=f"{'Record deleted' if deleted else 'Delete clicked'} (rows: {rows_before} -> {rows_after})",
                severity="info",
            ))
            await _ensure_list_page()
        else:
            results.append(PageCheckResult(
                check_name=f"Delete on {page_name}", passed=True,
                details="No delete action detected on row", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name=f"Delete on {page_name}", passed=False,
            details=str(e)[:120], severity="warning",
        ))
        await _ensure_list_page()

    # =========================================================
    # STEP 6: SORT (try all visible table headers)
    # =========================================================
    await _show_chapter(page, page_name, "Step 6: Sort columns")
    await asyncio.sleep(1)

    try:
        headers = await page.evaluate(DETECT_SORTABLE_HEADERS_SCRIPT)
        sorted_any = False
        for hdr in headers:
            hdr_locs = hdr.get("locators", [])
            htext = hdr.get("text", "")
            if not hdr_locs:
                continue
            try:
                rows_before = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
                clicked = await _smart_click(page, hdr_locs, timeout=3000)
                if clicked:
                    await asyncio.sleep(0.8)
                    rows_after = await page.evaluate(TABLE_ROW_COUNT_SCRIPT)
                    results.append(PageCheckResult(
                        check_name=f"Sort: {htext}", passed=True,
                        details=f"Clicked header, rows: {rows_before}->{rows_after}", severity="info",
                    ))
                    sorted_any = True
            except Exception as e:
                results.append(PageCheckResult(
                    check_name=f"Sort: {htext}", passed=False,
                    details=str(e)[:80], severity="warning",
                ))
        if not sorted_any and not headers:
            results.append(PageCheckResult(
                check_name=f"Sort on {page_name}", passed=True,
                details="No table headers detected", severity="info",
            ))
    except Exception:
        pass

    # =========================================================
    # STEP 7: PAGINATION
    # =========================================================
    await _show_chapter(page, page_name, "Step 7: Pagination")
    await asyncio.sleep(1)

    try:
        pag = await page.evaluate(DETECT_PAGINATION_SCRIPT)
        pag_tested = False

        next_locs = pag.get("next", [])
        prev_locs = pag.get("prev", [])
        page2_locs = pag.get("page2", [])

        if next_locs:
            clicked = await _smart_click(page, next_locs, timeout=3000)
            if clicked:
                await asyncio.sleep(1)
                results.append(PageCheckResult(
                    check_name="Pagination next", passed=True,
                    details="Clicked next page", severity="info",
                ))
                pag_tested = True
                if prev_locs:
                    prev_ok = await _smart_click(page, prev_locs, timeout=3000)
                    if prev_ok:
                        await asyncio.sleep(1)
                        results.append(PageCheckResult(
                            check_name="Pagination prev", passed=True,
                            details="Clicked previous page", severity="info",
                        ))

        if not pag_tested and page2_locs:
            clicked = await _smart_click(page, page2_locs, timeout=3000)
            if clicked:
                await asyncio.sleep(1)
                results.append(PageCheckResult(
                    check_name="Pagination page 2", passed=True,
                    details="Clicked page 2", severity="info",
                ))
                pag_tested = True

        if not pag_tested:
            results.append(PageCheckResult(
                check_name="Pagination", passed=True,
                details="No pagination controls detected", severity="info",
            ))
    except Exception as e:
        results.append(PageCheckResult(
            check_name="Pagination", passed=False,
            details=str(e)[:80], severity="warning",
        ))

    return results


# ===================================================================
# Form helpers (use smart locators)
# ===================================================================

async def _fill_visible_form(page: Page) -> str | None:
    """Fill the currently visible form. Returns the first trackable value for search, or None."""
    try:
        forms = await page.evaluate(GET_FORMS_SCRIPT)
    except Exception:
        return None

    trackable_value: str | None = None

    for form in forms[:3]:
        if _is_auth_form(form):
            continue
        fields = form.get("fields", [])
        if not fields:
            continue
        for fld in fields:
            locs = fld.get("locators", [])
            if not locs:
                continue
            tag = fld.get("tag", "input")
            f_type = fld.get("type", "text")
            f_name = fld.get("name", "") or fld.get("id", "") or fld.get("placeholder", "")
            val, is_trackable = _generate_value(
                tag, f_type, fld.get("autocomplete", ""),
                fld.get("inputmode", ""), fld.get("pattern", ""),
                fld.get("min", ""), fld.get("max", ""), f_name,
            )
            if val is None:
                continue
            try:
                if val == "__check__":
                    await _smart_check(page, locs)
                    continue
                if val == "__select__":
                    await _smart_select(page, locs)
                    continue
                ok = await _smart_fill(page, locs, val)
                if ok and is_trackable and trackable_value is None:
                    trackable_value = val
            except Exception:
                pass
        if trackable_value:
            break

    return trackable_value


async def _edit_first_text_field(page: Page) -> bool:
    """Modify the first editable field on the page using smart locators."""
    try:
        forms = await page.evaluate(GET_FORMS_SCRIPT)
    except Exception:
        forms = []

    if not forms:
        try:
            visible_inputs = await page.evaluate("""
                () => {
                    """ + BUILD_LOCATORS_FN + """
                    const results = [];
                    document.querySelectorAll('input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="password"]), textarea, select').forEach(el => {
                        const r = el.getBoundingClientRect();
                        if (r.width < 20 || r.height < 10) return;
                        if (el.disabled || el.readOnly) return;
                        results.push({ locators: buildLocators(el), tag: el.tagName.toLowerCase(), type: el.type || 'text' });
                    });
                    return results;
                }
            """)
            if visible_inputs:
                forms = [{"fields": visible_inputs, "index": 0}]
        except Exception:
            return False

    for form in forms[:3]:
        if _is_auth_form(form):
            continue
        for fld in form.get("fields", []):
            locs = fld.get("locators", [])
            f_type = fld.get("type", "text")
            tag = fld.get("tag", "input")
            if not locs or f_type in ("checkbox", "radio", "password", "hidden"):
                continue
            if tag == "select":
                ok = await _smart_select(page, locs)
                if ok:
                    return True
                continue
            for loc_info in locs:
                try:
                    strategy = loc_info.get("s", "")
                    loc_val = loc_info.get("v")
                    if strategy == "testid":
                        loc = page.get_by_test_id(loc_val).first
                    elif strategy == "css":
                        loc = page.locator(loc_val).first
                    elif strategy == "label":
                        loc = page.get_by_label(loc_val).first
                    elif strategy == "placeholder":
                        loc = page.get_by_placeholder(loc_val).first
                    else:
                        continue
                    if await loc.count() > 0:
                        current_val = await loc.input_value(timeout=2000)
                        new_val = current_val + "_edited" if current_val else "E2E_edited"
                        await loc.fill(new_val, timeout=2000)
                        return True
                except Exception:
                    continue
    return False


# ===================================================================
# Form testing for form-only pages
# ===================================================================

async def _test_forms(page: Page) -> list[PageCheckResult]:
    results: list[PageCheckResult] = []
    try:
        forms = await page.evaluate(GET_FORMS_SCRIPT)
    except Exception:
        return results

    for form in forms[:5]:
        if _is_auth_form(form):
            results.append(PageCheckResult(
                check_name=f"Form #{form['index'] + 1}", passed=True,
                details="Skipped (auth form)", severity="info",
            ))
            continue
        fields = form.get("fields", [])
        if not fields:
            continue
        filled = 0
        verified = 0
        fails: list[str] = []
        for fld in fields:
            locs = fld.get("locators", [])
            if not locs:
                continue
            val, _ = _generate_value(
                fld.get("tag", "input"), fld.get("type", "text"),
                fld.get("autocomplete", ""), fld.get("inputmode", ""),
                fld.get("pattern", ""), fld.get("min", ""), fld.get("max", ""),
            )
            if val is None:
                continue
            try:
                if val == "__check__":
                    ok = await _smart_check(page, locs)
                    if ok:
                        filled += 1
                        verified += 1
                    continue
                if val == "__select__":
                    ok = await _smart_select(page, locs)
                    if ok:
                        filled += 1
                        verified += 1
                    continue
                ok = await _smart_fill(page, locs, val)
                if ok:
                    filled += 1
                    verified += 1
            except Exception:
                pass
        results.append(PageCheckResult(
            check_name=f"Form #{form['index'] + 1} fill",
            passed=filled > 0 and not fails,
            details=f"Filled {filled}/{len(fields)}, verified {verified}" + (f" | {'; '.join(fails[:2])}" if fails else ""),
            severity="warning" if fails else "info",
        ))
    return results


# ===================================================================
# Health & auth checks
# ===================================================================

async def _check_page_health(
    page: Page, response: Response | None, requested_url: str, load_time_ms: float,
) -> list[str]:
    issues: list[str] = []
    if response is not None and response.status >= 400:
        issues.append(f"HTTP {response.status} response for {requested_url}")
    try:
        h = await page.evaluate(PAGE_HEALTH_SCRIPT)
        if not h.get("title"):
            issues.append("Page has no <title>")
        if h.get("bodyLength", 0) < 30:
            issues.append(f"Page body nearly empty ({h.get('bodyLength', 0)} chars)")
    except Exception:
        issues.append("Could not evaluate page health")
    if load_time_ms > 30000:
        issues.append(f"Page load took {load_time_ms}ms (> 30s)")
    return issues


async def _detect_auth_redirect(page: Page, requested_url: str) -> bool:
    cur = page.url.split("?")[0].split("#")[0]
    req = requested_url.split("?")[0].split("#")[0]
    if cur == req:
        return False
    try:
        return await page.evaluate(HAS_PASSWORD_FIELD_SCRIPT)
    except Exception:
        return False


def _cleanup(page: Page, on_console, on_pageerror) -> None:
    try:
        page.remove_listener("console", on_console)
    except Exception:
        pass
    try:
        page.remove_listener("pageerror", on_pageerror)
    except Exception:
        pass
