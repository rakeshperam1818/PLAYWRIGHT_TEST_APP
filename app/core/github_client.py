"""Async GitHub REST API client using httpx."""

from __future__ import annotations

import base64
from typing import Any

import httpx


class GitHubClient:
    """Lightweight async wrapper around the GitHub REST API."""

    def __init__(
        self, token: str, base_url: str = "https://api.github.com"
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers,
            timeout=30.0,
        )

    async def fetch_pr_details(
        self, owner: str, repo: str, pr_number: int
    ) -> dict[str, Any]:
        async with self._client() as c:
            resp = await c.get(f"/repos/{owner}/{repo}/pulls/{pr_number}")
            resp.raise_for_status()
            return resp.json()

    async def fetch_pr_files(
        self, owner: str, repo: str, pr_number: int
    ) -> list[dict[str, Any]]:
        """Return changed files with patches. Handles pagination."""
        files: list[dict[str, Any]] = []
        page = 1
        async with self._client() as c:
            while True:
                resp = await c.get(
                    f"/repos/{owner}/{repo}/pulls/{pr_number}/files",
                    params={"per_page": 100, "page": page},
                )
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break
                files.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
        return files

    async def fetch_pr_commits(
        self, owner: str, repo: str, pr_number: int
    ) -> list[dict[str, Any]]:
        async with self._client() as c:
            resp = await c.get(
                f"/repos/{owner}/{repo}/pulls/{pr_number}/commits",
                params={"per_page": 100},
            )
            resp.raise_for_status()
            return resp.json()

    async def fetch_repo_tree(
        self, owner: str, repo: str, branch: str = "main"
    ) -> list[dict[str, Any]]:
        async with self._client() as c:
            resp = await c.get(
                f"/repos/{owner}/{repo}/git/trees/{branch}",
                params={"recursive": "1"},
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("tree", [])

    async def fetch_file_content(
        self, owner: str, repo: str, path: str, ref: str = "main"
    ) -> str:
        async with self._client() as c:
            resp = await c.get(
                f"/repos/{owner}/{repo}/contents/{path}",
                params={"ref": ref},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("encoding") == "base64":
                return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            return data.get("content", "")

    async def post_pr_comment(
        self, owner: str, repo: str, pr_number: int, body: str
    ) -> dict[str, Any]:
        async with self._client() as c:
            resp = await c.post(
                f"/repos/{owner}/{repo}/issues/{pr_number}/comments",
                json={"body": body},
            )
            resp.raise_for_status()
            return resp.json()

    async def fetch_pr_comments(
        self, owner: str, repo: str, pr_number: int
    ) -> list[dict[str, Any]]:
        async with self._client() as c:
            resp = await c.get(
                f"/repos/{owner}/{repo}/pulls/{pr_number}/comments",
                params={"per_page": 100},
            )
            resp.raise_for_status()
            return resp.json()
