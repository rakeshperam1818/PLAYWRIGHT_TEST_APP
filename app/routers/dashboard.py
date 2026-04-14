"""Dashboard page route."""

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates

from app.core.store import store

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/")
async def dashboard(request: Request):
    stats = await store.get_stats()
    recent_runs = await store.get_recent_runs(limit=15)
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "stats": stats,
        "recent_runs": recent_runs,
    })
