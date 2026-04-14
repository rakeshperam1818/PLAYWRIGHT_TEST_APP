"""AWS Bedrock integration for PR analysis using Claude."""

from __future__ import annotations

import json
import os
import re
from typing import Any, AsyncGenerator

import boto3

from app.config import settings

_PROMPTS_DIR = os.path.join(os.path.dirname(__file__), "prompts")


def _read_prompt(name: str) -> str:
    path = os.path.join(_PROMPTS_DIR, name)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _get_bedrock_client():
    return boto3.client(
        "bedrock-runtime",
        region_name=settings.AWS_DEFAULT_REGION,
    )


async def analyse_pr(
    pr_data: dict[str, Any],
    pr_files: list[dict[str, Any]],
    repo_tree: list[dict[str, Any]],
    file_contents: dict[str, str] | None = None,
) -> AsyncGenerator[str, None]:
    """Stream PR analysis from Bedrock Claude.

    Yields text chunks as they arrive from the model.
    """
    system_prompt = _read_prompt("pr_analysis.txt")

    tree_summary = "\n".join(
        item["path"]
        for item in repo_tree
        if item.get("type") == "blob"
        and any(
            item["path"].endswith(ext)
            for ext in (
                ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".jinja",
                ".jinja2", ".css", ".vue", ".rb", ".java", ".go",
            )
        )
    )[:30000]

    files_context = ""
    for f in pr_files:
        files_context += f"\n### {f.get('filename', '?')} ({f.get('status', '?')}, +{f.get('additions', 0)} -{f.get('deletions', 0)})\n"
        patch = f.get("patch", "")
        if patch:
            files_context += f"```diff\n{patch[:5000]}\n```\n"

    full_contents_section = ""
    if file_contents:
        for path, content in file_contents.items():
            full_contents_section += f"\n### Full file: {path}\n```\n{content[:8000]}\n```\n"

    user_message = f"""## PR Details
- **Title**: {pr_data.get('title', 'N/A')}
- **Number**: #{pr_data.get('number', '?')}
- **Author**: {pr_data.get('user', {}).get('login', '?')}
- **Base**: {pr_data.get('base', {}).get('ref', '?')} <- **Head**: {pr_data.get('head', {}).get('ref', '?')}
- **Description**: {(pr_data.get('body') or 'No description')[:2000]}

## Changed Files ({len(pr_files)} files)
{files_context}

## Repository File Tree (source files)
```
{tree_summary}
```

{full_contents_section}

Analyze this PR following the system instructions. Produce the output in the STRICT format specified."""

    client = _get_bedrock_client()
    model_id = settings.AWS_BEDROCK_MODEL_ID

    request_body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 8192,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_message}],
        "temperature": 0.2,
    }

    response = client.invoke_model_with_response_stream(
        modelId=model_id,
        body=json.dumps(request_body),
        contentType="application/json",
    )

    stream = response.get("body")
    if stream:
        for event in stream:
            chunk = event.get("chunk")
            if chunk:
                payload = json.loads(chunk["bytes"].decode("utf-8"))
                if payload.get("type") == "content_block_delta":
                    text = payload.get("delta", {}).get("text", "")
                    if text:
                        yield text


def _extract_routes(analysis_text: str) -> list[str]:
    """Dynamically extract route paths from the analysis text.

    Looks for patterns like /path, /path/subpath, /path/{param} that appear
    in analysis tables, route decorators, or prose.  De-duplicates and returns
    a sorted list.
    """
    raw = re.findall(r'(?<!\w)(/[a-zA-Z0-9_\-/{}]+)', analysis_text)
    seen: set[str] = set()
    routes: list[str] = []
    for r in raw:
        r = r.rstrip("/")
        if not r or r in seen:
            continue
        # Skip file-system paths (containing dots like .py, .js, .html)
        if re.search(r'\.\w{1,5}$', r):
            continue
        seen.add(r)
        routes.append(r)
    return sorted(routes)


async def generate_playwright_steps(
    analysis_text: str,
    target_url: str,
) -> AsyncGenerator[str, None]:
    """Stream Playwright step generation from analysis results."""
    system_prompt = _read_prompt("generate_tests.txt")

    base_url = target_url.rstrip("/")
    routes = _extract_routes(analysis_text)

    routes_section = ""
    if routes:
        route_lines = "\n".join(
            f"  - {base_url}{route}" for route in routes
        )
        routes_section = (
            f"\n## Discovered Routes (use these as navigate URLs)\n"
            f"{route_lines}\n"
        )

    user_message = f"""## Target Application Base URL
{base_url}
{routes_section}
## PR Analysis Results
{analysis_text}

Generate executable Playwright test steps as specified in the system instructions.
Use the Target Application Base URL above combined with route paths from the analysis to build full navigate URLs.
Remember: "navigate" action value MUST be a full URL starting with http:// or https://. "navigate" selector MUST be empty."""

    client = _get_bedrock_client()
    model_id = settings.AWS_BEDROCK_MODEL_ID

    request_body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 8192,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_message}],
        "temperature": 0.1,
    }

    response = client.invoke_model_with_response_stream(
        modelId=model_id,
        body=json.dumps(request_body),
        contentType="application/json",
    )

    stream = response.get("body")
    if stream:
        for event in stream:
            chunk = event.get("chunk")
            if chunk:
                payload = json.loads(chunk["bytes"].decode("utf-8"))
                if payload.get("type") == "content_block_delta":
                    text = payload.get("delta", {}).get("text", "")
                    if text:
                        yield text


def extract_test_plan_json(analysis_text: str) -> dict | None:
    """Extract the TEST_PLAN_JSON block from analysis output."""
    marker = "```test_plan_json"
    start = analysis_text.find(marker)
    if start == -1:
        return None
    start += len(marker)
    end = analysis_text.find("```", start)
    if end == -1:
        return None
    try:
        return json.loads(analysis_text[start:end].strip())
    except json.JSONDecodeError:
        return None


async def generate_smart_steps(
    analysis_text: str,
    target_url: str,
    page_selectors: str,
) -> AsyncGenerator[str, None]:
    """Generate test steps using real DOM selectors scanned from live pages.

    Unlike generate_playwright_steps, this function receives actual selectors
    from page_scanner and instructs the LLM to use ONLY those selectors.
    """
    system_prompt = _read_prompt("generate_tests_smart.txt")

    base_url = target_url.rstrip("/")

    test_plan = extract_test_plan_json(analysis_text)
    test_plan_section = ""
    if test_plan:
        test_plan_section = (
            f"\n## Structured Test Plan (from PR analysis)\n"
            f"```json\n{json.dumps(test_plan, indent=2)}\n```\n"
        )
    else:
        routes = _extract_routes(analysis_text)
        if routes:
            route_lines = "\n".join(f"  - {base_url}{r}" for r in routes)
            test_plan_section = (
                f"\n## Discovered Routes\n{route_lines}\n"
                f"\n## PR Analysis (use to determine what to test)\n"
                f"{analysis_text[:6000]}\n"
            )

    user_message = f"""## Target Application Base URL
{base_url}
{test_plan_section}
## Real DOM Elements (scanned from the live application)
{page_selectors}

Generate executable Playwright test steps using ONLY the CSS selectors listed above.
Do NOT invent selectors. If no matching element is found for a test interaction, skip it.
Prioritize selectors with higher confidence/score metadata and include page-identity + copy assertions for each impacted route.
Output ONLY a valid JSON array."""

    client = _get_bedrock_client()
    model_id = settings.AWS_BEDROCK_MODEL_ID

    request_body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 8192,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_message}],
        "temperature": 0.05,
    }

    response = client.invoke_model_with_response_stream(
        modelId=model_id,
        body=json.dumps(request_body),
        contentType="application/json",
    )

    stream = response.get("body")
    if stream:
        for event in stream:
            chunk = event.get("chunk")
            if chunk:
                payload = json.loads(chunk["bytes"].decode("utf-8"))
                if payload.get("type") == "content_block_delta":
                    text = payload.get("delta", {}).get("text", "")
                    if text:
                        yield text
