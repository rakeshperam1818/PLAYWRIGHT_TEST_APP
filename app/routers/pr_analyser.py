"""PR Test Analyser endpoints — analysis, test generation, and PR comments."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import asdict
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.config import settings
from app.core.github_client import GitHubClient
from app.core.pr_config_store import pr_config_store
from app.core.store import store, PRAnalysis, StepResult, TestStatus

PR_TEST_SESSION_ID = "pr-test"

log = logging.getLogger(__name__)

router = APIRouter(tags=["pr-analyser"])
templates = Jinja2Templates(directory="app/templates")

# Active WebSocket connections for analysis streaming
_ws_connections: dict[str, WebSocket] = {}


class AnalyseRequest(BaseModel):
    enterprise_id: str
    repo_owner: str
    repo_name: str
    pr_number: int


class GenerateTestsRequest(BaseModel):
    analysis_id: str
    target_url: str


class RunTestsRequest(BaseModel):
    analysis_id: str
    target_url: str
    prepare_only: bool = False


class PostCommentRequest(BaseModel):
    enterprise_id: str
    repo_owner: str
    repo_name: str
    pr_number: int
    comment_body: str


# ── Page ────────────────────────────────────────────────────────────────

@router.get("/pr-analyser")
async def pr_analyser_page(request: Request):
    return templates.TemplateResponse("pr_analyser.html", {"request": request})


# ── Enterprise / repo lookups (used by the analyser dropdowns) ──────────

@router.get("/api/v1/pr/enterprises")
async def list_enterprises():
    enterprises = await pr_config_store.list_enterprises()
    return {"enterprises": enterprises}


@router.get("/api/v1/pr/enterprises/{enterprise_id}/repos")
async def list_repos(enterprise_id: str):
    ent = await pr_config_store.get_enterprise(enterprise_id)
    if not ent:
        return {"repos": []}
    return {"repos": [{"id": r.id, "owner": r.owner, "name": r.name} for r in ent.repos]}


# ── Analysis ────────────────────────────────────────────────────────────

@router.post("/api/v1/pr/analyse")
async def analyse_pr(body: AnalyseRequest):
    """Fetch PR data from GitHub, run Bedrock analysis, return result."""
    from app.core.bedrock_client import analyse_pr as bedrock_analyse

    token = pr_config_store.get_token(body.enterprise_id)
    ent = await pr_config_store.get_enterprise(body.enterprise_id)
    if not token or not ent:
        return {"error": "Enterprise not found or token not configured"}

    gh = GitHubClient(token=token, base_url=ent.github_api_url)

    try:
        pr_data, pr_files, pr_commits = await asyncio.gather(
            gh.fetch_pr_details(body.repo_owner, body.repo_name, body.pr_number),
            gh.fetch_pr_files(body.repo_owner, body.repo_name, body.pr_number),
            gh.fetch_pr_commits(body.repo_owner, body.repo_name, body.pr_number),
        )
    except Exception as exc:
        return {"error": f"GitHub API error: {exc}"}

    base_branch = pr_data.get("base", {}).get("ref", "main")

    try:
        repo_tree = await gh.fetch_repo_tree(
            body.repo_owner, body.repo_name, base_branch
        )
    except Exception:
        repo_tree = []

    # Fetch full contents of changed files (up to 30 files, skip very large ones)
    file_contents: dict[str, str] = {}
    changed_paths = [f["filename"] for f in pr_files[:30]]
    for path in changed_paths:
        try:
            head_branch = pr_data.get("head", {}).get("ref", base_branch)
            content = await gh.fetch_file_content(
                body.repo_owner, body.repo_name, path, ref=head_branch
            )
            if len(content) < 50000:
                file_contents[path] = content
        except Exception:
            pass

    # Run Bedrock analysis and collect full response
    t0 = time.perf_counter()
    analysis_text = ""
    try:
        async for chunk in bedrock_analyse(pr_data, pr_files, repo_tree, file_contents):
            analysis_text += chunk
    except Exception as exc:
        return {"error": f"Bedrock analysis error: {exc}"}
    duration_s = round(time.perf_counter() - t0, 1)

    analysis = PRAnalysis(
        enterprise_id=body.enterprise_id,
        repo_owner=body.repo_owner,
        repo_name=body.repo_name,
        pr_number=body.pr_number,
        pr_title=pr_data.get("title", ""),
        pr_author=pr_data.get("user", {}).get("login", ""),
        base_branch=base_branch,
        head_branch=pr_data.get("head", {}).get("ref", ""),
        changed_files=[f["filename"] for f in pr_files],
        analysis_text=analysis_text,
        duration_s=duration_s,
    )
    await store.add_pr_analysis(analysis)

    return {
        "analysis_id": analysis.id,
        "analysis_text": analysis_text,
        "pr_title": analysis.pr_title,
        "pr_author": analysis.pr_author,
        "base_branch": analysis.base_branch,
        "head_branch": analysis.head_branch,
        "changed_files": analysis.changed_files,
        "duration_s": duration_s,
    }


# ── Streaming analysis via WebSocket ────────────────────────────────────

@router.websocket("/ws/pr-analysis/{session_id}")
async def ws_pr_analysis(websocket: WebSocket, session_id: str):
    await websocket.accept()
    _ws_connections[session_id] = websocket
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)

            if msg.get("action") == "analyse":
                await _run_streaming_analysis(websocket, msg)
    except WebSocketDisconnect:
        pass
    finally:
        _ws_connections.pop(session_id, None)


async def _run_streaming_analysis(ws: WebSocket, msg: dict[str, Any]) -> None:
    from app.core.bedrock_client import analyse_pr as bedrock_analyse

    enterprise_id = msg["enterprise_id"]
    repo_owner = msg["repo_owner"]
    repo_name = msg["repo_name"]
    pr_number = int(msg["pr_number"])

    token = pr_config_store.get_token(enterprise_id)
    ent = await pr_config_store.get_enterprise(enterprise_id)
    if not token or not ent:
        await ws.send_json({"type": "error", "message": "Enterprise/token not configured"})
        return

    gh = GitHubClient(token=token, base_url=ent.github_api_url)

    await ws.send_json({"type": "status", "message": "Fetching PR data from GitHub..."})

    try:
        pr_data, pr_files, pr_commits = await asyncio.gather(
            gh.fetch_pr_details(repo_owner, repo_name, pr_number),
            gh.fetch_pr_files(repo_owner, repo_name, pr_number),
            gh.fetch_pr_commits(repo_owner, repo_name, pr_number),
        )
    except Exception as exc:
        await ws.send_json({"type": "error", "message": f"GitHub API error: {exc}"})
        return

    base_branch = pr_data.get("base", {}).get("ref", "main")

    await ws.send_json({
        "type": "pr_info",
        "title": pr_data.get("title", ""),
        "author": pr_data.get("user", {}).get("login", ""),
        "base_branch": base_branch,
        "head_branch": pr_data.get("head", {}).get("ref", ""),
        "changed_files": [f["filename"] for f in pr_files],
        "file_count": len(pr_files),
    })

    await ws.send_json({"type": "status", "message": "Fetching repository tree..."})
    try:
        repo_tree = await gh.fetch_repo_tree(repo_owner, repo_name, base_branch)
    except Exception:
        repo_tree = []

    await ws.send_json({"type": "status", "message": "Fetching file contents..."})
    file_contents: dict[str, str] = {}
    head_branch = pr_data.get("head", {}).get("ref", base_branch)
    for f in pr_files[:30]:
        try:
            content = await gh.fetch_file_content(
                repo_owner, repo_name, f["filename"], ref=head_branch
            )
            if len(content) < 50000:
                file_contents[f["filename"]] = content
        except Exception:
            pass

    await ws.send_json({"type": "status", "message": "Running AI analysis with Bedrock..."})

    t0 = time.perf_counter()
    analysis_text = ""
    try:
        async for chunk in bedrock_analyse(pr_data, pr_files, repo_tree, file_contents):
            analysis_text += chunk
            await ws.send_json({"type": "chunk", "text": chunk})
    except Exception as exc:
        await ws.send_json({"type": "error", "message": f"Bedrock error: {exc}"})
        return

    duration_s = round(time.perf_counter() - t0, 1)

    analysis = PRAnalysis(
        enterprise_id=enterprise_id,
        repo_owner=repo_owner,
        repo_name=repo_name,
        pr_number=pr_number,
        pr_title=pr_data.get("title", ""),
        pr_author=pr_data.get("user", {}).get("login", ""),
        base_branch=base_branch,
        head_branch=pr_data.get("head", {}).get("ref", ""),
        changed_files=[f["filename"] for f in pr_files],
        analysis_text=analysis_text,
        duration_s=duration_s,
    )
    await store.add_pr_analysis(analysis)

    await ws.send_json({
        "type": "complete",
        "analysis_id": analysis.id,
        "duration_s": duration_s,
    })


# ── Step validation helpers ─────────────────────────────────────────────

_SELECTOR_ACTIONS = frozenset({
    "click", "fill", "hover", "check", "uncheck", "select",
    "assert_visible", "assert_text",
})

_NO_SELECTOR_ACTIONS = frozenset({
    "navigate", "wait", "screenshot", "assert_url",
})


def _looks_like_url(s: str) -> bool:
    """Return True if *s* parses as an absolute URL with an http(s) scheme."""
    if not s:
        return False
    parsed = urlparse(s)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _looks_like_relative_path(s: str) -> bool:
    """Return True if *s* starts with '/' but is not a CSS selector."""
    if not s or not s.startswith("/"):
        return False
    # CSS selectors never start with /word; XPath would but we don't use it
    # A bare path like /inventory won't contain selector-like chars at pos 0-1
    return not any(ch in s[:3] for ch in (".", "#", "[", ":"))


def _validate_and_fix_steps(
    steps: list[dict[str, Any]],
    target_url: str,
) -> list[dict[str, Any]]:
    """Dynamically detect and auto-correct common Bedrock mistakes.

    Uses urlparse for URL-vs-selector detection — no hardcoded selectors or
    domain names.
    """
    base = target_url.rstrip("/")
    fixed: list[dict[str, Any]] = []

    for step in steps:
        s = {
            "action": step.get("action", ""),
            "selector": step.get("selector", ""),
            "value": step.get("value", ""),
            "description": step.get("description", ""),
        }
        action = s["action"]
        selector = s["selector"]
        value = s["value"]

        # ── Rule 1: navigate with selector but no URL value ───────────
        if action == "navigate" and selector and not value:
            if _looks_like_url(selector):
                s["value"] = selector
                s["selector"] = ""
                log.info("Fix: moved URL from selector to value in navigate step")
            else:
                s["action"] = "click"
                log.info("Fix: converted navigate->click (selector was a DOM ref)")

        # ── Rule 2: navigate whose value is not a valid URL ───────────
        if s["action"] == "navigate" and s["value"]:
            if not _looks_like_url(s["value"]):
                if _looks_like_relative_path(s["value"]):
                    s["value"] = base + s["value"]
                    s["selector"] = ""
                    log.info("Fix: prepended base URL to relative path in navigate")
                else:
                    s["action"] = "click"
                    s["selector"] = s["value"]
                    s["value"] = ""
                    log.info("Fix: converted navigate->click (value was not a URL)")

        # ── Rule 3: selector-based actions with empty selector ────────
        if s["action"] in _SELECTOR_ACTIONS and not s["selector"]:
            if s["value"] and not _looks_like_url(s["value"]):
                s["selector"] = s["value"]
                s["value"] = "" if s["action"] not in ("fill", "assert_text") else s["value"]
                if s["action"] in ("fill", "assert_text"):
                    s["selector"] = s["value"]
                    s["value"] = ""
                log.info("Fix: swapped empty selector with value for %s", s["action"])

        # ── Rule 4: navigate must always have empty selector ──────────
        if s["action"] == "navigate":
            s["selector"] = ""

        # ── Rule 5: click/hover/check/uncheck must have empty value ───
        if s["action"] in ("click", "hover", "check", "uncheck"):
            if s["value"] and not s["selector"]:
                s["selector"] = s["value"]
                s["value"] = ""
            elif s["value"] and s["selector"]:
                s["value"] = ""

        # ── Rule 6: normalize navigate URLs (strip trailing slash) ────
        if s["action"] == "navigate" and s["value"]:
            s["value"] = s["value"].rstrip("/")

        fixed.append(s)

    return fixed


def _csv_tokens(text: str) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def _safe_json_loads(text: str, fallback: Any) -> Any:
    raw = (text or "").strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _normalize_route(route: str) -> str:
    r = (route or "").strip()
    if not r:
        return ""
    if r.startswith(("http://", "https://")):
        parsed = urlparse(r)
        r = parsed.path or "/"
    if not r.startswith("/"):
        r = "/" + r
    r = re.sub(r"/{2,}", "/", r)
    r = r.replace("{id}", "1").replace("{pk}", "1")
    if len(r) > 1 and r.endswith("/"):
        r = r[:-1]
    if re.search(r"\.\w{1,5}$", r):
        return ""
    return r


def _route_from_template_filename(path: str) -> str:
    """Best-effort route inference from changed template/python filenames."""
    clean = (path or "").replace("\\", "/").lower()
    name = clean.split("/")[-1]
    if "." in name:
        name = name.rsplit(".", 1)[0]
    if not name:
        return ""
    for suffix in (
        "_list", "_index", "_page", "_view", "_detail", "_details", "_template",
        "_form", "_modal", "_controller", "_service",
    ):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    tokens = [t for t in name.split("_") if t and t not in {"test", "spec"}]
    if not tokens:
        return ""
    # Keep up to first 3 tokens; this catches inventory_loan -> /inventory/loan.
    return "/" + "/".join(tokens[:3])


def _routes_from_changed_files(changed_files: list[str]) -> list[str]:
    found: list[str] = []
    for p in changed_files:
        route = _route_from_template_filename(p)
        nr = _normalize_route(route)
        if nr:
            found.append(nr)
    # preserve order + dedupe
    out: list[str] = []
    seen: set[str] = set()
    for r in found:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


def _collect_route_candidates(
    analysis_text: str,
    test_plan: dict[str, Any] | None,
    changed_files: list[str],
    target_url: str,
    extracted_routes: list[str],
) -> list[str]:
    """Build canonical route candidates from multiple PR-aware sources."""
    candidates: list[str] = []

    if test_plan and test_plan.get("pages"):
        for p in test_plan["pages"]:
            route = _normalize_route(str(p.get("route", "")))
            if route:
                candidates.append(route)

    for route in extracted_routes:
        nr = _normalize_route(route)
        if nr:
            candidates.append(nr)

    candidates.extend(_routes_from_changed_files(changed_files))

    parsed = urlparse(target_url)
    if parsed.path and parsed.path not in ("", "/"):
        target_path = _normalize_route(parsed.path)
        if target_path:
            candidates.insert(0, target_path)

    if not candidates:
        candidates = ["/"]

    out: list[str] = []
    seen: set[str] = set()
    for r in candidates:
        if r and r not in seen:
            seen.add(r)
            out.append(r)
    return out


def _is_allowed_scan_warning(message: str, allowed_patterns: list[str]) -> bool:
    msg = (message or "").lower()
    return any(p.lower() in msg for p in allowed_patterns)


def _build_required_inputs_snapshot() -> dict[str, Any]:
    """Expose autonomous prerequisites and what is missing for no-human runs."""
    provided: list[str] = []
    missing: list[str] = []

    auth_mode = (settings.PR_AUTONOMOUS_AUTH_MODE or "").strip()
    env_map = _safe_json_loads(settings.PR_AUTONOMOUS_ENV_MAP_JSON, {})
    seed_data = _safe_json_loads(settings.PR_AUTONOMOUS_SEED_DATA_JSON, {})
    error_patterns = _csv_tokens(settings.PR_UI_ERROR_PATTERNS)
    route_ex = _csv_tokens(settings.PR_ALLOWED_ROUTE_EXCEPTIONS)
    role_pairs = _safe_json_loads(settings.PR_ROLE_PARITY_PAIRS_JSON, [])

    checks = [
        ("auth_mode", bool(auth_mode)),
        ("environment_map", bool(env_map)),
        ("seed_data_contract", bool(seed_data)),
        ("error_patterns", bool(error_patterns)),
        ("allowed_route_exceptions", bool(route_ex)),
    ]
    if settings.PR_REQUIRE_ROLE_PARITY:
        checks.append(("role_parity_pairs", bool(role_pairs)))

    for name, ok in checks:
        (provided if ok else missing).append(name)

    return {
        "provided": provided,
        "missing": missing,
        "auth_mode": auth_mode or "unset",
        "env_map": env_map if isinstance(env_map, dict) else {},
        "seed_data": seed_data if isinstance(seed_data, dict) else {},
        "role_parity_pairs": role_pairs if isinstance(role_pairs, list) else [],
    }


def _role_parity_gate_findings(
    route_health: list[dict[str, Any]],
    role_pairs: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Return (warnings, hard_fails) for role parity configuration checks."""
    warns: list[str] = []
    hard: list[str] = []
    if not role_pairs:
        return warns, hard

    by_route = {str(r.get("route")): r for r in route_health}
    for pair in role_pairs:
        name = str(pair.get("name", "role_pair"))
        left = _normalize_route(str(pair.get("left_route", "")))
        right = _normalize_route(str(pair.get("right_route", "")))
        expected = str(pair.get("expected_text", "")).strip()
        if not left or not right:
            warns.append(f"Role parity pair '{name}' is incomplete (left/right route missing).")
            continue
        l = by_route.get(left)
        r = by_route.get(right)
        if not l or not r:
            hard.append(f"Role parity '{name}' missing route scan result for {left} or {right}.")
            continue
        if expected:
            l_head = str(l.get("heading_signature", "")).lower()
            r_head = str(r.get("heading_signature", "")).lower()
            if expected.lower() not in l_head or expected.lower() not in r_head:
                hard.append(
                    f"Role parity '{name}' expected heading/copy '{expected}' not present on both routes "
                    f"({left} / {right})."
                )
        else:
            warns.append(
                f"Role parity '{name}' configured without expected_text; only route presence was checked."
            )
    return warns, hard


# ── Generate Playwright test steps ──────────────────────────────────────

@router.post("/api/v1/pr/generate-tests")
async def generate_tests(body: GenerateTestsRequest):
    from app.core.bedrock_client import generate_playwright_steps

    analysis = await store.get_pr_analysis(body.analysis_id)
    if not analysis:
        return {"error": "Analysis not found"}

    steps_text = ""
    try:
        async for chunk in generate_playwright_steps(
            analysis.analysis_text, body.target_url
        ):
            steps_text += chunk
    except Exception as exc:
        return {"error": f"Test generation error: {exc}"}

    # Parse JSON from the model output (strip any markdown fences if present)
    cleaned = steps_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        cleaned = "\n".join(lines)

    try:
        steps = json.loads(cleaned)
    except json.JSONDecodeError:
        return {"error": "Failed to parse generated test steps", "raw": steps_text}

    steps = _validate_and_fix_steps(steps, body.target_url)

    return {"steps": steps, "analysis_id": body.analysis_id}


# ── Get analysis metadata (including stored target_url) ─────────────────

@router.get("/api/v1/pr/analysis/{analysis_id}")
async def get_analysis(analysis_id: str):
    """Return stored analysis metadata (id, target_url, pr info) for the given analysis id."""
    analysis = await store.get_pr_analysis(analysis_id)
    if not analysis:
        return {"error": "Analysis not found"}
    return {
        "id": analysis.id,
        "target_url": analysis.target_url,
        "pr_title": analysis.pr_title,
        "pr_number": analysis.pr_number,
        "repo_owner": analysis.repo_owner,
        "repo_name": analysis.repo_name,
        "enterprise_id": analysis.enterprise_id,
    }


# ── Run tests inline (scan + generate + execute + report) ───────────────

@router.post("/api/v1/pr/run-tests")
async def run_pr_tests(body: RunTestsRequest):
    """Full autonomous PR pipeline: route validation, selector scan, execute, hard gates."""
    from app.core.bedrock_client import (
        generate_smart_steps, extract_test_plan_json, _extract_routes,
    )
    from app.core.page_scanner import (
        scan_pages_for_test, format_selectors_for_prompt, join_target_url,
    )
    from app.core.browser_manager import browser_manager
    from app.core.test_runner import run_test_steps, page_looks_like_login
    from app.core.report_generator import generate_pr_test_report

    analysis = await store.get_pr_analysis(body.analysis_id)
    if not analysis:
        return {"error": "Analysis not found"}

    # Persist the target_url on the analysis record so /api/v1/pr/analysis/<id> returns it later.
    if body.target_url and not analysis.target_url:
        analysis.target_url = body.target_url
        await store.add_pr_analysis(analysis)

    hard_fail_reasons: list[str] = []
    all_warnings: list[str] = []
    required_inputs = _build_required_inputs_snapshot()

    if required_inputs.get("missing"):
        all_warnings.append(
            "Autonomous prerequisites missing: " + ", ".join(required_inputs["missing"])
        )
        if settings.PR_FAIL_ON_MISSING_INPUTS:
            hard_fail_reasons.append(
                "Required autonomous inputs are missing: "
                + ", ".join(required_inputs["missing"])
            )

    # 1) Determine canonical route candidates (analysis + extracted + changed files).
    test_plan = extract_test_plan_json(analysis.analysis_text)
    extracted_routes = _extract_routes(analysis.analysis_text)
    routes = _collect_route_candidates(
        analysis_text=analysis.analysis_text,
        test_plan=test_plan,
        changed_files=analysis.changed_files,
        target_url=body.target_url,
        extracted_routes=extracted_routes,
    )

    # 2) Scan live pages and classify route health.
    session = await browser_manager.get_or_create_session(PR_TEST_SESSION_ID)
    page_selectors, scan_warnings, route_health = await scan_pages_for_test(
        session.page, body.target_url, routes
    )
    all_warnings.extend(scan_warnings)

    allowed_warning_patterns = (
        _csv_tokens(settings.PR_ALLOWED_SCAN_WARNING_PATTERNS)
        + _csv_tokens(settings.PR_ALLOWED_ROUTE_EXCEPTIONS)
    )
    eligible_routes: list[str] = []
    scan_fail_steps: list[StepResult] = []
    for rh in route_health:
        route = str(rh.get("route", ""))
        url = str(rh.get("url", ""))
        cls = str(rh.get("classification", "unknown"))
        status = rh.get("http_status")
        warns = rh.get("warnings") or []

        if cls in {"reachable", "auth_required", "unknown"}:
            if route in page_selectors:
                eligible_routes.append(route)
            continue

        detail = f"{url} ({cls}{f', HTTP {status}' if status is not None else ''})"
        if any(_is_allowed_scan_warning(str(w), allowed_warning_patterns) for w in warns):
            all_warnings.append(f"Allowed route exception: {detail}")
            continue

        if settings.PR_STRICT_SCAN_HTTP_FAILURES:
            hard_fail_reasons.append(f"Route health failure: {detail}")
            scan_fail_steps.append(
                StepResult(
                    step_index=len(scan_fail_steps),
                    action="scan_route",
                    selector=route,
                    value=url,
                    status=TestStatus.FAILED,
                    error=f"Route health failure during scan: {detail}",
                    duration_ms=0.0,
                )
            )
        else:
            all_warnings.append(f"Route health warning: {detail}")

    # fall back to any scanned route if strict filtering removed all
    if not eligible_routes:
        eligible_routes = [r for r in routes if r in page_selectors]
    if not eligible_routes:
        eligible_routes = ["/"]

    selector_subset = {r: page_selectors.get(r, []) for r in eligible_routes}
    selectors_prompt = format_selectors_for_prompt(
        selector_subset, body.target_url, route_health=route_health
    )

    # 3) Generate smart test steps from validated routes and scanned selectors.
    steps: list[dict[str, Any]] = []
    has_selector_inventory = any(selector_subset.get(r) for r in selector_subset)
    if has_selector_inventory:
        steps_text = ""
        try:
            async for chunk in generate_smart_steps(
                analysis.analysis_text, body.target_url, selectors_prompt
            ):
                steps_text += chunk
        except Exception as exc:
            return {"error": f"Test generation error: {exc}"}

        cleaned = steps_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            lines = [l for l in lines if not l.strip().startswith("```")]
            cleaned = "\n".join(lines)

        try:
            steps = json.loads(cleaned)
        except json.JSONDecodeError:
            return {"error": "Failed to parse generated test steps", "raw": steps_text}

        steps = _validate_and_fix_steps(steps, body.target_url)
    else:
        all_warnings.append(
            "No usable selector inventory was captured from validated routes; "
            "generated interaction steps were skipped."
        )

    # 4) Prepend route-smoke steps to emulate a user exploring impacted routes.
    route_smoke_steps: list[dict[str, str]] = []
    for route in eligible_routes[:20]:
        full_url = join_target_url(body.target_url, route)
        route_smoke_steps.append({
            "action": "navigate",
            "selector": "",
            "value": full_url,
            "description": f"Route smoke: open {route}",
        })
        route_smoke_steps.append({
            "action": "wait",
            "selector": "",
            "value": "1200",
            "description": f"Route smoke: wait for {route}",
        })
        route_smoke_steps.append({
            "action": "assert_url",
            "selector": "",
            "value": route if route != "/" else urlparse(body.target_url).netloc,
            "description": f"Route smoke: URL should include {route or '/'}",
        })

    steps_to_run = route_smoke_steps + steps
    if not steps_to_run and not scan_fail_steps:
        return {
            "error": (
                "No test steps were generated after scanning. "
                "Check target URL/authentication and verify PR routes exist in this environment."
            ),
            "warnings": all_warnings,
            "route_health": route_health,
            "required_inputs": required_inputs,
        }

    if body.prepare_only:
        # Mirror full run ordering: route smoke first, then generated steps (never drop smoke when LLM returns steps).
        manual_steps = steps_to_run
        return {
            "status": "prepared",
            "analysis_id": analysis.id,
            "target_url": body.target_url,
            "steps": manual_steps,
            "route_smoke_steps": route_smoke_steps,
            "generated_steps_count": len(steps),
            "manual_steps_count": len(manual_steps),
            "warnings": all_warnings,
            "hard_fail_reasons": hard_fail_reasons,
            "route_health": route_health,
            "required_inputs": required_inputs,
            "routes_scanned": routes,
            "routes_used_for_generation": eligible_routes,
        }

    # 5) Execute tests with runtime hard-gate telemetry.
    console_errors: list[str] = []
    page_errors: list[str] = []
    network_errors: list[str] = []
    target_origin = urlparse(body.target_url).netloc.lower()

    def _on_console(msg: Any) -> None:
        try:
            m_type = msg.type if isinstance(msg.type, str) else msg.type()
            if str(m_type).lower() == "error":
                m_text = msg.text if isinstance(msg.text, str) else msg.text()
                if m_text:
                    console_errors.append(str(m_text))
        except Exception:
            pass

    def _on_page_error(err: Any) -> None:
        try:
            page_errors.append(str(err))
        except Exception:
            pass

    def _on_request_failed(req: Any) -> None:
        try:
            url = req.url if isinstance(req.url, str) else req.url()
            parsed = urlparse(url)
            if parsed.netloc.lower() == target_origin:
                failure = req.failure if isinstance(req.failure, str) else req.failure()
                network_errors.append(f"requestfailed {url}: {failure}")
        except Exception:
            pass

    def _on_response(resp: Any) -> None:
        try:
            status = int(resp.status if isinstance(resp.status, int) else resp.status())
            url = resp.url if isinstance(resp.url, str) else resp.url()
            parsed = urlparse(url)
            if (
                parsed.netloc.lower() == target_origin
                and status >= settings.PR_NETWORK_ERROR_STATUS_THRESHOLD
                and "/api" in parsed.path.lower()
            ):
                network_errors.append(f"http {status} {url}")
        except Exception:
            pass

    session.page.on("console", _on_console)
    session.page.on("pageerror", _on_page_error)
    session.page.on("requestfailed", _on_request_failed)
    session.page.on("response", _on_response)

    import time as _time
    t0 = _time.perf_counter()
    try:
        results = await run_test_steps(
            session.page,
            steps_to_run,
            stop_on_failure=False,
            enforce_no_ui_errors=settings.PR_ENABLE_UI_ERROR_GUARD,
        )
    finally:
        try:
            session.page.remove_listener("console", _on_console)
            session.page.remove_listener("pageerror", _on_page_error)
            session.page.remove_listener("requestfailed", _on_request_failed)
            session.page.remove_listener("response", _on_response)
        except Exception:
            pass
    duration_ms = (_time.perf_counter() - t0) * 1000

    # Prepend scan hard-failure steps and reindex.
    if scan_fail_steps:
        results = scan_fail_steps + results
    for idx, r in enumerate(results):
        r.step_index = idx

    # Runtime autonomous gates.
    if settings.PR_FAIL_ON_CONSOLE_ERRORS and console_errors:
        hard_fail_reasons.append(f"{len(console_errors)} console error(s) detected.")
        results.append(
            StepResult(
                step_index=len(results),
                action="runtime_gate_console",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=f"Console errors detected: {' | '.join(console_errors[:3])}",
                duration_ms=0.0,
            )
        )
    if settings.PR_FAIL_ON_PAGE_ERRORS and page_errors:
        hard_fail_reasons.append(f"{len(page_errors)} page exception(s) detected.")
        results.append(
            StepResult(
                step_index=len(results),
                action="runtime_gate_pageerror",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=f"Unhandled page errors: {' | '.join(page_errors[:3])}",
                duration_ms=0.0,
            )
        )
    if settings.PR_FAIL_ON_NETWORK_ERRORS and network_errors:
        hard_fail_reasons.append(f"{len(network_errors)} critical network failure(s) detected.")
        results.append(
            StepResult(
                step_index=len(results),
                action="runtime_gate_network",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=f"Critical network failures: {' | '.join(network_errors[:3])}",
                duration_ms=0.0,
            )
        )

    slow_steps = [
        r for r in results
        if r.status == TestStatus.PASSED and float(r.duration_ms or 0) >= settings.PR_FLAKY_STEP_MS
    ]
    if len(slow_steps) > settings.PR_MAX_FLAKY_STEPS:
        hard_fail_reasons.append(
            f"Flaky threshold exceeded: {len(slow_steps)} step(s) >= {settings.PR_FLAKY_STEP_MS}ms."
        )
        results.append(
            StepResult(
                step_index=len(results),
                action="runtime_gate_flaky",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=(
                    f"Flaky threshold exceeded: {len(slow_steps)} slow steps "
                    f"(>= {settings.PR_FLAKY_STEP_MS}ms, limit {settings.PR_MAX_FLAKY_STEPS})."
                ),
                duration_ms=0.0,
            )
        )

    if await page_looks_like_login(session.page):
        results.append(
            StepResult(
                step_index=len(results),
                action="session_check",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=(
                    "Page still shows a login form after steps. "
                    "PR tests use a dedicated browser session — complete OTP sign-in in the Run Tests dialog "
                    "before running, or the scan runs unauthenticated and results are misleading."
                ),
                duration_ms=0.0,
            )
        )
        hard_fail_reasons.append("Session check failed: still on login page after run.")
        all_warnings.append(
            "Session check: password field still visible — tests likely ran against a login screen, not the app."
        )

    role_parity_warnings, role_parity_hard = _role_parity_gate_findings(
        route_health=route_health,
        role_pairs=required_inputs.get("role_parity_pairs", []),
    )
    all_warnings.extend(role_parity_warnings)
    hard_fail_reasons.extend(role_parity_hard)
    for msg in role_parity_hard:
        results.append(
            StepResult(
                step_index=len(results),
                action="role_parity_gate",
                selector="",
                value="",
                status=TestStatus.FAILED,
                error=msg,
                duration_ms=0.0,
            )
        )

    # 6) Generate report with PR metadata and autonomous diagnostics.
    pr_meta = {
        "pr_number": analysis.pr_number,
        "pr_title": analysis.pr_title,
        "pr_author": analysis.pr_author,
        "base_branch": analysis.base_branch,
        "head_branch": analysis.head_branch,
        "changed_files": analysis.changed_files,
        "analysis_id": analysis.id,
        "warnings": all_warnings,
        "hard_fail_reasons": hard_fail_reasons,
        "route_health": route_health,
        "required_inputs": required_inputs,
    }
    report_meta = generate_pr_test_report(
        name=f"PR #{analysis.pr_number} - {analysis.pr_title}",
        target_url=body.target_url,
        steps=results,
        duration_ms=duration_ms,
        pr_meta=pr_meta,
    )
    await store.add_report(report_meta)

    passed = sum(1 for r in results if r.status == TestStatus.PASSED)
    failed = sum(1 for r in results if r.status != TestStatus.PASSED)

    if failed == 0:
        await store.increment_stat("passed")
    else:
        await store.increment_stat("failed")

    return {
        "report_id": report_meta.id,
        "status": "passed" if failed == 0 else "failed",
        "total_steps": len(results),
        "passed": passed,
        "failed": failed,
        "duration_ms": round(duration_ms, 2),
        "warnings": all_warnings,
        "hard_fail_reasons": hard_fail_reasons,
        "route_health": route_health,
        "required_inputs": required_inputs,
        "routes_scanned": routes,
        "routes_used_for_generation": eligible_routes,
        "results": [
            {
                "step_index": r.step_index,
                "action": r.action,
                "selector": r.selector,
                "value": r.value,
                "status": r.status.value,
                "error": r.error,
                "duration_ms": r.duration_ms,
            }
            for r in results
        ],
    }


# ── Post comment to PR ──────────────────────────────────────────────────

@router.post("/api/v1/pr/comment")
async def post_comment(body: PostCommentRequest):
    token = pr_config_store.get_token(body.enterprise_id)
    ent = await pr_config_store.get_enterprise(body.enterprise_id)
    if not token or not ent:
        return {"error": "Enterprise/token not configured"}

    gh = GitHubClient(token=token, base_url=ent.github_api_url)
    try:
        result = await gh.post_pr_comment(
            body.repo_owner, body.repo_name, body.pr_number, body.comment_body
        )
        return {
            "posted": True,
            "comment_url": result.get("html_url", ""),
            "comment_id": result.get("id"),
        }
    except Exception as exc:
        return {"error": f"Failed to post comment: {exc}"}


# ── Get past analyses ───────────────────────────────────────────────────

@router.get("/api/v1/pr/analyses")
async def list_analyses():
    analyses = await store.list_pr_analyses()
    return {"analyses": analyses}


@router.get("/api/v1/pr/analyses/{analysis_id}")
async def get_analysis(analysis_id: str):
    analysis = await store.get_pr_analysis(analysis_id)
    if not analysis:
        return {"error": "Analysis not found"}
    return asdict(analysis)
