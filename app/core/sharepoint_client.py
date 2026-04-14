"""Unified Excel reader/writer supporting local files (openpyxl) and MS Graph API."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPES = ["https://graph.microsoft.com/.default"]

# Default column mapping matching actual SMRF Hub Release Notes structure:
#   A=title, B=status, C=release_date, D=description, E=QA Notes, F=Review Notes
DEFAULT_COL_MAP = {
    "title": 0,
    "status": 1,
    "release_date": 2,
    "description": 3,
    "qa_notes": 4,
    "review_notes": 5,
    "pr_number": -1,   # -1 means column not present
    "pr_url": -1,
}

DEFAULT_DONE_STATUSES = ["deployed", "testing completed"]


def _current_month_sheet_name(fmt: str = "%B %Y") -> str:
    return datetime.now().strftime(fmt)


def _extract_pr_number_from_url(url: str) -> int:
    """Extract the PR number from a GitHub pull-request URL."""
    m = re.search(r'/pull/(\d+)', url)
    return int(m.group(1)) if m else 0


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _parse_items(
    rows: list,
    col_map: dict[str, int],
    done_statuses: list[str],
    start_row: int = 2,
) -> list[dict[str, Any]]:
    """Parse raw row data into structured item dicts."""
    items: list[dict[str, Any]] = []
    done_lower = [s.lower() for s in done_statuses]

    for idx, row in enumerate(rows, start=start_row):
        cells = list(row) if not isinstance(row, list) else row
        max_col = max(v for v in col_map.values() if v >= 0) + 1 if col_map else 7
        cells += [None] * max(0, max_col - len(cells))

        title = _safe_str(cells[col_map["title"]])
        if not title:
            continue

        status_raw = _safe_str(cells[col_map["status"]])
        is_done = status_raw.lower() in done_lower

        pr_number = 0
        pr_url = ""
        if col_map.get("pr_number", -1) >= 0:
            try:
                pr_number = int(float(_safe_str(cells[col_map["pr_number"]])))
            except (ValueError, TypeError):
                pr_number = 0
        if col_map.get("pr_url", -1) >= 0:
            pr_url = _safe_str(cells[col_map["pr_url"]])

        if pr_number == 0 and pr_url:
            pr_number = _extract_pr_number_from_url(pr_url)

        desc = _safe_str(cells[col_map["description"]]) if col_map.get("description", -1) >= 0 else ""
        qa_notes = _safe_str(cells[col_map["qa_notes"]]) if col_map.get("qa_notes", -1) >= 0 else ""

        release_date = ""
        if col_map.get("release_date", -1) >= 0:
            rd = cells[col_map["release_date"]]
            if isinstance(rd, datetime):
                release_date = rd.strftime("%Y-%m-%d")
            elif rd:
                release_date = _safe_str(rd)

        items.append({
            "row": idx,
            "title": title,
            "status": status_raw or "Pending",
            "is_done": is_done,
            "description": desc,
            "qa_notes": qa_notes,
            "release_date": release_date,
            "pr_number": pr_number,
            "pr_url": pr_url,
        })
    return items


# ── Local file mode (openpyxl) ──────────────────────────────────────────

class LocalExcelClient:
    """Read/write an Excel file on the local filesystem (e.g. OneDrive-synced)."""

    @staticmethod
    def _open_workbook(path: str, read_only: bool = True):
        from openpyxl import load_workbook
        return load_workbook(path, read_only=read_only, data_only=True)

    def get_current_month_items(
        self,
        local_path: str,
        sheet_name_format: str = "%B %Y",
        col_map: dict | None = None,
        done_statuses: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        cmap = col_map or DEFAULT_COL_MAP
        dstatus = done_statuses or DEFAULT_DONE_STATUSES
        sheet_name = _current_month_sheet_name(sheet_name_format)

        if not os.path.isfile(local_path):
            logger.warning("Excel file not found: %s", local_path)
            return []

        wb = self._open_workbook(local_path)
        if sheet_name not in wb.sheetnames:
            logger.warning("Sheet '%s' not found in %s. Available: %s",
                           sheet_name, local_path, wb.sheetnames)
            wb.close()
            return []

        ws = wb[sheet_name]
        all_rows = list(ws.iter_rows(min_row=2, values_only=True))
        wb.close()

        return _parse_items(all_rows, cmap, dstatus, start_row=2)

    def mark_complete(
        self,
        local_path: str,
        sheet_name_format: str,
        row: int,
        comment: str | None = None,
        col_map: dict | None = None,
    ) -> bool:
        from openpyxl import load_workbook as lw

        cmap = col_map or DEFAULT_COL_MAP
        sheet_name = _current_month_sheet_name(sheet_name_format)
        wb = lw(local_path)
        if sheet_name not in wb.sheetnames:
            wb.close()
            raise ValueError(f"Sheet '{sheet_name}' not found")

        ws = wb[sheet_name]
        # Update status column (1-indexed for openpyxl)
        ws.cell(row=row, column=cmap["status"] + 1, value="Testing Completed")
        # Update QA notes column with comment
        if comment and cmap.get("qa_notes", -1) >= 0:
            ws.cell(row=row, column=cmap["qa_notes"] + 1, value=comment)
        wb.save(local_path)
        wb.close()
        return True

    def validate_file(self, local_path: str) -> dict[str, Any]:
        """Check if the file exists and return sheet names."""
        if not os.path.isfile(local_path):
            return {"valid": False, "error": "File not found"}
        try:
            wb = self._open_workbook(local_path)
            sheets = wb.sheetnames
            wb.close()
            return {"valid": True, "sheets": sheets}
        except Exception as exc:
            return {"valid": False, "error": str(exc)}


# ── Graph API mode (MS Graph + MSAL) ────────────────────────────────────

class GraphExcelClient:
    """Read/write SharePoint Excel files via Microsoft Graph API."""

    def __init__(self) -> None:
        self._app = None

    @property
    def is_configured(self) -> bool:
        return bool(
            settings.AZURE_TENANT_ID
            and settings.AZURE_CLIENT_ID
            and settings.AZURE_CLIENT_SECRET
            and settings.SHAREPOINT_SITE_ID
        )

    async def get_access_token(self) -> str:
        import msal
        if self._app is None:
            authority = f"https://login.microsoftonline.com/{settings.AZURE_TENANT_ID}"
            self._app = msal.ConfidentialClientApplication(
                client_id=settings.AZURE_CLIENT_ID,
                client_credential=settings.AZURE_CLIENT_SECRET,
                authority=authority,
            )
        result = self._app.acquire_token_for_client(scopes=GRAPH_SCOPES)
        if "access_token" in result:
            return result["access_token"]
        error = result.get("error_description", result.get("error", "Unknown"))
        raise RuntimeError(f"Graph token error: {error}")

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _workbook_url(self, drive_item_id: str) -> str:
        sid = settings.SHAREPOINT_SITE_ID
        return f"{GRAPH_BASE}/sites/{sid}/drive/items/{drive_item_id}/workbook"

    async def get_current_month_items(
        self,
        drive_item_id: str,
        sheet_name_format: str = "%B %Y",
        col_map: dict | None = None,
        done_statuses: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        cmap = col_map or DEFAULT_COL_MAP
        dstatus = done_statuses or DEFAULT_DONE_STATUSES
        sheet_name = _current_month_sheet_name(sheet_name_format)
        token = await self.get_access_token()
        url = (
            f"{self._workbook_url(drive_item_id)}"
            f"/worksheets('{sheet_name}')/usedRange"
        )
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers=self._headers(token))
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            rows = resp.json().get("values", [])

        if len(rows) < 2:
            return []

        return _parse_items(rows[1:], cmap, dstatus, start_row=2)

    async def mark_complete(
        self,
        drive_item_id: str,
        sheet_name_format: str,
        row: int,
        comment: str | None = None,
        col_map: dict | None = None,
    ) -> bool:
        cmap = col_map or DEFAULT_COL_MAP
        sheet_name = _current_month_sheet_name(sheet_name_format)
        token = await self.get_access_token()
        base = self._workbook_url(drive_item_id)
        col_letter_status = chr(ord("A") + cmap["status"])

        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"{base}/worksheets('{sheet_name}')/range(address='{col_letter_status}{row}')"
            resp = await client.patch(
                url,
                headers=self._headers(token),
                content=json.dumps({"values": [["Testing Completed"]]}),
            )
            resp.raise_for_status()

            if comment and cmap.get("qa_notes", -1) >= 0:
                col_letter_qa = chr(ord("A") + cmap["qa_notes"])
                url2 = f"{base}/worksheets('{sheet_name}')/range(address='{col_letter_qa}{row}')"
                resp = await client.patch(
                    url2,
                    headers=self._headers(token),
                    content=json.dumps({"values": [[comment]]}),
                )
                resp.raise_for_status()

        return True


# ── Singletons ───────────────────────────────────────────────────────────

local_client = LocalExcelClient()
graph_client = GraphExcelClient()
