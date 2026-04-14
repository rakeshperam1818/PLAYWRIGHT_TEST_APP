"""API test engine with httpx, assertions, variable interpolation, and chaining."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx
from jsonpath_ng import parse as jsonpath_parse

from app.core.store import APITestRequest, APITestResult, TestStatus

logger = logging.getLogger(__name__)


def interpolate_variables(text: str, variables: dict[str, str]) -> str:
    def replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        return variables.get(key, match.group(0))
    return re.sub(r"\{\{(.+?)\}\}", replacer, text)


async def execute_api_request(
    request: APITestRequest,
    variables: dict[str, str] | None = None,
    assertions: list[dict[str, Any]] | None = None,
) -> tuple[APITestResult, dict[str, str]]:
    variables = variables or {}
    assertions = assertions or []
    extracted_vars: dict[str, str] = {}

    url = interpolate_variables(request.url, variables)
    headers = {k: interpolate_variables(v, variables) for k, v in request.headers.items()}
    body_str = interpolate_variables(request.body, variables)

    if request.auth_type == "bearer":
        token = interpolate_variables(request.auth_value, variables)
        headers["Authorization"] = f"Bearer {token}"
    elif request.auth_type == "basic":
        headers["Authorization"] = f"Basic {interpolate_variables(request.auth_value, variables)}"

    body_data: Any = None
    if body_str and request.method.upper() in ("POST", "PUT", "PATCH"):
        if request.body_type == "json":
            try:
                body_data = json.loads(body_str)
            except json.JSONDecodeError:
                body_data = body_str
        else:
            body_data = body_str

    result = APITestResult(request_id=request.id)
    t0 = time.perf_counter()

    try:
        async with httpx.AsyncClient(timeout=30.0, verify=False) as client:
            kwargs: dict[str, Any] = {"headers": headers}
            if body_data is not None:
                if request.body_type == "json" and isinstance(body_data, (dict, list)):
                    kwargs["json"] = body_data
                else:
                    kwargs["content"] = str(body_data)

            response = await client.request(request.method.upper(), url, **kwargs)

        result.status_code = response.status_code
        result.headers = dict(response.headers)
        try:
            result.body = response.text
        except Exception:
            result.body = str(response.content)
        result.duration_ms = round((time.perf_counter() - t0) * 1000, 2)

        assertion_results = _run_assertions(response, assertions)
        result.assertions = assertion_results
        result.passed = all(a["passed"] for a in assertion_results)

        for assertion in assertions:
            if assertion.get("extract_var"):
                var_name = assertion["extract_var"]
                jp = assertion.get("json_path", "")
                if jp:
                    try:
                        body_json = response.json()
                        matches = jsonpath_parse(jp).find(body_json)
                        if matches:
                            extracted_vars[var_name] = str(matches[0].value)
                    except Exception:
                        pass

    except httpx.RequestError as e:
        result.error = f"Request error: {e}"
        result.passed = False
        result.duration_ms = round((time.perf_counter() - t0) * 1000, 2)
    except Exception as e:
        result.error = str(e)
        result.passed = False
        result.duration_ms = round((time.perf_counter() - t0) * 1000, 2)

    return result, extracted_vars


def _run_assertions(response: httpx.Response, assertions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for assertion in assertions:
        a_type = assertion.get("type", "")
        expected = assertion.get("expected", "")
        passed = False
        actual = ""

        try:
            if a_type == "status_code":
                actual = str(response.status_code)
                passed = str(response.status_code) == str(expected)

            elif a_type == "body_contains":
                actual = "(body)"
                passed = expected in response.text

            elif a_type == "header_exists":
                actual = str(expected in response.headers)
                passed = expected.lower() in {k.lower() for k in response.headers}

            elif a_type == "json_path":
                jp = assertion.get("json_path", "")
                body_json = response.json()
                matches = jsonpath_parse(jp).find(body_json)
                actual = str(matches[0].value) if matches else "(no match)"
                passed = actual == str(expected) if expected else bool(matches)

            elif a_type == "response_time":
                actual = f"{response.elapsed.total_seconds() * 1000:.0f}ms"
                passed = response.elapsed.total_seconds() * 1000 <= float(expected)

        except Exception as e:
            actual = f"Error: {e}"

        results.append({
            "type": a_type,
            "expected": expected,
            "actual": actual,
            "passed": passed,
        })

    return results


async def run_api_chain(
    requests: list[dict[str, Any]],
    initial_variables: dict[str, str] | None = None,
) -> tuple[list[APITestResult], dict[str, str]]:
    variables = dict(initial_variables or {})
    results: list[APITestResult] = []

    for req_data in requests:
        request = APITestRequest(
            id=req_data.get("id", ""),
            method=req_data.get("method", "GET"),
            url=req_data.get("url", ""),
            headers=req_data.get("headers", {}),
            body=req_data.get("body", ""),
            body_type=req_data.get("body_type", "json"),
            auth_type=req_data.get("auth_type", "none"),
            auth_value=req_data.get("auth_value", ""),
        )
        assertions = req_data.get("assertions", [])
        result, extracted = await execute_api_request(request, variables, assertions)
        variables.update(extracted)
        results.append(result)

        if not result.passed:
            break

    return results, variables
