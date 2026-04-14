"""Scan live application pages to collect real DOM selectors for test generation."""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Page

from app.core.selector_detector import detect_selectors

logger = logging.getLogger(__name__)


def join_target_url(base_url: str, route: str) -> str:
    """Join base URL with a route path without double slashes or missing slashes."""
    base = base_url.strip().rstrip("/")
    clean = route.strip().replace("{id}", "1").replace("{pk}", "1")
    if not clean:
        return base + "/"
    if clean.startswith(("http://", "https://")):
        return clean
    if not clean.startswith("/"):
        clean = "/" + clean
    return base + clean


async def _read_heading_signature(page: Page) -> str:
    """Best-effort heading or breadcrumb signature for route-health diagnostics."""
    try:
        return await page.evaluate("""
            () => {
                const heading = document.querySelector('h1, h2, [role="heading"]');
                const crumb = document.querySelector('[aria-label*="breadcrumb" i], .breadcrumb');
                const h = heading ? (heading.textContent || '').trim() : '';
                const b = crumb ? (crumb.textContent || '').trim().replace(/\\s+/g, ' ') : '';
                return [h, b].filter(Boolean).join(' | ').slice(0, 180);
            }
        """)
    except Exception:
        return ""


async def _page_looks_like_login(page: Page) -> bool:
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


def _classify_route(http_status: int | None, login_like: bool, had_scan_error: bool) -> str:
    if had_scan_error:
        return "scan_failed"
    if http_status is None:
        return "unknown"
    if http_status >= 500:
        return "server_error"
    if http_status >= 400:
        return "not_found" if http_status == 404 else "client_error"
    if login_like:
        return "auth_required"
    return "reachable"


async def scan_pages_for_test(
    page: Page,
    base_url: str,
    routes: list[str],
) -> tuple[dict[str, list[dict[str, Any]]], list[str], list[dict[str, Any]]]:
    """Navigate to each route, capture selectors, and return route-health metadata.

    Returns:
        - results dict: route -> list of compact selector entries
        - warnings list: scan/session warnings
        - route_health list: route diagnostics/classification used for hard gates
    """
    results: dict[str, list[dict[str, Any]]] = {}
    warnings: list[str] = []
    route_health: list[dict[str, Any]] = []

    for route in routes:
        url = join_target_url(base_url, route)
        logger.info("Scanning page: %s", url)
        route_warns: list[str] = []
        http_status: int | None = None
        login_like = False
        heading_signature = ""
        had_scan_error = False

        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            http_status = response.status if response else None
            if http_status and http_status >= 400:
                route_warns.append(f"{url}: HTTP {http_status}")
            try:
                await page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass

            login_like = await _page_looks_like_login(page)
            if login_like:
                route_warns.append(
                    f"{url}: appears to be a login page (password field visible). "
                    "Sign in with OTP before running tests."
                )

            heading_signature = await _read_heading_signature(page)
            elements = await detect_selectors(page)
            visible = [el for el in elements if el.is_visible]

            compact: list[dict[str, Any]] = []
            max_conf = 0.0
            high_conf = 0
            for el in visible[:200]:
                conf = float(el.selector_confidence or 0.0)
                max_conf = max(max_conf, conf)
                if conf >= 0.75:
                    high_conf += 1
                compact.append({
                    "tag": el.tag,
                    "text": el.text[:80],
                    "css": el.css_selector,
                    "type": el.attributes.get("type", ""),
                    "role": el.attributes.get("role", ""),
                    "placeholder": el.attributes.get("placeholder", ""),
                    "name": el.attributes.get("name", ""),
                    "href": el.attributes.get("href", ""),
                    "selector_confidence": round(conf, 3),
                    "selector_quality": el.selector_quality,
                    "selector_candidates": (el.selector_candidates or [])[:4],
                })
            results[route] = compact

            classification = _classify_route(http_status, login_like, had_scan_error)
            route_health.append({
                "route": route,
                "url": url,
                "http_status": http_status,
                "classification": classification,
                "login_like": login_like,
                "element_count": len(compact),
                "high_confidence_count": high_conf,
                "max_selector_confidence": round(max_conf, 3),
                "heading_signature": heading_signature,
                "warnings": route_warns,
            })
            logger.info(
                "Scanned %s: class=%s elements=%d high_conf=%d",
                url, classification, len(compact), high_conf
            )
        except Exception as exc:
            had_scan_error = True
            logger.warning("Failed to scan %s: %s", url, exc)
            msg = f"{url}: scan failed ({str(exc)[:120]})"
            route_warns.append(msg)
            results[route] = []
            route_health.append({
                "route": route,
                "url": url,
                "http_status": http_status,
                "classification": _classify_route(http_status, login_like, had_scan_error),
                "login_like": login_like,
                "element_count": 0,
                "high_confidence_count": 0,
                "max_selector_confidence": 0.0,
                "heading_signature": heading_signature,
                "warnings": route_warns,
            })

        warnings.extend(route_warns)

    return results, warnings, route_health


def format_selectors_for_prompt(
    scan_results: dict[str, list[dict[str, Any]]],
    base_url: str,
    route_health: list[dict[str, Any]] | None = None,
) -> str:
    """Format scanned selectors and route-health context into LLM prompt text."""
    sections: list[str] = []
    health_by_route = {h.get("route", ""): h for h in (route_health or [])}

    for route, elements in scan_results.items():
        url = join_target_url(base_url, route)
        health = health_by_route.get(route, {})
        classification = health.get("classification", "unknown")
        status = health.get("http_status")
        heading = health.get("heading_signature", "")
        lines = [f"## Page: {url} (route: {route})"]
        lines.append(
            f"  Route health: classification={classification}"
            + (f", http_status={status}" if status is not None else "")
            + (f', heading="{heading}"' if heading else "")
        )

        if not elements:
            lines.append("  (no elements detected — page may require auth)")
        else:
            lines.append(f"  {len(elements)} interactive elements found:")
            for el in elements:
                parts = [f"<{el['tag']}>"]
                if el.get("text"):
                    parts.append(f'text="{el["text"]}"')
                if el.get("type"):
                    parts.append(f'type="{el["type"]}"')
                if el.get("role"):
                    parts.append(f'role="{el["role"]}"')
                if el.get("placeholder"):
                    parts.append(f'placeholder="{el["placeholder"]}"')
                if el.get("name"):
                    parts.append(f'name="{el["name"]}"')
                parts.append(f'css="{el["css"]}"')
                parts.append(f'confidence={el.get("selector_confidence", 0)}')
                cands = el.get("selector_candidates") or []
                if cands:
                    fallback = ", ".join(
                        f"{c.get('selector','')} (score={c.get('score','?')}, count={c.get('count','?')})"
                        for c in cands[:3]
                    )
                    parts.append(f"alts=[{fallback}]")
                lines.append("  - " + " | ".join(parts))
        sections.append("\n".join(lines))

    return "\n\n".join(sections)
