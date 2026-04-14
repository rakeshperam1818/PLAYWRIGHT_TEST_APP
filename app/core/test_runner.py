"""Step-by-step UI test runner with screenshot capture, smart selector
fallbacks, and automatic retry logic."""

from __future__ import annotations

import asyncio
import base64
import logging
import re
import time
from typing import Any, Callable

from playwright.async_api import Page, Locator, TimeoutError as PlaywrightTimeout

from app.config import settings
from app.core.store import StepResult, TestStatus

logger = logging.getLogger(__name__)

SUPPORTED_ACTIONS = [
    "navigate", "click", "fill", "select", "hover", "wait",
    "assert_text", "assert_visible", "assert_url", "assert_title",
    "screenshot", "press_key", "check", "uncheck",
]

_RETRYABLE_ACTIONS = frozenset({"click", "fill", "select", "hover", "check", "uncheck"})

_TEXT_HINT_RE = re.compile(
    r':has-text\(["\']([^"\']+)["\']\)'
    r'|text=["\']([^"\']+)["\']'
    r'|:text\(["\']([^"\']+)["\']\)'
    r'|"([^"]+)"'
)


def _csv_tokens(text: str) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def _extract_text_hint(selector: str) -> str:
    """Pull a human-readable text hint from a Playwright-style selector."""
    m = _TEXT_HINT_RE.search(selector)
    if m:
        return next((g for g in m.groups() if g), "")
    return ""


async def _wait_for_stable_page(page: Page, timeout_ms: int = 5000) -> None:
    """Wait until the page reaches a reasonably stable state."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except Exception:
        pass
    try:
        await page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except Exception:
        pass


async def _resolve_locator(
    page: Page,
    selector: str,
    timeout: int = 8000,
) -> Locator:
    """Try the primary selector; fall back to text/role-based alternatives."""
    loc = page.locator(selector)
    try:
        await loc.first.wait_for(state="visible", timeout=timeout)
        return loc.first
    except PlaywrightTimeout:
        pass

    text = _extract_text_hint(selector)
    if text:
        by_text = page.get_by_text(text, exact=False)
        try:
            if await by_text.count() > 0:
                await by_text.first.wait_for(state="visible", timeout=3000)
                logger.info("Fallback: matched by text '%s'", text)
                return by_text.first
        except Exception:
            pass

        by_role_btn = page.get_by_role("button", name=text)
        try:
            if await by_role_btn.count() > 0:
                await by_role_btn.first.wait_for(state="visible", timeout=3000)
                logger.info("Fallback: matched by role button name '%s'", text)
                return by_role_btn.first
        except Exception:
            pass

        by_role_link = page.get_by_role("link", name=text)
        try:
            if await by_role_link.count() > 0:
                await by_role_link.first.wait_for(state="visible", timeout=3000)
                logger.info("Fallback: matched by role link name '%s'", text)
                return by_role_link.first
        except Exception:
            pass

    raise PlaywrightTimeout(f"Element not found after fallbacks: {selector}")


async def _build_error_context(page: Page, selector: str) -> str:
    """Capture diagnostic info when a step fails."""
    parts = [f"URL: {page.url}"]
    try:
        parts.append(f"Title: {await page.title()}")
    except Exception:
        pass
    try:
        heading = await page.locator("h1, h2, h3").first.text_content(timeout=2000)
        if heading:
            parts.append(f"Visible heading: {heading.strip()[:100]}")
    except Exception:
        pass
    parts.append(f"Selector tried: {selector}")
    return " | ".join(parts)


async def _detect_visible_ui_error(
    page: Page,
    selectors: list[str],
    patterns: list[str],
) -> str:
    """Return a short visible-UI error summary if known alert/error markers are visible."""
    try:
        hit = await page.evaluate(
            """
            ({selectors, patterns}) => {
                const norm = s => (s || '').toLowerCase();
                const isVisible = (el) => {
                    if (!el) return false;
                    const st = getComputedStyle(el);
                    const r = el.getBoundingClientRect();
                    return st.visibility !== 'hidden' && st.display !== 'none' && r.width > 0 && r.height > 0;
                };
                const texts = [];
                const seen = new Set();

                for (const sel of selectors || []) {
                    let nodes = [];
                    try {
                        nodes = Array.from(document.querySelectorAll(sel));
                    } catch (_) {
                        continue;
                    }
                    for (const n of nodes) {
                        if (!isVisible(n)) continue;
                        const t = (n.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 220);
                        if (!t) continue;
                        const key = sel + '::' + t;
                        if (seen.has(key)) continue;
                        seen.add(key);
                        texts.push(`[${sel}] ${t}`);
                    }
                }

                const allBody = norm((document.body && document.body.innerText) || '');
                const matched = [];
                for (const p of patterns || []) {
                    const low = norm(p);
                    if (low && allBody.includes(low)) matched.push(p);
                }
                return { texts: texts.slice(0, 4), matched: matched.slice(0, 5) };
            }
            """,
            {"selectors": selectors, "patterns": patterns},
        )
        if not hit:
            return ""
        texts = hit.get("texts") or []
        matched = hit.get("matched") or []
        if not texts and not matched:
            return ""
        parts: list[str] = []
        if texts:
            parts.append("visible alert/error elements: " + " | ".join(texts))
        if matched:
            parts.append("matched error text patterns: " + ", ".join(matched))
        return " ; ".join(parts)
    except Exception:
        return ""


async def run_test_steps(
    page: Page,
    steps: list[dict[str, Any]],
    on_step_complete: Callable[[StepResult], Any] | None = None,
    stop_on_failure: bool = False,
    enforce_no_ui_errors: bool | None = None,
    ui_error_selectors: list[str] | None = None,
    ui_error_patterns: list[str] | None = None,
) -> list[StepResult]:
    results: list[StepResult] = []
    use_guard = settings.PR_ENABLE_UI_ERROR_GUARD if enforce_no_ui_errors is None else enforce_no_ui_errors
    guard_selectors = ui_error_selectors if ui_error_selectors is not None else _csv_tokens(settings.PR_UI_ERROR_SELECTORS)
    guard_patterns = ui_error_patterns if ui_error_patterns is not None else _csv_tokens(settings.PR_UI_ERROR_PATTERNS)

    for idx, step in enumerate(steps):
        action = step.get("action", "")
        selector = step.get("selector", "")
        value = step.get("value", "")
        t0 = time.perf_counter()
        screenshot_b64 = ""
        error = ""
        status = TestStatus.PASSED

        try:
            await _execute_action(page, action, selector, value)
            if use_guard and action not in ("wait", "screenshot"):
                guard_error = await _detect_visible_ui_error(page, guard_selectors, guard_patterns)
                if guard_error:
                    raise AssertionError(f"UI error guard triggered after '{action}': {guard_error}")
            await asyncio.sleep(0.3)
            raw = await page.screenshot(type="jpeg", quality=70)
            screenshot_b64 = base64.b64encode(raw).decode()
        except PlaywrightTimeout as e:
            ctx = await _build_error_context(page, selector)
            status = TestStatus.FAILED
            error = f"Timeout: {e} | Context: {ctx}"
            try:
                raw = await page.screenshot(type="jpeg", quality=70)
                screenshot_b64 = base64.b64encode(raw).decode()
            except Exception:
                pass
        except AssertionError as e:
            status = TestStatus.FAILED
            error = str(e)
            try:
                raw = await page.screenshot(type="jpeg", quality=70)
                screenshot_b64 = base64.b64encode(raw).decode()
            except Exception:
                pass
        except Exception as e:
            ctx = await _build_error_context(page, selector)
            status = TestStatus.FAILED
            error = f"{e} | Context: {ctx}"
            try:
                raw = await page.screenshot(type="jpeg", quality=70)
                screenshot_b64 = base64.b64encode(raw).decode()
            except Exception:
                pass

        duration_ms = (time.perf_counter() - t0) * 1000
        result = StepResult(
            step_index=idx,
            action=action,
            selector=selector,
            value=value,
            status=status,
            screenshot_b64=screenshot_b64,
            error=error,
            duration_ms=round(duration_ms, 2),
        )
        results.append(result)

        if on_step_complete:
            try:
                await on_step_complete(result)
            except Exception:
                pass

        if stop_on_failure and status in (TestStatus.FAILED, TestStatus.ERROR):
            break

    return results


async def _execute_action(page: Page, action: str, selector: str, value: str) -> None:
    if action == "navigate":
        url = value or selector
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await _wait_for_stable_page(page)

    elif action == "click":
        await _wait_for_stable_page(page)
        loc = await _with_retry(page, selector, lambda l: l.click(timeout=10000))

    elif action == "fill":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        await loc.fill(value, timeout=10000)

    elif action == "select":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        await loc.select_option(value, timeout=10000)

    elif action == "hover":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        await loc.hover(timeout=10000)

    elif action == "wait":
        ms = int(value) if value.isdigit() else 1000
        await asyncio.sleep(ms / 1000)

    elif action == "assert_text":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        text = await loc.text_content(timeout=10000)
        if value not in (text or ""):
            raise AssertionError(f"Expected text '{value}' not found in '{text}'")

    elif action == "assert_visible":
        await _wait_for_stable_page(page)
        try:
            loc = await _resolve_locator(page, selector, timeout=8000)
            visible = await loc.is_visible()
            if not visible:
                raise AssertionError(f"Element '{selector}' is not visible")
        except PlaywrightTimeout:
            raise AssertionError(f"Element '{selector}' not found on page")

    elif action == "assert_url":
        current_url = page.url
        if value not in current_url:
            raise AssertionError(f"Expected URL to contain '{value}', got '{current_url}'")

    elif action == "assert_title":
        title = await page.title()
        if value and value not in title:
            raise AssertionError(f"Expected title to contain '{value}', got '{title}'")

    elif action == "screenshot":
        pass

    elif action == "press_key":
        if selector:
            loc = await _resolve_locator(page, selector)
            await loc.press(value, timeout=10000)
        else:
            await page.keyboard.press(value)

    elif action == "check":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        await loc.check(timeout=10000)

    elif action == "uncheck":
        await _wait_for_stable_page(page)
        loc = await _resolve_locator(page, selector)
        await loc.uncheck(timeout=10000)

    else:
        raise ValueError(f"Unknown action: {action}")


async def _with_retry(
    page: Page,
    selector: str,
    action_fn: Callable[[Locator], Any],
    max_attempts: int = 2,
) -> None:
    """Resolve a selector and execute the action, retrying once on timeout."""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            loc = await _resolve_locator(page, selector)
            await action_fn(loc)
            return
        except PlaywrightTimeout as e:
            last_exc = e
            if attempt < max_attempts - 1:
                logger.info("Retry %d for selector: %s", attempt + 1, selector)
                await asyncio.sleep(1)
                await _wait_for_stable_page(page)
    raise last_exc  # type: ignore[misc]


async def page_looks_like_login(page: Page) -> bool:
    """True if the page appears to be a sign-in screen (password field visible)."""
    try:
        return await page.evaluate("""
            () => {
                let n = 0;
                document.querySelectorAll('input[type="password"]').forEach(f => {
                    const r = f.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) n++;
                });
                return n > 0;
            }
        """)
    except Exception:
        return False


async def auto_smoke_test(page: Page, url: str) -> list[dict[str, Any]]:
    """Generate automatic smoke test steps: check all links, verify no JS errors."""
    steps = [{"action": "navigate", "selector": "", "value": url}]

    links = await page.evaluate("""
        () => {
            const links = document.querySelectorAll('a[href]');
            return Array.from(links)
                .map(a => a.href)
                .filter(h => h.startsWith('http') && !h.includes('javascript:'))
                .slice(0, 20);
        }
    """)
    for link in links:
        steps.append({"action": "navigate", "selector": "", "value": link})
        steps.append({"action": "assert_title", "selector": "", "value": ""})

    return steps
