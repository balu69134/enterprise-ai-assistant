"""Google Drive API client supporting Docs, Sheets, Slides, PDFs, Office files, and changes."""

from __future__ import annotations

from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

GOOGLE_EXPORT_MIME = {
    "application/vnd.google-apps.document": ("text/plain", ".txt"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("text/plain", ".txt"),
}

SUPPORTED_BINARY_EXT = {".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv", ".json", ".yaml", ".yml"}


def fetch_drive_files(
    creds: Credentials,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch Google Drive files (with incremental changes + deletions when cursor exists)."""
    service = build("drive", "v3", credentials=creds, cache_discovery=False)
    start_token_res = service.changes().getStartPageToken().execute()
    latest_token = start_token_res.get("startPageToken") or cursor

    files_meta: list[dict[str, Any]] = []
    deleted_ids: list[str] = []

    if cursor:
        try:
            page_token: str | None = cursor
            while page_token and len(files_meta) < limit:
                chg = (
                    service.changes()
                    .list(
                        pageToken=page_token,
                        fields="nextPageToken,newStartPageToken,changes(fileId,removed,file(id,name,mimeType,webViewLink,trashed,parents,modifiedTime))",
                    )
                    .execute()
                )
                for item in chg.get("changes") or []:
                    fobj = item.get("file") or {}
                    if item.get("removed") or fobj.get("trashed"):
                        if item.get("fileId"):
                            deleted_ids.append(item["fileId"])
                    elif fobj:
                        files_meta.append(fobj)
                latest_token = chg.get("newStartPageToken") or latest_token
                page_token = chg.get("nextPageToken")
        except Exception:
            cursor = None

    if not cursor:
        res = (
            service.files()
            .list(
                q="trashed = false and mimeType != 'application/vnd.google-apps.folder'",
                pageSize=min(limit, 50),
                orderBy="modifiedTime desc",
                fields="files(id,name,mimeType,webViewLink,parents,modifiedTime)",
            )
            .execute()
        )
        files_meta = res.get("files") or []

    downloaded: list[dict[str, Any]] = []
    for fobj in files_meta[:limit]:
        mime = fobj.get("mimeType", "")
        name = fobj.get("name", "Untitled")
        raw_bytes = b""
        effective_name = name

        try:
            if mime in GOOGLE_EXPORT_MIME:
                export_mime, suffix = GOOGLE_EXPORT_MIME[mime]
                raw_bytes = service.files().export(fileId=fobj["id"], mimeType=export_mime).execute()
                if not effective_name.lower().endswith(suffix):
                    effective_name = f"{effective_name}{suffix}"
            elif any(name.lower().endswith(ext) for ext in SUPPORTED_BINARY_EXT):
                raw_bytes = service.files().get_media(fileId=fobj["id"]).execute()
            else:
                continue
        except Exception:
            continue

        if raw_bytes:
            downloaded.append(
                {
                    "meta": fobj,
                    "effective_name": effective_name,
                    "bytes": raw_bytes,
                }
            )

    return {
        "files": downloaded,
        "deleted_ids": list(dict.fromkeys(deleted_ids)),
        "next_cursor": latest_token,
    }
