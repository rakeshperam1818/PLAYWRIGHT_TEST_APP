"""JSON file-backed config store for Release Notes projects (SharePoint Excel files)."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from app.config import settings


@dataclass
class ReleaseNotesProject:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    project_name: str = ""
    mode: str = "local"  # "local" (openpyxl on OneDrive-synced file) or "graph" (MS Graph API)
    local_path: str = ""  # absolute path to the synced .xlsx file
    drive_item_id: str = ""  # for graph mode
    sheet_name_format: str = "%B %Y"  # e.g. "April 2026"
    enterprise_id: str = ""  # maps to PR Analyser enterprise for GitHub access
    repo_owner: str = ""
    repo_name: str = ""
    # Column mapping (0-indexed): A=0, B=1, ... Set to -1 if column not present
    col_title: int = 0
    col_status: int = 1
    col_release_date: int = 2
    col_description: int = 3
    col_qa_notes: int = 4
    col_review_notes: int = 5
    col_pr_number: int = -1
    col_pr_url: int = -1
    # Status values that mean "done" (case-insensitive)
    done_statuses: str = "Deployed,Testing Completed,Tested"

    def get_col_map(self) -> dict[str, int]:
        return {
            "title": self.col_title,
            "status": self.col_status,
            "release_date": self.col_release_date,
            "description": self.col_description,
            "qa_notes": self.col_qa_notes,
            "review_notes": self.col_review_notes,
            "pr_number": self.col_pr_number,
            "pr_url": self.col_pr_url,
        }

    def get_done_statuses(self) -> list[str]:
        return [s.strip() for s in self.done_statuses.split(",") if s.strip()]


class ReleaseNotesConfigStore:
    """Thread-safe JSON-backed config store for release-notes projects."""

    def __init__(self, config_path: str | None = None) -> None:
        self._lock = asyncio.Lock()
        self._path = config_path or os.path.join(
            settings.DATA_DIR, "release_notes_config.json"
        )
        self.projects: dict[str, ReleaseNotesProject] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for proj_data in data.get("projects", []):
                proj = ReleaseNotesProject(**proj_data)
                self.projects[proj.id] = proj
        except (json.JSONDecodeError, TypeError, KeyError):
            pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        data = {"projects": [asdict(p) for p in self.projects.values()]}
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    async def list_projects(self) -> list[dict[str, Any]]:
        async with self._lock:
            return [asdict(p) for p in self.projects.values()]

    async def get_project(self, project_id: str) -> ReleaseNotesProject | None:
        async with self._lock:
            return self.projects.get(project_id)

    async def get_project_by_index(self, index: int) -> ReleaseNotesProject | None:
        async with self._lock:
            items = list(self.projects.values())
            if 0 <= index < len(items):
                return items[index]
            return None

    async def add_project(self, **kwargs: Any) -> ReleaseNotesProject:
        async with self._lock:
            proj = ReleaseNotesProject(**kwargs)
            self.projects[proj.id] = proj
            self._save()
            return proj

    async def update_project(
        self, project_id: str, **kwargs: Any
    ) -> ReleaseNotesProject | None:
        async with self._lock:
            proj = self.projects.get(project_id)
            if not proj:
                return None
            for key, val in kwargs.items():
                if val is not None and hasattr(proj, key):
                    setattr(proj, key, val)
            self._save()
            return proj

    async def delete_project(self, project_id: str) -> bool:
        async with self._lock:
            if project_id not in self.projects:
                return False
            del self.projects[project_id]
            self._save()
            return True

    def has_projects(self) -> bool:
        return len(self.projects) > 0


rn_config_store = ReleaseNotesConfigStore()
