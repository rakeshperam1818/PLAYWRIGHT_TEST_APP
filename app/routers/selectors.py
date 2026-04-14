"""Selector detection endpoints."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.browser_manager import browser_manager
from app.core.selector_detector import detect_selectors, generate_pom_class, suggest_test_cases
from app.core.store import store

router = APIRouter(prefix="/api/v1/selectors", tags=["selectors"])


class ScanRequest(BaseModel):
    url: str
    session_id: str = "default"


class ScanCurrentRequest(BaseModel):
    session_id: str = "default"


class PomRequest(BaseModel):
    url: str
    class_name: str = "GeneratedPage"
    session_id: str = "default"


@router.post("/scan")
async def scan_selectors(body: ScanRequest):
    session = await browser_manager.get_or_create_session(body.session_id)
    await session.navigate(body.url)
    elements = await detect_selectors(session.page)
    await store.set_elements(body.url, elements)
    return {
        "url": body.url,
        "count": len(elements),
        "elements": [asdict(el) for el in elements],
    }


@router.post("/scan-current")
async def scan_current_page(body: ScanCurrentRequest):
    """Scan locators on whatever page the browser is currently showing."""
    session = await browser_manager.get_or_create_session(body.session_id)
    current_url = session.page.url
    elements = await detect_selectors(session.page)
    await store.set_elements(current_url, elements)
    return {
        "url": current_url,
        "count": len(elements),
        "elements": [asdict(el) for el in elements],
    }


class SuggestRequest(BaseModel):
    session_id: str = "default"


@router.post("/suggest-tests")
async def suggest_tests(body: SuggestRequest):
    """Analyze current page elements and suggest possible test cases."""
    session = await browser_manager.get_or_create_session(body.session_id)
    current_url = session.page.url
    elements = store.detected_elements.get(current_url, [])
    if not elements:
        elements = await detect_selectors(session.page)
        await store.set_elements(current_url, elements)
    suggestions = suggest_test_cases(current_url, elements)
    return {"url": current_url, "suggestions": suggestions}


@router.post("/pom")
async def generate_pom(body: PomRequest):
    elements = store.detected_elements.get(body.url, [])
    if not elements:
        session = await browser_manager.get_or_create_session(body.session_id)
        await session.navigate(body.url)
        elements = await detect_selectors(session.page)
        await store.set_elements(body.url, elements)

    code = generate_pom_class(body.url, elements, body.class_name)
    return {"url": body.url, "class_name": body.class_name, "code": code}
