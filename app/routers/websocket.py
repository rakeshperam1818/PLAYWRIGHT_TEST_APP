"""WebSocket endpoints for live browser frame streaming and test progress."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.browser_manager import browser_manager

logger = logging.getLogger(__name__)
router = APIRouter()

_progress_connections: dict[str, list[WebSocket]] = {}
_progress_lock = asyncio.Lock()


async def broadcast_progress(session_id: str, data: dict) -> None:
    async with _progress_lock:
        sockets = list(_progress_connections.get(session_id, []))
    for ws in sockets:
        try:
            await ws.send_json(data)
        except Exception:
            pass


@router.websocket("/ws/browser/{session_id}")
async def browser_stream(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = await browser_manager.get_or_create_session(session_id)

    async def send_frame(frame_data: str):
        try:
            await websocket.send_json({"type": "frame", "data": frame_data})
        except Exception:
            pass

    await session.start_screencast(send_frame)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            action = msg.get("action")

            if action == "navigate":
                url = msg.get("url", "")
                if url:
                    try:
                        await session.navigate(url)
                        await websocket.send_json({"type": "navigated", "url": url})
                    except Exception as e:
                        await websocket.send_json({"type": "error", "message": str(e)})

            elif action == "screenshot":
                try:
                    b64 = await session.screenshot()
                    await websocket.send_json({"type": "screenshot", "data": b64})
                except Exception as e:
                    await websocket.send_json({"type": "error", "message": str(e)})

            elif action == "stop":
                break

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected for session %s", session_id)
    finally:
        await session.stop_screencast()


@router.websocket("/ws/test-run/{session_id}")
async def test_run_stream(websocket: WebSocket, session_id: str):
    """WebSocket for streaming E2E test progress to the frontend."""
    await websocket.accept()
    async with _progress_lock:
        _progress_connections.setdefault(session_id, []).append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        async with _progress_lock:
            conns = _progress_connections.get(session_id, [])
            if websocket in conns:
                conns.remove(websocket)
