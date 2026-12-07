"""System status, native OS path picker, Settings (including Life Domains), and Storage switcher/migration."""

from __future__ import annotations

import json
import os
import string
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from lifescribe.classify.rules import CONTENT_TYPES, SOURCE_PLATFORMS
from lifescribe.db.repositories.items import VALID_PRIVACY_LABELS
from lifescribe.db.repositories.sources import VALID_DELETE_POLICIES
from lifescribe.extractors.registry import get_capabilities

router = APIRouter(prefix="/api", tags=["settings-storage"])


class StorageTargetRequest(BaseModel):
    target_dir: str = Field(min_length=1, max_length=4096)


class SettingsUpdateRequest(BaseModel):
    generate_thumbnails: bool | None = None
    use_exiftool: bool | None = None
    default_privacy_label: str | None = None
    scan_hidden_files: bool | None = None
    auto_watch_enabled: bool | None = None
    watch_debounce_seconds: float | None = Field(default=None, ge=0.2, le=30.0)
    auto_scan_on_startup: bool | None = None
    default_delete_policy: str | None = None
    mass_delete_guard_threshold: int | None = Field(default=None, ge=0, le=100000)


class DomainsUpdateRequest(BaseModel):
    domains: list[str] = Field(min_length=1, max_length=200)


class DomainRenameRequest(BaseModel):
    old_name: str = Field(min_length=1, max_length=80)
    new_name: str = Field(min_length=1, max_length=80)


class ManagedTagEntry(BaseModel):
    tag_type: str = Field(default="keyword", max_length=40)
    value: str = Field(min_length=1, max_length=120)


class ManagedTagsUpdateRequest(BaseModel):
    tags: list[ManagedTagEntry] = Field(default_factory=list, max_length=500)


class TagRenameRequest(BaseModel):
    old_value: str = Field(min_length=1, max_length=120)
    new_value: str = Field(min_length=1, max_length=120)
    tag_type: str | None = Field(default=None, max_length=40)
    new_tag_type: str | None = Field(default=None, max_length=40)


class TagDeleteRequest(BaseModel):
    value: str = Field(min_length=1, max_length=120)
    tag_type: str | None = Field(default=None, max_length=40)
    remove_from_items: bool = False


class TagBulkMergeRequest(BaseModel):
    source_tags: list[ManagedTagEntry] = Field(min_length=1, max_length=200)
    target_value: str = Field(min_length=1, max_length=120)
    target_tag_type: str = Field(default="keyword", max_length=40)


class TagBulkDeleteRequest(BaseModel):
    tags: list[ManagedTagEntry] = Field(min_length=1, max_length=200)
    remove_from_items: bool = True


class BrowseRequest(BaseModel):
    mode: str = Field(default="folder", pattern="^(folder|file)$")
    initial_dir: str | None = Field(default=None, max_length=4096)
    title: str | None = Field(default=None, max_length=200)


_TK_PICKER_SCRIPT = """
import json, sys, tkinter as tk
from tkinter import filedialog

mode = sys.argv[1]
initial_dir = sys.argv[2] or None
title = sys.argv[3] or ("Select Folder" if mode == "folder" else "Select File")

root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
root.update()
if mode == "folder":
    selected = filedialog.askdirectory(title=title, initialdir=initial_dir, mustexist=False)
else:
    selected = filedialog.askopenfilename(title=title, initialdir=initial_dir)
root.destroy()
print(json.dumps({"path": selected or None}))
"""


def _list_roots_and_shortcuts() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    drives: list[dict[str, str]] = []
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(root):
                drives.append({"name": f"{letter}:\\", "path": root})
    else:
        drives.append({"name": "/", "path": "/"})

    shortcuts: list[dict[str, str]] = []
    home = Path.home()
    candidates = [
        ("Home", home),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
        ("Downloads", home / "Downloads"),
    ]
    if sys.platform == "win32":
        candidates.extend(
            [
                ("D:\\My Data", Path(r"D:\My Data")),
                ("Vault", Path(r"D:\My Data\Vault")),
                ("App Data", Path(r"D:\My Data\App Data")),
            ]
        )
    seen: set[str] = set()
    for label, p in candidates:
        try:
            if p.is_dir():
                rp = str(p.resolve())
                if rp.lower() not in seen:
                    seen.add(rp.lower())
                    shortcuts.append({"name": label, "path": rp})
        except OSError:
            continue
    return drives, shortcuts


@router.get("/system/fs")
def browse_filesystem(
    path: str = Query("", max_length=4096),
    folders_only: bool = False,
) -> dict[str, Any]:
    """List local directories (and optionally files) for the unified in-app Browse modal."""
    drives, shortcuts = _list_roots_and_shortcuts()

    if not path.strip():
        default_dir = shortcuts[0]["path"] if shortcuts else (drives[0]["path"] if drives else "")
        target = Path(default_dir) if default_dir else Path.home()
    else:
        target = Path(path).expanduser()
        if target.is_file():
            target = target.parent
        if not target.exists():
            # Walk up to nearest existing parent so typing a new folder still lands cleanly
            for parent in target.parents:
                if parent.is_dir():
                    target = parent
                    break
            else:
                raise ValueError(f"Directory does not exist: {path}")

    resolved = target.resolve()
    parent_path = str(resolved.parent) if resolved.parent != resolved else None

    folders: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    access_warning: str | None = None

    try:
        with os.scandir(resolved) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith(".") or name in ("$RECYCLE.BIN", "System Volume Information"):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append({"name": name, "path": str(Path(entry.path)), "is_dir": True})
                    elif not folders_only and entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        files.append(
                            {
                                "name": name,
                                "path": str(Path(entry.path)),
                                "is_dir": False,
                                "size": int(st.st_size),
                                "extension": Path(name).suffix.lower(),
                            }
                        )
                except OSError:
                    continue
    except PermissionError:
        access_warning = f"Permission denied reading {resolved}"
    except OSError as exc:
        access_warning = f"Could not read directory: {exc}"

    folders.sort(key=lambda e: e["name"].lower())
    files.sort(key=lambda e: e["name"].lower())

    # Build breadcrumb segments
    breadcrumbs: list[dict[str, str]] = []
    cur = resolved
    chain: list[Path] = [cur]
    while cur.parent != cur:
        cur = cur.parent
        chain.append(cur)
    for p in reversed(chain):
        breadcrumbs.append({"name": p.name or str(p), "path": str(p)})

    return {
        "current_path": str(resolved),
        "parent_path": parent_path,
        "breadcrumbs": breadcrumbs,
        "drives": drives,
        "shortcuts": shortcuts,
        "folders": folders[:500],
        "files": files[:500],
        "warning": access_warning,
    }


@router.post("/system/browse")
def browse_local_path(body: BrowseRequest) -> dict[str, Any]:
    """Open the native OS folder or file picker on the local machine without copying any files."""
    init_dir = ""
    if body.initial_dir:
        p = Path(body.initial_dir).expanduser()
        if p.is_file():
            init_dir = str(p.parent)
        elif p.is_dir():
            init_dir = str(p)
        elif p.parent.is_dir():
            init_dir = str(p.parent)

    title = body.title or ("Select Folder for LifeScribe Archive" if body.mode == "folder" else "Select File for LifeScribe Archive")
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _TK_PICKER_SCRIPT, body.mode, init_dir, title],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"path": None, "cancelled": True}
    except OSError as exc:
        raise ValueError(f"Native folder/file picker unavailable on this host: {exc}") from None

    if proc.returncode != 0:
        raise ValueError(
            "Native folder/file picker is unavailable in this environment (e.g. headless session). "
            "Enter the path manually."
        )

    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        return {"path": None, "cancelled": True}
    try:
        payload = json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"path": None, "cancelled": True}

    raw_path = payload.get("path")
    if not raw_path:
        return {"path": None, "cancelled": True}
    resolved = str(Path(raw_path).expanduser().resolve())
    return {"path": resolved, "cancelled": False}


@router.get("/system/status")
def system_status(request: Request) -> dict[str, Any]:
    rt = request.app.state.runtime
    facets = rt.items.get_facets()
    return {
        "app": "LifeScribe Archive",
        "version": "0.4.0",
        "phase": 4,
        "lan_auth_enabled": bool(getattr(request.app.state, "lan_token", "")),
        "storage": rt.storage.to_dict(),
        "totals": facets["totals"],
        "capabilities": get_capabilities(),
        "taxonomy": {
            "domains": rt.settings.get_domains(),
            "managed_tags": rt.settings.get_managed_tags(),
            "content_types": list(CONTENT_TYPES),
            "source_platforms": list(SOURCE_PLATFORMS),
            "privacy_labels": list(VALID_PRIVACY_LABELS),
        },
    }


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    rt = request.app.state.runtime
    return {
        "settings": rt.settings.get_all(),
        "domains": rt.settings.get_domains(),
        "tags": rt.settings.get_tags_overview(),
        "storage": rt.storage.to_dict(),
        "capabilities": get_capabilities(),
    }


@router.put("/settings")
def update_settings(request: Request, body: SettingsUpdateRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    patch: dict[str, Any] = {}
    for key in (
        "generate_thumbnails",
        "use_exiftool",
        "default_privacy_label",
        "scan_hidden_files",
        "auto_watch_enabled",
        "watch_debounce_seconds",
        "auto_scan_on_startup",
        "default_delete_policy",
        "mass_delete_guard_threshold",
    ):
        if key in body.model_fields_set and getattr(body, key) is not None:
            val = getattr(body, key)
            if key == "default_privacy_label" and val not in VALID_PRIVACY_LABELS:
                raise ValueError(f"Invalid privacy label: {val}")
            if key == "default_delete_policy" and val not in VALID_DELETE_POLICIES:
                raise ValueError(f"Invalid delete policy: {val}")
            patch[key] = val
    updated = rt.settings.set_many(patch) if patch else rt.settings.get_all()
    if any(k in patch for k in ("auto_watch_enabled", "watch_debounce_seconds", "scan_hidden_files")):
        rt.watcher.reload_config()
    return {
        "settings": updated,
        "domains": rt.settings.get_domains(),
        "storage": rt.storage.to_dict(),
        "capabilities": get_capabilities(),
    }


@router.get("/settings/domains")
def list_domains(request: Request) -> dict[str, Any]:
    return {"domains": request.app.state.runtime.settings.get_domains()}


@router.put("/settings/domains")
def replace_domains(request: Request, body: DomainsUpdateRequest) -> dict[str, Any]:
    domains = request.app.state.runtime.settings.save_domains(body.domains)
    return {"domains": domains}


@router.post("/settings/domains/rename")
def rename_domain(request: Request, body: DomainRenameRequest) -> dict[str, Any]:
    return request.app.state.runtime.settings.rename_domain(body.old_name, body.new_name)


@router.post("/settings/domains/reset")
def reset_domains(request: Request) -> dict[str, Any]:
    domains = request.app.state.runtime.settings.reset_domains()
    return {"domains": domains}


@router.get("/settings/tags")
def get_tags(
    request: Request,
    q: str = Query("", max_length=200),
    tag_type: str | None = None,
    sort: str = Query("count_desc", pattern="^(count_desc|alpha_asc)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=200),
) -> dict[str, Any]:
    return request.app.state.runtime.settings.get_tags_overview(
        q=q,
        tag_type=tag_type,
        sort=sort,
        offset=offset,
        limit=limit,
    )


@router.put("/settings/tags")
def replace_managed_tags(request: Request, body: ManagedTagsUpdateRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    rt.settings.save_managed_tags([t.model_dump() for t in body.tags])
    return rt.settings.get_tags_overview()


@router.post("/settings/tags/rename")
def rename_tag(request: Request, body: TagRenameRequest) -> dict[str, Any]:
    return request.app.state.runtime.settings.rename_or_merge_tag(
        body.old_value,
        body.new_value,
        tag_type=body.tag_type,
        new_tag_type=body.new_tag_type,
    )


@router.post("/settings/tags/delete")
def delete_tag(request: Request, body: TagDeleteRequest) -> dict[str, Any]:
    return request.app.state.runtime.settings.delete_tag(
        body.value,
        tag_type=body.tag_type,
        remove_from_items=body.remove_from_items,
    )


@router.post("/settings/tags/bulk-merge")
def bulk_merge_tags(request: Request, body: TagBulkMergeRequest) -> dict[str, Any]:
    return request.app.state.runtime.settings.bulk_merge_tags(
        [t.model_dump() for t in body.source_tags],
        target_value=body.target_value,
        target_tag_type=body.target_tag_type,
    )


@router.post("/settings/tags/bulk-delete")
def bulk_delete_tags(request: Request, body: TagBulkDeleteRequest) -> dict[str, Any]:
    return request.app.state.runtime.settings.bulk_delete_tags(
        [t.model_dump() for t in body.tags],
        remove_from_items=body.remove_from_items,
    )


@router.get("/storage")
def get_storage(request: Request) -> dict[str, Any]:
    rt = request.app.state.runtime
    return {
        "storage": rt.storage.to_dict(),
        "migrations": rt.db.applied_migrations(),
    }


@router.post("/storage/setup")
def confirm_first_run_storage(request: Request, body: StorageTargetRequest) -> dict[str, Any]:
    """Confirm or choose initial data_dir on first run and persist bootstrap.json."""
    rt = request.app.state.runtime
    new_cfg = rt.switch_storage(body.target_dir)
    return {
        "mode": "setup",
        "storage": new_cfg.to_dict(),
        "migrations": rt.db.applied_migrations(),
    }


@router.post("/storage/switch")
def switch_storage_directory(request: Request, body: StorageTargetRequest) -> dict[str, Any]:
    """Mode 1: Switch to an existing compatible data_dir (or initialize an empty one)."""
    rt = request.app.state.runtime
    new_cfg = rt.switch_storage(body.target_dir)
    return {
        "mode": "switch",
        "storage": new_cfg.to_dict(),
        "migrations": rt.db.applied_migrations(),
    }


@router.post("/storage/migrate")
def migrate_storage_directory(request: Request, body: StorageTargetRequest) -> dict[str, Any]:
    """Mode 2: Pause workers, WAL-checkpoint, copy data, verify SHA-256, update bootstrap.json, reload."""
    rt = request.app.state.runtime
    new_cfg, summary = rt.migrate_storage(body.target_dir)
    return {
        "mode": "migrate",
        "storage": new_cfg.to_dict(),
        "migration": summary,
        "migrations": rt.db.applied_migrations(),
    }
