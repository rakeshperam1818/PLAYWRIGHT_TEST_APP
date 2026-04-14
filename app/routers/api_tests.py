"""API test execution endpoints."""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.core.api_tester import execute_api_request, run_api_chain
from app.core.report_generator import generate_api_report
from app.core.store import store, APITestRequest, APIChainRun, TestStatus

router = APIRouter(tags=["api-tests"])
templates = Jinja2Templates(directory="app/templates")


class SingleAPIRequest(BaseModel):
    method: str = "GET"
    url: str
    headers: dict[str, str] = {}
    body: str = ""
    body_type: str = "json"
    auth_type: str = "none"
    auth_value: str = ""
    assertions: list[dict[str, Any]] = []


class ChainAPIRequest(BaseModel):
    name: str = ""
    requests: list[dict[str, Any]]
    variables: dict[str, str] = {}


@router.get("/api")
async def api_testing_page(request: Request):
    return templates.TemplateResponse("api_testing.html", {"request": request})


@router.post("/api/v1/api-test")
async def run_single_api_test(body: SingleAPIRequest):
    req = APITestRequest(
        method=body.method,
        url=body.url,
        headers=body.headers,
        body=body.body,
        body_type=body.body_type,
        auth_type=body.auth_type,
        auth_value=body.auth_value,
    )
    t0 = time.perf_counter()
    result, extracted = await execute_api_request(req, assertions=body.assertions)
    duration_ms = (time.perf_counter() - t0) * 1000

    return {
        "status_code": result.status_code,
        "headers": result.headers,
        "body": result.body,
        "duration_ms": round(duration_ms, 2),
        "assertions": result.assertions,
        "passed": result.passed,
        "error": result.error,
        "extracted_variables": extracted,
    }


@router.post("/api/v1/api-chain")
async def run_api_chain_endpoint(body: ChainAPIRequest):
    chain = APIChainRun(
        name=body.name or f"API Chain {uuid.uuid4().hex[:6]}",
        status=TestStatus.RUNNING,
    )
    await store.add_api_chain(chain)

    t0 = time.perf_counter()
    results, variables = await run_api_chain(body.requests, body.variables)
    duration_ms = (time.perf_counter() - t0) * 1000

    chain.results = results
    chain.variables = variables
    chain.status = (
        TestStatus.PASSED if all(r.passed for r in results) else TestStatus.FAILED
    )
    await store.update_api_chain(chain)

    report_meta = generate_api_report(chain.name, results, duration_ms)
    await store.add_report(report_meta)

    if chain.status == TestStatus.PASSED:
        await store.increment_stat("passed")
    else:
        await store.increment_stat("failed")

    return {
        "chain_id": chain.id,
        "status": chain.status.value,
        "report_id": report_meta.id,
        "total_requests": len(results),
        "passed": sum(1 for r in results if r.passed),
        "failed": sum(1 for r in results if not r.passed),
        "duration_ms": round(duration_ms, 2),
        "variables": variables,
        "results": [asdict(r) for r in results],
    }
