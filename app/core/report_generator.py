"""Generates standalone HTML reports with embedded screenshots and step details."""

from __future__ import annotations

import os
import uuid
from datetime import datetime

from app.config import settings
from app.core.store import ReportMeta, StepResult, TestStatus, APITestResult, CrawlResult, PageResult

REPORT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; padding: 2rem; }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  h1 {{ font-size: 1.75rem; margin-bottom: 0.5rem; color: #f1f5f9; }}
  .meta {{ color: #94a3b8; font-size: 0.875rem; margin-bottom: 2rem; }}
  .summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .stat-card {{ background: #1e293b; border-radius: 0.75rem; padding: 1.25rem; text-align: center; border: 1px solid #334155; }}
  .stat-card .num {{ font-size: 2rem; font-weight: 700; }}
  .stat-card .label {{ font-size: 0.75rem; text-transform: uppercase; color: #94a3b8; margin-top: 0.25rem; }}
  .passed {{ color: #4ade80; }}
  .failed {{ color: #f87171; }}
  .error {{ color: #fbbf24; }}
  .step {{ background: #1e293b; border-radius: 0.75rem; padding: 1.25rem; margin-bottom: 1rem; border-left: 4px solid #334155; }}
  .step.step-passed {{ border-left-color: #4ade80; }}
  .step.step-failed {{ border-left-color: #f87171; }}
  .step.step-error {{ border-left-color: #fbbf24; }}
  .step-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem; }}
  .step-title {{ font-weight: 600; font-size: 1rem; }}
  .step-badge {{ padding: 0.25rem 0.75rem; border-radius: 9999px; font-size: 0.75rem; font-weight: 600; }}
  .badge-passed {{ background: #065f46; color: #4ade80; }}
  .badge-failed {{ background: #7f1d1d; color: #f87171; }}
  .badge-error {{ background: #78350f; color: #fbbf24; }}
  .step-details {{ font-size: 0.875rem; color: #cbd5e1; }}
  .step-details p {{ margin-bottom: 0.25rem; }}
  .step-error {{ background: #450a0a; padding: 0.75rem; border-radius: 0.5rem; margin-top: 0.5rem; font-family: monospace; font-size: 0.8rem; color: #fca5a5; }}
  .screenshot {{ margin-top: 0.75rem; }}
  .screenshot img {{ max-width: 100%; border-radius: 0.5rem; border: 1px solid #334155; }}
  .collapse-btn {{ background: #334155; border: none; color: #94a3b8; padding: 0.25rem 0.5rem; border-radius: 0.25rem; cursor: pointer; font-size: 0.75rem; margin-top: 0.5rem; }}
  .collapse-btn:hover {{ background: #475569; }}
  .assertion {{ padding: 0.5rem; margin: 0.25rem 0; border-radius: 0.375rem; font-size: 0.8rem; }}
  .assertion-pass {{ background: #064e3b; }}
  .assertion-fail {{ background: #450a0a; }}
</style>
</head>
<body>
<div class="container">
  <h1>{title}</h1>
  <div class="meta">Generated: {timestamp} | Duration: {duration}ms | Type: {test_type}</div>
  <div class="summary">
    <div class="stat-card"><div class="num">{total}</div><div class="label">Total Steps</div></div>
    <div class="stat-card"><div class="num passed">{passed}</div><div class="label">Passed</div></div>
    <div class="stat-card"><div class="num failed">{failed}</div><div class="label">Failed</div></div>
    <div class="stat-card"><div class="num">{duration}ms</div><div class="label">Duration</div></div>
  </div>
  <h2 style="margin-bottom:1rem; font-size:1.25rem;">Steps</h2>
  {steps_html}
</div>
<script>
function toggleScreenshot(id) {{
  const el = document.getElementById(id);
  el.style.display = el.style.display === 'none' ? 'block' : 'none';
}}
</script>
</body>
</html>"""


def _render_step_html(idx: int, step: StepResult) -> str:
    status_cls = f"step-{step.status.value}"
    badge_cls = f"badge-{step.status.value}"
    ss_id = f"ss-{idx}"

    error_html = ""
    if step.error:
        error_html = f'<div class="step-error">{step.error}</div>'

    screenshot_html = ""
    if step.screenshot_b64:
        screenshot_html = f"""
        <button class="collapse-btn" onclick="toggleScreenshot('{ss_id}')">Toggle Screenshot</button>
        <div class="screenshot" id="{ss_id}" style="display:none;">
            <img src="data:image/jpeg;base64,{step.screenshot_b64}" alt="Step {idx} screenshot">
        </div>"""

    return f"""
    <div class="step {status_cls}">
        <div class="step-header">
            <span class="step-title">Step {idx + 1}: {step.action}</span>
            <span class="step-badge {badge_cls}">{step.status.value.upper()}</span>
        </div>
        <div class="step-details">
            <p><strong>Selector:</strong> {step.selector or '(none)'}</p>
            <p><strong>Value:</strong> {step.value or '(none)'}</p>
            <p><strong>Duration:</strong> {step.duration_ms}ms</p>
            {error_html}
            {screenshot_html}
        </div>
    </div>"""


def _render_api_step_html(idx: int, result: APITestResult) -> str:
    status = "passed" if result.passed else "failed"
    badge_cls = f"badge-{status}"
    status_cls = f"step-{status}"

    error_html = ""
    if result.error:
        error_html = f'<div class="step-error">{result.error}</div>'

    assertion_html = ""
    for a in result.assertions:
        a_cls = "assertion-pass" if a["passed"] else "assertion-fail"
        assertion_html += f'<div class="assertion {a_cls}">{a["type"]}: expected={a["expected"]} actual={a["actual"]} {"PASS" if a["passed"] else "FAIL"}</div>'

    body_preview = result.body[:500] if result.body else "(empty)"

    return f"""
    <div class="step {status_cls}">
        <div class="step-header">
            <span class="step-title">Request {idx + 1} - Status {result.status_code}</span>
            <span class="step-badge {badge_cls}">{status.upper()}</span>
        </div>
        <div class="step-details">
            <p><strong>Duration:</strong> {result.duration_ms}ms</p>
            <p><strong>Response Preview:</strong></p>
            <pre style="background:#0f172a;padding:0.5rem;border-radius:0.25rem;font-size:0.75rem;overflow-x:auto;margin-top:0.25rem;">{body_preview}</pre>
            {assertion_html}
            {error_html}
        </div>
    </div>"""


def generate_ui_report(
    name: str,
    target_url: str,
    steps: list[StepResult],
    duration_ms: float,
) -> ReportMeta:
    report_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    passed = sum(1 for s in steps if s.status == TestStatus.PASSED)
    failed = sum(1 for s in steps if s.status in (TestStatus.FAILED, TestStatus.ERROR))
    total = len(steps)
    overall_status = TestStatus.PASSED if failed == 0 else TestStatus.FAILED

    steps_html = "\n".join(_render_step_html(i, s) for i, s in enumerate(steps))

    html = REPORT_TEMPLATE.format(
        title=name or f"UI Test Report - {report_id}",
        timestamp=timestamp,
        duration=round(duration_ms, 2),
        test_type="UI Test",
        total=total,
        passed=passed,
        failed=failed,
        steps_html=steps_html,
    )

    os.makedirs(settings.REPORTS_DIR, exist_ok=True)
    file_path = os.path.join(settings.REPORTS_DIR, f"{report_id}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)

    return ReportMeta(
        id=report_id,
        name=name or f"UI Test {report_id}",
        test_type="ui",
        status=overall_status,
        total_steps=total,
        passed_steps=passed,
        failed_steps=failed,
        file_path=file_path,
    )


def generate_api_report(
    name: str,
    results: list[APITestResult],
    duration_ms: float,
) -> ReportMeta:
    report_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    total = len(results)
    overall_status = TestStatus.PASSED if failed == 0 else TestStatus.FAILED

    steps_html = "\n".join(_render_api_step_html(i, r) for i, r in enumerate(results))

    html = REPORT_TEMPLATE.format(
        title=name or f"API Test Report - {report_id}",
        timestamp=timestamp,
        duration=round(duration_ms, 2),
        test_type="API Test",
        total=total,
        passed=passed,
        failed=failed,
        steps_html=steps_html,
    )

    os.makedirs(settings.REPORTS_DIR, exist_ok=True)
    file_path = os.path.join(settings.REPORTS_DIR, f"{report_id}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)

    return ReportMeta(
        id=report_id,
        name=name or f"API Test {report_id}",
        test_type="api",
        status=overall_status,
        total_steps=total,
        passed_steps=passed,
        failed_steps=failed,
        file_path=file_path,
    )


def _render_e2e_page_html(idx: int, pr: PageResult) -> str:
    status_cls = "step-passed" if pr.passed else "step-failed"
    badge_cls = "badge-passed" if pr.passed else "badge-failed"
    badge_text = "PASS" if pr.passed else "FAIL"

    issues_html = ""

    # CRUD results
    if pr.crud_results:
        c_passed = sum(1 for c in pr.crud_results if c.passed)
        c_failed = len(pr.crud_results) - c_passed
        issues_html += f'<p style="margin-top:0.5rem;"><strong>CRUD Tests:</strong> {len(pr.crud_results)} checks ({c_passed} passed, {c_failed} failed)</p>'
        for chk in pr.crud_results:
            color = "assertion-pass" if chk.passed else "assertion-fail"
            issues_html += f'<div class="assertion {color}">{chk.check_name}: {chk.details}</div>'

    all_checks = pr.form_results + pr.button_results + pr.link_results
    for chk in all_checks:
        color = "assertion-pass" if chk.passed else "assertion-fail"
        issues_html += f'<div class="assertion {color}">{chk.check_name}: {chk.details}</div>'
    for err in pr.console_errors:
        issues_html += f'<div class="assertion assertion-fail">Console: {err[:150]}</div>'
    for img in pr.broken_images:
        issues_html += f'<div class="assertion assertion-fail">Broken image: {img[:100]}</div>'
    for a11y in pr.accessibility_issues:
        issues_html += f'<div class="assertion assertion-fail">A11y [{a11y.check_name}]: {a11y.details[:100]}</div>'
    for err in pr.errors:
        issues_html += f'<div class="assertion assertion-fail">Error: {err[:150]}</div>'

    interactions = getattr(pr, "interaction_results", [])
    interaction_html = ""
    if interactions:
        i_passed = sum(1 for r in interactions if r.passed)
        i_failed = len(interactions) - i_passed
        interaction_html = f'<p style="margin-top:0.5rem;"><strong>Deep Interactions:</strong> {len(interactions)} tested ({i_passed} passed, {i_failed} failed)</p>'
        for ir in interactions:
            color = "assertion-pass" if ir.passed else "assertion-fail"
            interaction_html += f'<div class="assertion {color}">{ir.check_name}: {ir.details}</div>'

    screenshot_html = ""
    if pr.screenshot_b64:
        ss_id = f"e2e-ss-{idx}"
        screenshot_html = f"""
        <button class="collapse-btn" onclick="toggleScreenshot('{ss_id}')">Toggle Screenshot</button>
        <div class="screenshot" id="{ss_id}" style="display:none;">
            <img src="data:image/jpeg;base64,{pr.screenshot_b64}" alt="Page screenshot">
        </div>"""

    return f"""
    <div class="step {status_cls}">
        <div class="step-header">
            <span class="step-title">Page {idx + 1}: {pr.url[:80]}</span>
            <span class="step-badge {badge_cls}">{badge_text}</span>
        </div>
        <div class="step-details">
            <p><strong>Load Time:</strong> {pr.load_time_ms}ms</p>
            <p><strong>Elements Found:</strong> {pr.element_count}</p>
            <p><strong>Console Errors:</strong> {len(pr.console_errors)}</p>
            <p><strong>Broken Images:</strong> {len(pr.broken_images)}</p>
            <p><strong>A11y Issues:</strong> {len(pr.accessibility_issues)}</p>
            {issues_html}
            {interaction_html}
            {screenshot_html}
        </div>
    </div>"""


def generate_full_e2e_report(crawl: CrawlResult) -> ReportMeta:
    report_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    total = crawl.pages_tested
    passed = crawl.pages_passed
    failed = crawl.pages_failed
    overall_status = crawl.status

    is_stopped = crawl.status == TestStatus.STOPPED

    # Stopped banner
    stopped_html = ""
    if is_stopped:
        stopped_html = (
            '<div style="text-align:center;padding:1rem;border-radius:0.75rem;margin-bottom:1.5rem;'
            'font-size:1.1rem;font-weight:700;background:#78350f;color:#fbbf24;border:1px solid #f59e0b;">'
            f'TEST STOPPED BY USER — {total} of {len(crawl.discovered_urls)} pages tested'
            '</div>'
        )

    steps_html = stopped_html + "\n".join(
        _render_e2e_page_html(i, pr) for i, pr in enumerate(crawl.page_results)
    )

    # Consistency flags section
    consistency_flags = getattr(crawl, "consistency_flags", [])
    if consistency_flags:
        steps_html += "<h2 style='margin:1.5rem 0 0.75rem;font-size:1.25rem;color:#fbbf24;'>Consistency Flags</h2>"
        steps_html += '<p style="font-size:0.85rem;color:#94a3b8;margin-bottom:0.75rem;">These flags indicate features that exist on some pages but are missing on similar pages:</p>'
        for flag in consistency_flags:
            steps_html += (
                f'<div class="assertion assertion-fail" style="border-left:3px solid #f59e0b;padding-left:0.75rem;">'
                f'<strong>{flag.check_name}</strong>: {flag.details}'
                f'</div>'
            )

    coverage_html = "<h2 style='margin:1.5rem 0 0.75rem;font-size:1.25rem;'>Coverage Map</h2>"
    for url in crawl.discovered_urls:
        tested = any(pr.url == url for pr in crawl.page_results)
        color = "#4ade80" if tested else "#94a3b8"
        label = "tested" if tested else "discovered"
        coverage_html += f'<div style="font-size:0.8rem;color:{color};margin:0.2rem 0;font-family:monospace;">[{label}] {url}</div>'

    steps_html += coverage_html

    test_type_label = "Full E2E Crawl (Stopped)" if is_stopped else "Full E2E Crawl"

    html = REPORT_TEMPLATE.format(
        title=f"Full E2E Report - {crawl.start_url}",
        timestamp=timestamp,
        duration=round(crawl.duration_ms, 2),
        test_type=test_type_label,
        total=total,
        passed=passed,
        failed=failed,
        steps_html=steps_html,
    )

    os.makedirs(settings.REPORTS_DIR, exist_ok=True)
    file_path = os.path.join(settings.REPORTS_DIR, f"{report_id}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)

    return ReportMeta(
        id=report_id,
        name=f"Full E2E - {crawl.start_url}",
        test_type="e2e",
        status=overall_status,
        total_steps=total,
        passed_steps=passed,
        failed_steps=failed,
        file_path=file_path,
    )


PR_REPORT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; padding: 2rem; }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  .pr-banner {{ background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); border: 1px solid #334155; border-radius: 0.75rem; padding: 1.5rem; margin-bottom: 1.5rem; }}
  .pr-banner h1 {{ font-size: 1.5rem; color: #f1f5f9; margin-bottom: 0.5rem; }}
  .pr-badge {{ display: inline-block; padding: 0.25rem 0.75rem; border-radius: 9999px; font-size: 0.8rem; font-weight: 700; margin-right: 0.5rem; }}
  .pr-badge-pass {{ background: #065f46; color: #4ade80; }}
  .pr-badge-fail {{ background: #7f1d1d; color: #f87171; }}
  .pr-meta {{ display: flex; flex-wrap: wrap; gap: 1.5rem; margin-top: 0.75rem; font-size: 0.8rem; color: #94a3b8; }}
  .pr-meta span {{ display: flex; align-items: center; gap: 0.25rem; }}
  .pr-files {{ margin-top: 0.75rem; display: flex; flex-wrap: wrap; gap: 0.25rem; }}
  .pr-file {{ font-size: 0.7rem; padding: 0.15rem 0.5rem; background: #1e293b; border: 1px solid #334155; border-radius: 0.25rem; color: #94a3b8; font-family: monospace; }}
  .verdict {{ text-align: center; padding: 1.25rem; border-radius: 0.75rem; margin-bottom: 1.5rem; font-size: 1.1rem; font-weight: 700; }}
  .verdict-pass {{ background: #065f46; color: #4ade80; border: 1px solid #059669; }}
  .verdict-fail {{ background: #7f1d1d; color: #f87171; border: 1px solid #dc2626; }}
  .pr-warn {{ background: #422006; border: 1px solid #d97706; color: #fbbf24; padding: 1rem; border-radius: 0.75rem; margin-bottom: 1.5rem; font-size: 0.85rem; line-height: 1.5; }}
  .pr-warn strong {{ color: #fde68a; }}
  .pr-hard {{ background: #450a0a; border: 1px solid #dc2626; color: #fecaca; padding: 1rem; border-radius: 0.75rem; margin-bottom: 1.5rem; font-size: 0.85rem; line-height: 1.5; }}
  .pr-hard strong {{ color: #fca5a5; }}
  .pr-info {{ background: #0f2a44; border: 1px solid #2563eb; color: #bfdbfe; padding: 1rem; border-radius: 0.75rem; margin-bottom: 1.5rem; font-size: 0.85rem; line-height: 1.5; }}
  .pr-info strong {{ color: #dbeafe; }}
  .route-health-table {{ width: 100%; border-collapse: collapse; margin-top: 0.5rem; font-size: 0.78rem; }}
  .route-health-table th, .route-health-table td {{ border-bottom: 1px solid #334155; padding: 0.35rem 0.45rem; text-align: left; vertical-align: top; }}
  .route-health-table th {{ color: #93c5fd; font-weight: 600; }}
  h1 {{ font-size: 1.75rem; margin-bottom: 0.5rem; color: #f1f5f9; }}
  .meta {{ color: #94a3b8; font-size: 0.875rem; margin-bottom: 2rem; }}
  .summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .stat-card {{ background: #1e293b; border-radius: 0.75rem; padding: 1.25rem; text-align: center; border: 1px solid #334155; }}
  .stat-card .num {{ font-size: 2rem; font-weight: 700; }}
  .stat-card .label {{ font-size: 0.75rem; text-transform: uppercase; color: #94a3b8; margin-top: 0.25rem; }}
  .passed {{ color: #4ade80; }}
  .failed {{ color: #f87171; }}
  .error {{ color: #fbbf24; }}
  .step {{ background: #1e293b; border-radius: 0.75rem; padding: 1.25rem; margin-bottom: 1rem; border-left: 4px solid #334155; }}
  .step.step-passed {{ border-left-color: #4ade80; }}
  .step.step-failed {{ border-left-color: #f87171; }}
  .step.step-error {{ border-left-color: #fbbf24; }}
  .step-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem; }}
  .step-title {{ font-weight: 600; font-size: 1rem; }}
  .step-badge {{ padding: 0.25rem 0.75rem; border-radius: 9999px; font-size: 0.75rem; font-weight: 600; }}
  .badge-passed {{ background: #065f46; color: #4ade80; }}
  .badge-failed {{ background: #7f1d1d; color: #f87171; }}
  .badge-error {{ background: #78350f; color: #fbbf24; }}
  .step-details {{ font-size: 0.875rem; color: #cbd5e1; }}
  .step-details p {{ margin-bottom: 0.25rem; }}
  .step-error {{ background: #450a0a; padding: 0.75rem; border-radius: 0.5rem; margin-top: 0.5rem; font-family: monospace; font-size: 0.8rem; color: #fca5a5; word-break: break-all; }}
  .screenshot {{ margin-top: 0.75rem; }}
  .screenshot img {{ max-width: 100%; border-radius: 0.5rem; border: 1px solid #334155; }}
  .collapse-btn {{ background: #334155; border: none; color: #94a3b8; padding: 0.25rem 0.5rem; border-radius: 0.25rem; cursor: pointer; font-size: 0.75rem; margin-top: 0.5rem; }}
  .collapse-btn:hover {{ background: #475569; }}
</style>
</head>
<body>
<div class="container">
  {pr_banner_html}
  {verdict_html}
  {hard_fail_html}
  {warnings_html}
  {required_inputs_html}
  {route_health_html}
  <div class="summary">
    <div class="stat-card"><div class="num">{total}</div><div class="label">Total Steps</div></div>
    <div class="stat-card"><div class="num passed">{passed}</div><div class="label">Passed</div></div>
    <div class="stat-card"><div class="num failed">{failed}</div><div class="label">Failed</div></div>
    <div class="stat-card"><div class="num">{duration}ms</div><div class="label">Duration</div></div>
  </div>
  <h2 style="margin-bottom:1rem; font-size:1.25rem;">Test Steps</h2>
  {steps_html}
</div>
<script>
function toggleScreenshot(id) {{
  const el = document.getElementById(id);
  el.style.display = el.style.display === 'none' ? 'block' : 'none';
}}
</script>
</body>
</html>"""


def generate_pr_test_report(
    name: str,
    target_url: str,
    steps: list[StepResult],
    duration_ms: float,
    pr_meta: dict,
) -> ReportMeta:
    """Generate a standalone HTML report with PR metadata banner."""
    report_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    passed = sum(1 for s in steps if s.status == TestStatus.PASSED)
    failed = sum(1 for s in steps if s.status in (TestStatus.FAILED, TestStatus.ERROR))
    total = len(steps)
    overall_status = TestStatus.PASSED if failed == 0 else TestStatus.FAILED

    pr_num = pr_meta.get("pr_number", "?")
    pr_title = pr_meta.get("pr_title", "")
    pr_author = pr_meta.get("pr_author", "")
    base_branch = pr_meta.get("base_branch", "")
    head_branch = pr_meta.get("head_branch", "")
    changed_files = pr_meta.get("changed_files", [])

    verdict_cls = "verdict-pass" if failed == 0 else "verdict-fail"
    verdict_text = f"ALL {total} TESTS PASSED" if failed == 0 else f"{failed} of {total} TESTS FAILED"

    verdict_html = f'<div class="verdict {verdict_cls}">{verdict_text}</div>'

    hard_fails = pr_meta.get("hard_fail_reasons") or []
    if hard_fails:
        esc_items = "".join(
            f"<li>{str(w).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}</li>"
            for w in hard_fails
        )
        hard_fail_html = (
            f'<div class="pr-hard"><strong>Hard Fail Reasons</strong>'
            f'<ul style="margin:0.5rem 0 0 1.25rem;padding:0;">{esc_items}</ul></div>'
        )
    else:
        hard_fail_html = ""

    warn_list = pr_meta.get("warnings") or []
    if warn_list:
        esc_items = "".join(
            f"<li>{str(w).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}</li>"
            for w in warn_list
        )
        warnings_html = (
            f'<div class="pr-warn"><strong>Run warnings (scan / session)</strong>'
            f'<ul style="margin:0.5rem 0 0 1.25rem;padding:0;">{esc_items}</ul></div>'
        )
    else:
        warnings_html = ""

    required_inputs = pr_meta.get("required_inputs") or {}
    req_rows: list[str] = []
    if required_inputs:
        missing = required_inputs.get("missing") or []
        provided = required_inputs.get("provided") or []
        if provided:
            req_rows.append(
                "<p><strong>Provided autonomous inputs:</strong> "
                + ", ".join(str(x) for x in provided)
                + "</p>"
            )
        if missing:
            req_rows.append(
                "<p><strong>Missing autonomous inputs:</strong> "
                + ", ".join(str(x) for x in missing)
                + "</p>"
            )
        role_parity = required_inputs.get("role_parity_pairs") or []
        if role_parity:
            req_rows.append(
                "<p><strong>Role parity pairs configured:</strong> "
                + str(len(role_parity))
                + "</p>"
            )
    required_inputs_html = (
        f'<div class="pr-info"><strong>Autonomous Readiness Inputs</strong>{"".join(req_rows)}</div>'
        if req_rows else ""
    )

    route_health = pr_meta.get("route_health") or []
    route_rows = ""
    for r in route_health[:25]:
        warnings = "; ".join(str(w) for w in (r.get("warnings") or [])[:2])
        status = r.get("http_status")
        route_rows += (
            "<tr>"
            f"<td>{str(r.get('route', '')).replace('<', '&lt;')}</td>"
            f"<td>{str(status) if status is not None else '-'}</td>"
            f"<td>{str(r.get('classification', '')).replace('<', '&lt;')}</td>"
            f"<td>{str(r.get('element_count', 0))}</td>"
            f"<td>{str(r.get('high_confidence_count', 0))}</td>"
            f"<td>{str(r.get('heading_signature', '')).replace('<', '&lt;')[:90]}</td>"
            f"<td>{warnings.replace('<', '&lt;')[:120]}</td>"
            "</tr>"
        )
    route_health_html = (
        '<div class="pr-info"><strong>Route Health (scan before generation)</strong>'
        '<table class="route-health-table">'
        '<thead><tr><th>Route</th><th>HTTP</th><th>Class</th><th>Elems</th><th>HighConf</th><th>Heading</th><th>Notes</th></tr></thead>'
        f"<tbody>{route_rows}</tbody></table></div>"
        if route_rows else ""
    )

    badge_cls = "pr-badge-pass" if failed == 0 else "pr-badge-fail"
    badge_label = "PASSED" if failed == 0 else "FAILED"

    files_html = "".join(
        f'<span class="pr-file">{f}</span>' for f in changed_files[:20]
    )

    pr_banner_html = f"""
    <div class="pr-banner">
      <div style="display:flex;align-items:center;gap:0.75rem;flex-wrap:wrap;">
        <h1>PR #{pr_num} — {pr_title}</h1>
        <span class="pr-badge {badge_cls}">{badge_label}</span>
      </div>
      <div class="pr-meta">
        <span>Author: <strong style="color:#e2e8f0;">{pr_author}</strong></span>
        <span>Branch: <strong style="color:#e2e8f0;">{head_branch}</strong> &rarr; <strong style="color:#e2e8f0;">{base_branch}</strong></span>
        <span>Target: <strong style="color:#e2e8f0;">{target_url}</strong></span>
        <span>Files Changed: <strong style="color:#e2e8f0;">{len(changed_files)}</strong></span>
        <span>Generated: <strong style="color:#e2e8f0;">{timestamp}</strong></span>
      </div>
      <div class="pr-files">{files_html}</div>
    </div>"""

    steps_html = "\n".join(_render_step_html(i, s) for i, s in enumerate(steps))

    html = PR_REPORT_TEMPLATE.format(
        title=f"PR #{pr_num} Test Report - {pr_title}",
        pr_banner_html=pr_banner_html,
        verdict_html=verdict_html,
        hard_fail_html=hard_fail_html,
        warnings_html=warnings_html,
        required_inputs_html=required_inputs_html,
        route_health_html=route_health_html,
        duration=round(duration_ms, 2),
        total=total,
        passed=passed,
        failed=failed,
        steps_html=steps_html,
    )

    os.makedirs(settings.REPORTS_DIR, exist_ok=True)
    file_path = os.path.join(settings.REPORTS_DIR, f"{report_id}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)

    return ReportMeta(
        id=report_id,
        name=name or f"PR #{pr_num} Test Report",
        test_type="pr",
        status=overall_status,
        total_steps=total,
        passed_steps=passed,
        failed_steps=failed,
        file_path=file_path,
    )
