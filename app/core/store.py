"""In-memory store for test sessions, results, and detected selectors."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class TestStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass
class StepResult:
    step_index: int
    action: str
    selector: str
    value: str
    status: TestStatus
    screenshot_b64: str = ""
    error: str = ""
    duration_ms: float = 0


@dataclass
class TestRun:
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""
    target_url: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    results: list[StepResult] = field(default_factory=list)
    status: TestStatus = TestStatus.PENDING
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    duration_ms: float = 0
    report_id: str = ""


@dataclass
class APITestRequest:
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    method: str = "GET"
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    body_type: str = "json"
    auth_type: str = "none"
    auth_value: str = ""


@dataclass
class APITestResult:
    request_id: str = ""
    status_code: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    duration_ms: float = 0
    assertions: list[dict[str, Any]] = field(default_factory=list)
    passed: bool = True
    error: str = ""


@dataclass
class APIChainRun:
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""
    requests: list[APITestRequest] = field(default_factory=list)
    results: list[APITestResult] = field(default_factory=list)
    variables: dict[str, str] = field(default_factory=dict)
    status: TestStatus = TestStatus.PENDING
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class DetectedElement:
    tag: str = ""
    text: str = ""
    css_selector: str = ""
    xpath: str = ""
    element_id: str = ""
    classes: list[str] = field(default_factory=list)
    attributes: dict[str, str] = field(default_factory=dict)
    selector_candidates: list[dict[str, Any]] = field(default_factory=list)
    selector_confidence: float = 0.0
    selector_quality: str = "low"
    is_visible: bool = True
    rect: dict[str, float] = field(default_factory=dict)


@dataclass
class ReportMeta:
    id: str = ""
    name: str = ""
    test_type: str = "ui"
    status: TestStatus = TestStatus.PENDING
    total_steps: int = 0
    passed_steps: int = 0
    failed_steps: int = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    file_path: str = ""


@dataclass
class PageCheckResult:
    check_name: str = ""
    passed: bool = True
    details: str = ""
    severity: str = "info"


@dataclass
class PageResult:
    url: str = ""
    page_name: str = ""
    page_type: str = ""
    load_time_ms: float = 0
    screenshot_b64: str = ""
    console_errors: list[str] = field(default_factory=list)
    broken_images: list[str] = field(default_factory=list)
    element_count: int = 0
    form_results: list[PageCheckResult] = field(default_factory=list)
    button_results: list[PageCheckResult] = field(default_factory=list)
    crud_results: list[PageCheckResult] = field(default_factory=list)
    interaction_results: list[PageCheckResult] = field(default_factory=list)
    accessibility_issues: list[PageCheckResult] = field(default_factory=list)
    link_results: list[PageCheckResult] = field(default_factory=list)
    passed: bool = True
    errors: list[str] = field(default_factory=list)


@dataclass
class CrawlResult:
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    start_url: str = ""
    pages_tested: int = 0
    pages_passed: int = 0
    pages_failed: int = 0
    total_issues: int = 0
    critical_issues: int = 0
    page_results: list[PageResult] = field(default_factory=list)
    discovered_urls: list[str] = field(default_factory=list)
    consistency_flags: list[PageCheckResult] = field(default_factory=list)
    duration_ms: float = 0
    video_path: str = ""
    status: TestStatus = TestStatus.PENDING
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class PRAnalysis:
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    enterprise_id: str = ""
    repo_owner: str = ""
    repo_name: str = ""
    pr_number: int = 0
    pr_title: str = ""
    pr_author: str = ""
    base_branch: str = ""
    head_branch: str = ""
    changed_files: list[str] = field(default_factory=list)
    analysis_text: str = ""
    target_url: str = ""
    duration_s: float = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


class Store:
    """Thread-safe in-memory store for the application."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.test_runs: dict[str, TestRun] = {}
        self.api_chain_runs: dict[str, APIChainRun] = {}
        self.detected_elements: dict[str, list[DetectedElement]] = {}
        self.reports: dict[str, ReportMeta] = {}
        self.pr_analyses: dict[str, PRAnalysis] = {}
        self.stats = {
            "total_ui_runs": 0,
            "total_api_runs": 0,
            "passed": 0,
            "failed": 0,
        }

    async def add_test_run(self, run: TestRun) -> TestRun:
        async with self._lock:
            self.test_runs[run.id] = run
            self.stats["total_ui_runs"] += 1
            return run

    async def update_test_run(self, run: TestRun) -> None:
        async with self._lock:
            self.test_runs[run.id] = run

    async def add_api_chain(self, chain: APIChainRun) -> APIChainRun:
        async with self._lock:
            self.api_chain_runs[chain.id] = chain
            self.stats["total_api_runs"] += 1
            return chain

    async def update_api_chain(self, chain: APIChainRun) -> None:
        async with self._lock:
            self.api_chain_runs[chain.id] = chain

    async def add_report(self, report: ReportMeta) -> None:
        async with self._lock:
            self.reports[report.id] = report

    async def set_elements(self, url: str, elements: list[DetectedElement]) -> None:
        async with self._lock:
            self.detected_elements[url] = elements

    async def increment_stat(self, key: str) -> None:
        async with self._lock:
            self.stats[key] = self.stats.get(key, 0) + 1

    async def get_stats(self) -> dict:
        async with self._lock:
            return dict(self.stats)

    async def get_recent_runs(self, limit: int = 20) -> list[dict]:
        async with self._lock:
            ui_runs = [
                {"id": r.id, "name": r.name or f"UI Test {r.id}", "type": "ui",
                 "status": r.status.value, "url": r.target_url, "created_at": r.created_at}
                for r in self.test_runs.values()
            ]
            api_runs = [
                {"id": r.id, "name": r.name or f"API Chain {r.id}", "type": "api",
                 "status": r.status.value, "created_at": r.created_at}
                for r in self.api_chain_runs.values()
            ]
            combined = ui_runs + api_runs
            combined.sort(key=lambda x: x["created_at"], reverse=True)
            return combined[:limit]

    async def add_pr_analysis(self, analysis: PRAnalysis) -> PRAnalysis:
        async with self._lock:
            self.pr_analyses[analysis.id] = analysis
            return analysis

    async def get_pr_analysis(self, analysis_id: str) -> PRAnalysis | None:
        async with self._lock:
            return self.pr_analyses.get(analysis_id)

    async def list_pr_analyses(self, limit: int = 50) -> list[dict]:
        async with self._lock:
            items = [
                {
                    "id": a.id,
                    "pr_number": a.pr_number,
                    "pr_title": a.pr_title,
                    "repo": f"{a.repo_owner}/{a.repo_name}",
                    "duration_s": a.duration_s,
                    "created_at": a.created_at,
                }
                for a in self.pr_analyses.values()
            ]
            items.sort(key=lambda x: x["created_at"], reverse=True)
            return items[:limit]


store = Store()
