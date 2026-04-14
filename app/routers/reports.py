"""Report viewing endpoints."""

from __future__ import annotations

import os
from dataclasses import asdict

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.core.store import store

router = APIRouter(tags=["reports"])
templates = Jinja2Templates(directory="app/templates")


@router.get("/reports")
async def reports_page(request: Request):
    reports_list = [asdict(r) for r in store.reports.values()]
    reports_list.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return templates.TemplateResponse("reports.html", {
        "request": request,
        "reports": reports_list,
    })


@router.get("/api/v1/reports")
async def list_reports():
    reports_list = [asdict(r) for r in store.reports.values()]
    reports_list.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"reports": reports_list}


@router.get("/api/v1/reports/{report_id}")
async def get_report(report_id: str):
    meta = store.reports.get(report_id)
    if not meta:
        return {"error": "Report not found"}
    return asdict(meta)


@router.get("/reports/view/{report_id}")
async def view_report_html(report_id: str):
    meta = store.reports.get(report_id)
    if not meta or not os.path.exists(meta.file_path):
        return HTMLResponse("<h1>Report not found</h1>", status_code=404)
    with open(meta.file_path, "r", encoding="utf-8") as f:
        html = f.read()
    return HTMLResponse(html)


@router.get("/reports/download/{report_id}")
async def download_report(report_id: str):
    meta = store.reports.get(report_id)
    if not meta or not os.path.exists(meta.file_path):
        return HTMLResponse("<h1>Report not found</h1>", status_code=404)
    return FileResponse(
        meta.file_path,
        media_type="text/html",
        filename=f"report-{report_id}.html",
    )
