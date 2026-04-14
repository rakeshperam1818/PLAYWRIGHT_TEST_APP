"""JSON file-based persistent config store for GitHub enterprises and repos."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from app.config import settings


@dataclass
class RepoConfig:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    owner: str = ""
    name: str = ""


@dataclass
class EnterpriseConfig:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = ""
    github_api_url: str = "https://api.github.com"
    token_env_var: str = ""
    repos: list[RepoConfig] = field(default_factory=list)


class PRConfigStore:
    """Thread-safe JSON-backed config store for enterprises and repos."""

    def __init__(self, config_path: str | None = None) -> None:
        self._lock = asyncio.Lock()
        self._path = config_path or os.path.join(settings.DATA_DIR, "pr_config.json")
        self.enterprises: dict[str, EnterpriseConfig] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for ent_data in data.get("enterprises", []):
                repos = [RepoConfig(**r) for r in ent_data.pop("repos", [])]
                ent = EnterpriseConfig(**ent_data, repos=repos)
                self.enterprises[ent.id] = ent
        except (json.JSONDecodeError, TypeError, KeyError):
            pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        data = {
            "enterprises": [asdict(e) for e in self.enterprises.values()]
        }
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    async def list_enterprises(self) -> list[dict[str, Any]]:
        async with self._lock:
            return [asdict(e) for e in self.enterprises.values()]

    async def get_enterprise(self, enterprise_id: str) -> EnterpriseConfig | None:
        async with self._lock:
            return self.enterprises.get(enterprise_id)

    async def add_enterprise(
        self, name: str, github_api_url: str, token_env_var: str
    ) -> EnterpriseConfig:
        async with self._lock:
            ent = EnterpriseConfig(
                name=name,
                github_api_url=github_api_url,
                token_env_var=token_env_var,
            )
            self.enterprises[ent.id] = ent
            self._save()
            return ent

    async def update_enterprise(
        self, enterprise_id: str, **kwargs: Any
    ) -> EnterpriseConfig | None:
        async with self._lock:
            ent = self.enterprises.get(enterprise_id)
            if not ent:
                return None
            for key in ("name", "github_api_url", "token_env_var"):
                if key in kwargs and kwargs[key] is not None:
                    setattr(ent, key, kwargs[key])
            self._save()
            return ent

    async def delete_enterprise(self, enterprise_id: str) -> bool:
        async with self._lock:
            if enterprise_id not in self.enterprises:
                return False
            del self.enterprises[enterprise_id]
            self._save()
            return True

    async def add_repo(
        self, enterprise_id: str, owner: str, name: str
    ) -> RepoConfig | None:
        async with self._lock:
            ent = self.enterprises.get(enterprise_id)
            if not ent:
                return None
            repo = RepoConfig(owner=owner, name=name)
            ent.repos.append(repo)
            self._save()
            return repo

    async def delete_repo(self, enterprise_id: str, repo_id: str) -> bool:
        async with self._lock:
            ent = self.enterprises.get(enterprise_id)
            if not ent:
                return False
            original_len = len(ent.repos)
            ent.repos = [r for r in ent.repos if r.id != repo_id]
            if len(ent.repos) == original_len:
                return False
            self._save()
            return True

    def get_token(self, enterprise_id: str) -> str | None:
        ent = self.enterprises.get(enterprise_id)
        if not ent:
            return None
        return os.getenv(ent.token_env_var, "")


pr_config_store = PRConfigStore()
