"""UI test execution endpoints."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.config import settings
from app.core.browser_manager import browser_manager
from app.core.test_runner import run_test_steps, auto_smoke_test
from app.core.report_generator import generate_ui_report, generate_full_e2e_report
from app.core.full_app_crawler import crawl_and_test
from app.core.store import store, TestRun, TestStatus
from app.routers.websocket import broadcast_progress

router = APIRouter(tags=["ui-tests"])

_active_e2e: dict[str, asyncio.Event] = {}
templates = Jinja2Templates(directory="app/templates")


class RunTestRequest(BaseModel):
    name: str = ""
    target_url: str
    session_id: str = "default"
    steps: list[dict[str, Any]]
    stop_on_failure: bool = False


class SmokeTestRequest(BaseModel):
    target_url: str
    session_id: str = "default"
    name: str = ""


class FullE2ERequest(BaseModel):
    start_url: str
    max_pages: int = 200
    test_forms: bool = True
    test_buttons: bool = True
    skip_first_navigate: bool = False
    session_id: str = "default"


class OtpLoginRequest(BaseModel):
    login_url: str
    email: str
    customer: str = ""
    session_id: str = "default"


class OtpVerifyRequest(BaseModel):
    otp_code: str
    session_id: str = "default"


@router.get("/ui")
async def ui_testing_page(request: Request):
    return templates.TemplateResponse("ui_testing.html", {"request": request})


@router.get("/api/v1/current-url")
async def get_current_url(session_id: str = "default"):
    session = await browser_manager.get_or_create_session(session_id)
    return {"url": session.page.url}


@router.post("/api/v1/run")
async def run_ui_test(body: RunTestRequest):
    session = await browser_manager.get_or_create_session(body.session_id)
    run = TestRun(
        name=body.name or f"UI Test {uuid.uuid4().hex[:6]}",
        target_url=body.target_url,
        steps=body.steps,
        status=TestStatus.RUNNING,
    )
    await store.add_test_run(run)

    t0 = time.perf_counter()
    results = await run_test_steps(
        session.page, body.steps, stop_on_failure=body.stop_on_failure,
    )
    duration_ms = (time.perf_counter() - t0) * 1000

    run.results = results
    run.duration_ms = round(duration_ms, 2)
    run.status = (
        TestStatus.PASSED
        if all(r.status == TestStatus.PASSED for r in results)
        else TestStatus.FAILED
    )

    report_meta = generate_ui_report(run.name, body.target_url, results, duration_ms)
    run.report_id = report_meta.id
    await store.update_test_run(run)
    await store.add_report(report_meta)

    if run.status == TestStatus.PASSED:
        await store.increment_stat("passed")
    else:
        await store.increment_stat("failed")

    return {
        "run_id": run.id,
        "status": run.status.value,
        "report_id": report_meta.id,
        "total_steps": len(results),
        "passed": sum(1 for r in results if r.status == TestStatus.PASSED),
        "failed": sum(1 for r in results if r.status != TestStatus.PASSED),
        "duration_ms": run.duration_ms,
        "results": [asdict(r) for r in results],
    }


@router.post("/api/v1/smoke-test")
async def run_smoke_test(body: SmokeTestRequest):
    session = await browser_manager.get_or_create_session(body.session_id)
    await session.navigate(body.target_url)
    steps = await auto_smoke_test(session.page, body.target_url)

    run = TestRun(
        name=body.name or f"Smoke Test {uuid.uuid4().hex[:6]}",
        target_url=body.target_url,
        steps=steps,
        status=TestStatus.RUNNING,
    )
    await store.add_test_run(run)

    t0 = time.perf_counter()
    results = await run_test_steps(session.page, steps)
    duration_ms = (time.perf_counter() - t0) * 1000

    run.results = results
    run.duration_ms = round(duration_ms, 2)
    run.status = (
        TestStatus.PASSED
        if all(r.status == TestStatus.PASSED for r in results)
        else TestStatus.FAILED
    )

    report_meta = generate_ui_report(run.name, body.target_url, results, duration_ms)
    run.report_id = report_meta.id
    await store.update_test_run(run)
    await store.add_report(report_meta)

    return {
        "run_id": run.id,
        "status": run.status.value,
        "report_id": report_meta.id,
        "steps_generated": len(steps),
        "total_steps": len(results),
        "passed": sum(1 for r in results if r.status == TestStatus.PASSED),
        "failed": sum(1 for r in results if r.status != TestStatus.PASSED),
        "duration_ms": run.duration_ms,
    }


@router.post("/api/v1/full-e2e")
async def run_full_e2e(body: FullE2ERequest):
    import os
    session = await browser_manager.get_or_create_session(body.session_id)

    video_path = os.path.join(settings.REPORTS_DIR, f"e2e_{uuid.uuid4().hex[:8]}.webm")
    os.makedirs(settings.REPORTS_DIR, exist_ok=True)

    cancel_event = asyncio.Event()
    _active_e2e[body.session_id] = cancel_event

    async def on_progress(data: dict) -> None:
        await broadcast_progress(body.session_id, data)

    try:
        crawl_result = await crawl_and_test(
            page=session.page,
            start_url=body.start_url,
            max_pages=body.max_pages,
            test_forms=body.test_forms,
            test_buttons=body.test_buttons,
            skip_first_navigate=body.skip_first_navigate,
            on_progress=on_progress,
            video_path=video_path,
            cancel_event=cancel_event,
        )
    finally:
        _active_e2e.pop(body.session_id, None)

    report_meta = generate_full_e2e_report(crawl_result)
    await store.add_report(report_meta)
    await store.add_test_run(TestRun(
        name=f"Full E2E - {body.start_url}",
        target_url=body.start_url,
        status=crawl_result.status,
        duration_ms=crawl_result.duration_ms,
        report_id=report_meta.id,
    ))

    if crawl_result.status == TestStatus.PASSED:
        await store.increment_stat("passed")
    elif crawl_result.status == TestStatus.FAILED:
        await store.increment_stat("failed")

    return {
        "status": crawl_result.status.value,
        "report_id": report_meta.id,
        "pages_tested": crawl_result.pages_tested,
        "pages_passed": crawl_result.pages_passed,
        "pages_failed": crawl_result.pages_failed,
        "total_issues": crawl_result.total_issues,
        "critical_issues": crawl_result.critical_issues,
        "discovered_urls": crawl_result.discovered_urls,
        "duration_ms": crawl_result.duration_ms,
        "video_path": crawl_result.video_path,
    }


@router.post("/api/v1/full-e2e/stop")
async def stop_full_e2e(session_id: str = "default"):
    event = _active_e2e.get(session_id)
    if not event:
        return {"status": "not_running", "message": "No active E2E test for this session"}
    event.set()
    return {"status": "stopping", "message": "Stop signal sent, generating partial report..."}


@router.post("/api/v1/otp-login")
async def otp_login(body: OtpLoginRequest):
    """Navigate to login page, fill email and customer fields, and submit.

    Uses heuristics to find common login form patterns: email/username inputs,
    customer/org/tenant inputs, and submit buttons.
    """
    import asyncio
    session = await browser_manager.get_or_create_session(body.session_id)
    page = session.page

    await page.goto(body.login_url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_load_state("networkidle", timeout=15000)

    EMAIL_SELECTORS = [
        'input[type="email"]',
        'input[name*="email" i]',
        'input[id*="email" i]',
        'input[placeholder*="email" i]',
        'input[name*="user" i]',
        'input[id*="user" i]',
        'input[placeholder*="user" i]',
        'input[name*="login" i]',
    ]
    email_filled = False
    for sel in EMAIL_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=1000):
                await loc.fill(body.email, timeout=3000)
                email_filled = True
                break
        except Exception:
            continue

    toolbar_hidden = False
    try:
        hide_loc = page.locator("#flHideToolBarButton").first
        if await hide_loc.is_visible(timeout=3000):
            await hide_loc.click(timeout=5000)
            toolbar_hidden = True
            await asyncio.sleep(0.5)
    except Exception:
        pass

    CUSTOMER_SELECTORS = [
        'input[name*="customer" i]',
        'input[id*="customer" i]',
        'input[placeholder*="customer" i]',
        'input[name*="tenant" i]',
        'input[id*="tenant" i]',
        'input[name*="org" i]',
        'input[id*="org" i]',
        'input[placeholder*="organization" i]',
        'input[name*="company" i]',
        'input[id*="company" i]',
        'input[placeholder*="company" i]',
        'input[name*="domain" i]',
        'input[placeholder*="domain" i]',
    ]
    customer_filled = False
    if body.customer:
        for sel in CUSTOMER_SELECTORS:
            try:
                loc = page.locator(sel).first
                if await loc.is_visible(timeout=1000):
                    await loc.fill(body.customer, timeout=3000)
                    customer_filled = True
                    break
            except Exception:
                continue

    SUBMIT_SELECTORS = [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Sign in")',
        'button:has-text("Log in")',
        'button:has-text("Login")',
        'button:has-text("Continue")',
        'button:has-text("Next")',
        'button:has-text("Submit")',
        'button:has-text("Send")',
        'button:has-text("Send OTP")',
        'button:has-text("Get OTP")',
        'button:has-text("Request OTP")',
    ]
    submitted = False
    for sel in SUBMIT_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=1000):
                await loc.click(timeout=3000)
                submitted = True
                break
        except Exception:
            continue

    await asyncio.sleep(2)

    return {
        "status": "otp_required" if submitted else "submit_not_found",
        "email_filled": email_filled,
        "customer_filled": customer_filled,
        "toolbar_hidden": toolbar_hidden,
        "submitted": submitted,
        "current_url": page.url,
        "message": "Credentials submitted, waiting for OTP" if submitted else "Could not find submit button. Check the live browser.",
    }


@router.post("/api/v1/otp-verify")
async def otp_verify(body: OtpVerifyRequest):
    """Fill the OTP code into the current page and submit."""
    import asyncio
    session = await browser_manager.get_or_create_session(body.session_id)
    page = session.page

    OTP_SELECTORS = [
        'input[name*="otp" i]',
        'input[id*="otp" i]',
        'input[placeholder*="otp" i]',
        'input[name*="code" i]',
        'input[id*="code" i]',
        'input[placeholder*="code" i]',
        'input[name*="verification" i]',
        'input[placeholder*="verification" i]',
        'input[name*="token" i]',
        'input[placeholder*="enter code" i]',
        'input[type="tel"]:not([name*="phone"])',
        'input[inputmode="numeric"]',
        'input[autocomplete="one-time-code"]',
    ]

    otp_filled = False
    for sel in OTP_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=1000):
                await loc.fill(body.otp_code, timeout=3000)
                otp_filled = True
                break
        except Exception:
            continue

    if not otp_filled:
        try:
            visible_inputs = page.locator('input:visible')
            count = await visible_inputs.count()
            for i in range(count):
                inp = visible_inputs.nth(i)
                inp_type = await inp.get_attribute("type") or "text"
                if inp_type in ("text", "tel", "number", "password"):
                    val = await inp.input_value()
                    if not val:
                        await inp.fill(body.otp_code, timeout=3000)
                        otp_filled = True
                        break
        except Exception:
            pass

    VERIFY_SELECTORS = [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Verify")',
        'button:has-text("Submit")',
        'button:has-text("Confirm")',
        'button:has-text("Sign in")',
        'button:has-text("Log in")',
        'button:has-text("Continue")',
        'button:has-text("Validate")',
    ]
    submitted = False
    for sel in VERIFY_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=1000):
                await loc.click(timeout=3000)
                submitted = True
                break
        except Exception:
            continue

    await asyncio.sleep(3)

    return {
        "status": "logged_in" if submitted else "verify_not_found",
        "otp_filled": otp_filled,
        "submitted": submitted,
        "current_url": page.url,
        "message": "OTP verified successfully" if submitted else "Could not find verify button. Check the live browser.",
    }
