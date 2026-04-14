"""Settings page and enterprise/repo CRUD endpoints."""

from __future__ import annotations

import os
from dataclasses import asdict

import httpx
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.core.pr_config_store import pr_config_store

router = APIRouter(tags=["settings"])
templates = Jinja2Templates(directory="app/templates")


class EnterpriseCreate(BaseModel):
    name: str
    github_api_url: str = "https://api.github.com"
    token_env_var: str = ""


class EnterpriseUpdate(BaseModel):
    name: str | None = None
    github_api_url: str | None = None
    token_env_var: str | None = None


class RepoCreate(BaseModel):
    owner: str
    name: str


class TestConnectionRequest(BaseModel):
    enterprise_id: str | None = None
    github_api_url: str | None = None
    token_env_var: str | None = None


@router.get("/settings")
async def settings_page(request: Request):
    return templates.TemplateResponse("settings.html", {"request": request})


@router.get("/api/v1/settings/enterprises")
async def list_enterprises():
    enterprises = await pr_config_store.list_enterprises()
    return {"enterprises": enterprises}


@router.post("/api/v1/settings/enterprises")
async def add_enterprise(body: EnterpriseCreate):
    ent = await pr_config_store.add_enterprise(
        name=body.name,
        github_api_url=body.github_api_url,
        token_env_var=body.token_env_var,
    )
    return {"enterprise": asdict(ent)}


@router.put("/api/v1/settings/enterprises/{enterprise_id}")
async def update_enterprise(enterprise_id: str, body: EnterpriseUpdate):
    ent = await pr_config_store.update_enterprise(
        enterprise_id, **body.model_dump(exclude_none=True)
    )
    if not ent:
        return {"error": "Enterprise not found"}
    return {"enterprise": asdict(ent)}


@router.delete("/api/v1/settings/enterprises/{enterprise_id}")
async def delete_enterprise(enterprise_id: str):
    ok = await pr_config_store.delete_enterprise(enterprise_id)
    if not ok:
        return {"error": "Enterprise not found"}
    return {"deleted": True}


@router.post("/api/v1/settings/enterprises/{enterprise_id}/repos")
async def add_repo(enterprise_id: str, body: RepoCreate):
    repo = await pr_config_store.add_repo(enterprise_id, body.owner, body.name)
    if not repo:
        return {"error": "Enterprise not found"}
    return {"repo": asdict(repo)}


@router.delete(
    "/api/v1/settings/enterprises/{enterprise_id}/repos/{repo_id}"
)
async def delete_repo(enterprise_id: str, repo_id: str):
    ok = await pr_config_store.delete_repo(enterprise_id, repo_id)
    if not ok:
        return {"error": "Repo not found"}
    return {"deleted": True}


@router.get("/api/v1/settings/aws-info")
async def aws_info():
    from app.config import settings as app_settings
    return {
        "region": app_settings.AWS_DEFAULT_REGION,
        "model_id": app_settings.AWS_BEDROCK_MODEL_ID,
    }


@router.post("/api/v1/settings/test-connection")
async def test_connection(body: TestConnectionRequest):
    if body.enterprise_id:
        ent = await pr_config_store.get_enterprise(body.enterprise_id)
        if not ent:
            return {"connected": False, "error": "Enterprise not found"}
        api_url = ent.github_api_url
        token = os.getenv(ent.token_env_var, "")
    else:
        api_url = body.github_api_url or "https://api.github.com"
        token = os.getenv(body.token_env_var or "", "")

    if not token:
        return {
            "connected": False,
            "error": f"Token environment variable is not set or empty",
        }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{api_url.rstrip('/')}/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
            )
        if resp.status_code == 200:
            user_data = resp.json()
            return {
                "connected": True,
                "user": user_data.get("login", "unknown"),
                "scopes": resp.headers.get("x-oauth-scopes", ""),
            }
        return {
            "connected": False,
            "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
        }
    except httpx.RequestError as exc:
        return {"connected": False, "error": str(exc)}
