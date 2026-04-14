"""Manages Playwright browser lifecycle and CDP screencast streaming."""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any, Callable

from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Playwright

from app.config import settings

logger = logging.getLogger(__name__)


class BrowserSession:
    """Represents one browser tab with CDP screencast capability."""

    def __init__(self, page: Page, session_id: str) -> None:
        self.page = page
        self.session_id = session_id
        self.is_casting = False
        self._frame_callbacks: list[Callable] = []
        self._cdp_session = None

    async def start_screencast(self, on_frame: Callable[[str], Any]) -> None:
        if self.is_casting:
            self._frame_callbacks.append(on_frame)
            return
        self._frame_callbacks.append(on_frame)
        self._cdp_session = await self.page.context.new_cdp_session(self.page)

        async def handle_frame(params: dict) -> None:
            frame_data = params.get("data", "")
            session_id = params.get("sessionId", 0)
            for cb in self._frame_callbacks:
                try:
                    await cb(frame_data)
                except Exception:
                    pass
            if self._cdp_session:
                try:
                    await self._cdp_session.send("Page.screencastFrameAck", {"sessionId": session_id})
                except Exception:
                    pass

        self._cdp_session.on("Page.screencastFrame", handle_frame)
        await self._cdp_session.send("Page.startScreencast", {
            "format": "jpeg",
            "quality": 60,
            "maxWidth": settings.DEFAULT_VIEWPORT_WIDTH,
            "maxHeight": settings.DEFAULT_VIEWPORT_HEIGHT,
            "everyNthFrame": 1,
        })
        self.is_casting = True

    async def stop_screencast(self) -> None:
        if not self.is_casting or not self._cdp_session:
            return
        try:
            await self._cdp_session.send("Page.stopScreencast")
            await self._cdp_session.detach()
        except Exception:
            pass
        self.is_casting = False
        self._frame_callbacks.clear()
        self._cdp_session = None

    async def navigate(self, url: str) -> None:
        await self.page.goto(url, wait_until="domcontentloaded", timeout=30000)

    async def screenshot(self) -> str:
        raw = await self.page.screenshot(type="jpeg", quality=80)
        return base64.b64encode(raw).decode()

    async def close(self) -> None:
        await self.stop_screencast()
        try:
            await self.page.close()
        except Exception:
            pass


class BrowserManager:
    """Singleton managing the Playwright instance and browser sessions."""

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        if self._browser:
            return
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=settings.HEADLESS,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        logger.info("Playwright browser started (headless=%s)", settings.HEADLESS)

    async def stop(self) -> None:
        async with self._lock:
            for session in self._sessions.values():
                await session.close()
            self._sessions.clear()
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def create_session(self, session_id: str) -> BrowserSession:
        async with self._lock:
            if session_id in self._sessions:
                return self._sessions[session_id]
            if not self._browser:
                await self.start()
            context: BrowserContext = await self._browser.new_context(
                viewport={
                    "width": settings.DEFAULT_VIEWPORT_WIDTH,
                    "height": settings.DEFAULT_VIEWPORT_HEIGHT,
                },
                ignore_https_errors=True,
            )
            page: Page = await context.new_page()
            session = BrowserSession(page, session_id)
            self._sessions[session_id] = session
            return session

    async def get_session(self, session_id: str) -> BrowserSession | None:
        return self._sessions.get(session_id)

    async def close_session(self, session_id: str) -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            await session.close()
            try:
                await session.page.context.close()
            except Exception:
                pass

    async def get_or_create_session(self, session_id: str) -> BrowserSession:
        session = await self.get_session(session_id)
        if not session:
            session = await self.create_session(session_id)
        return session


browser_manager = BrowserManager()
