"""Release Notes Tracker — reads from local Excel or SharePoint, integrates with PR Analyser."""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.release_notes_config_store import rn_config_store, ReleaseNotesProject
from app.core.sharepoint_client import local_client, graph_client

logger = logging.getLogger(__name__)
router = APIRouter(tags=["release-notes"])


class CompleteRequest(BaseModel):
    comment: str = ""


class TestAndCompleteRequest(BaseModel):
    enterprise_id: str
    repo_owner: str
    repo_name: str
    pr_number: int


class ProjectCreate(BaseModel):
    project_name: str
    mode: str = "local"
    local_path: str = ""
    drive_item_id: str = ""
    sheet_name_format: str = "%B %Y"
    enterprise_id: str = ""
    repo_owner: str = ""
    repo_name: str = ""
    col_pr_number: int = -1
    col_pr_url: int = -1


class ProjectUpdate(BaseModel):
    project_name: str | None = None
    mode: str | None = None
    local_path: str | None = None
    drive_item_id: str | None = None
    sheet_name_format: str | None = None
    enterprise_id: str | None = None
    repo_owner: str | None = None
    repo_name: str | None = None
    col_pr_number: int | None = None
    col_pr_url: int | None = None


# ── Helpers ──────────────────────────────────────────────────────────────

async def _get_items(proj: ReleaseNotesProject) -> list[dict[str, Any]]:
    col_map = proj.get_col_map()
    done_statuses = proj.get_done_statuses()
    if proj.mode == "local":
        return local_client.get_current_month_items(
            proj.local_path, proj.sheet_name_format, col_map, done_statuses
        )
    else:
        return await graph_client.get_current_month_items(
            proj.drive_item_id, proj.sheet_name_format, col_map, done_statuses
        )


async def _mark_complete(
    proj: ReleaseNotesProject, row: int, comment: str
) -> bool:
    col_map = proj.get_col_map()
    if proj.mode == "local":
        return local_client.mark_complete(
            proj.local_path, proj.sheet_name_format, row, comment, col_map
        )
    else:
        return await graph_client.mark_complete(
            proj.drive_item_id, proj.sheet_name_format, row, comment, col_map
        )


def _summarise(items: list[dict[str, Any]]) -> dict[str, int]:
    total = len(items)
    completed = sum(1 for i in items if i.get("is_done", False))
    return {"total": total, "completed": completed, "pending": total - completed}


# ── Data endpoints ───────────────────────────────────────────────────────

@router.get("/api/v1/release-notes/summary")
async def get_summary():
    """Return current-month counts for every configured project."""
    projects = await rn_config_store.list_projects()
    if not projects:
        return {"configured": False, "projects": []}

    result = []
    for idx, proj_dict in enumerate(projects):
        proj = ReleaseNotesProject(**proj_dict)
        try:
            items = await _get_items(proj)
            summary = _summarise(items)
        except Exception as exc:
            logger.exception("Error fetching release notes for %s", proj.project_name)
            summary = {"total": 0, "completed": 0, "pending": 0, "error": str(exc)}

        result.append({
            "index": idx,
            "id": proj.id,
            "project_name": proj.project_name,
            "enterprise_id": proj.enterprise_id,
            "repo_owner": proj.repo_owner,
            "repo_name": proj.repo_name,
            **summary,
        })

    month_label = datetime.now().strftime("%B %Y")
    return {"configured": True, "month": month_label, "projects": result}


@router.get("/api/v1/release-notes/{project_index}/items")
async def get_items(project_index: int):
    """Return the detailed item list for a project's current-month sheet."""
    proj = await rn_config_store.get_project_by_index(project_index)
    if not proj:
        return {"error": "Invalid project index"}

    try:
        items = await _get_items(proj)
    except Exception as exc:
        logger.exception("Error fetching items for %s", proj.project_name)
        return {"error": str(exc), "items": []}

    return {
        "project_name": proj.project_name,
        "enterprise_id": proj.enterprise_id,
        "repo_owner": proj.repo_owner,
        "repo_name": proj.repo_name,
        "items": items,
    }


@router.post("/api/v1/release-notes/{project_index}/items/{row}/complete")
async def mark_item_complete(project_index: int, row: int, body: CompleteRequest):
    """Mark a release-note item as complete and write a comment back to Excel."""
    proj = await rn_config_store.get_project_by_index(project_index)
    if not proj:
        return {"error": "Invalid project index"}

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    comment = body.comment or f"Tested via PR Analyser on {timestamp}"

    try:
        await _mark_complete(proj, row, comment)
    except Exception as exc:
        logger.exception("Error marking item complete")
        return {"error": str(exc)}

    return {"success": True, "row": row, "status": "Testing Completed", "comment": comment}


@router.post("/api/v1/release-notes/{project_index}/items/{row}/test")
async def test_and_complete(
    project_index: int, row: int, body: TestAndCompleteRequest
):
    """Trigger PR Analyser for the given PR, then mark the row complete."""
    from app.routers.pr_analyser import analyse_pr, AnalyseRequest

    analysis_req = AnalyseRequest(
        enterprise_id=body.enterprise_id,
        repo_owner=body.repo_owner,
        repo_name=body.repo_name,
        pr_number=body.pr_number,
    )

    result = await analyse_pr(analysis_req)
    if "error" in result:
        return result

    proj = await rn_config_store.get_project_by_index(project_index)
    if not proj:
        return {"error": "Invalid project index"}

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    comment = (
        f"Tested via PR Analyser on {timestamp} | "
        f"Analysis ID: {result.get('analysis_id', 'N/A')} | "
        f"Duration: {result.get('duration_s', 0)}s"
    )

    try:
        await _mark_complete(proj, row, comment)
    except Exception as exc:
        logger.exception("Error marking item complete after analysis")
        return {
            "analysis_id": result.get("analysis_id"),
            "analysis_text": result.get("analysis_text", ""),
            "excel_error": str(exc),
        }

    return {
        "success": True,
        "analysis_id": result.get("analysis_id"),
        "pr_title": result.get("pr_title", ""),
        "duration_s": result.get("duration_s", 0),
        "comment": comment,
    }


# ── Settings CRUD for release-notes projects ────────────────────────────

@router.get("/api/v1/release-notes/projects")
async def list_projects():
    projects = await rn_config_store.list_projects()
    return {"projects": projects}


@router.post("/api/v1/release-notes/projects")
async def add_project(body: ProjectCreate):
    proj = await rn_config_store.add_project(**body.model_dump())
    return {"project": asdict(proj)}


@router.put("/api/v1/release-notes/projects/{project_id}")
async def update_project(project_id: str, body: ProjectUpdate):
    proj = await rn_config_store.update_project(
        project_id, **body.model_dump(exclude_none=True)
    )
    if not proj:
        return {"error": "Project not found"}
    return {"project": asdict(proj)}


@router.delete("/api/v1/release-notes/projects/{project_id}")
async def delete_project(project_id: str):
    ok = await rn_config_store.delete_project(project_id)
    if not ok:
        return {"error": "Project not found"}
    return {"deleted": True}


@router.post("/api/v1/release-notes/validate-file")
async def validate_file(body: dict):
    """Check if a local Excel file exists and return its sheet names."""
    path = body.get("path", "")
    if not path:
        return {"valid": False, "error": "No path provided"}
    result = local_client.validate_file(path)
    return result
