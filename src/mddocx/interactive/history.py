from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from ..output import atomic_write_bytes


@dataclass(slots=True)
class RecentDocument:
    source: str
    output: str
    action: str
    workspace: str
    created_at: str
    settings: dict[str, Any]


@dataclass(slots=True)
class ShellPreferences:
    initialized: bool = False
    allow_remote_resources: bool = True


def state_directory() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "mddocx"
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "mddocx"
    return Path.home() / ".local" / "state" / "mddocx"


def recent_path() -> Path:
    return state_directory() / "recent.json"


def repl_history_path() -> Path:
    return state_directory() / "shell-history.txt"


def preferences_path() -> Path:
    return state_directory() / "preferences.json"


def load_shell_preferences() -> ShellPreferences:
    try:
        raw = json.loads(preferences_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ShellPreferences()
    if not isinstance(raw, dict):
        return ShellPreferences()
    return ShellPreferences(
        initialized=bool(raw.get("initialized", False)),
        allow_remote_resources=bool(raw.get("allow_remote_resources", True)),
    )


def save_shell_preferences(preferences: ShellPreferences) -> None:
    """Persist non-sensitive shell choices without ever blocking shell startup."""
    path = preferences_path()
    try:
        atomic_write_bytes(
            path, json.dumps(asdict(preferences), indent=2, ensure_ascii=False).encode("utf-8")
        )
    except OSError:
        return


def load_recent(limit: int = 20) -> list[RecentDocument]:
    path = recent_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    if not isinstance(raw, list):
        return []
    items: list[RecentDocument] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        if any(
            not isinstance(item.get(key), str) or not item[key].strip()
            for key in ("source", "output")
        ):
            continue
        try:
            items.append(
                RecentDocument(
                    source=item["source"],
                    output=item["output"],
                    action=str(item.get("action", "render")),
                    workspace=str(item.get("workspace", "")),
                    created_at=str(item.get("created_at", "")),
                    settings=dict(item.get("settings") or {}),
                )
            )
        except (TypeError, ValueError):
            continue
    return items[: max(0, limit)]


def add_recent(
    *,
    source: Path,
    output: Path,
    action: str,
    workspace: Path,
    settings: dict[str, Any] | None = None,
    limit: int = 30,
) -> None:
    """Persist paths/settings only. Never persist document content."""
    entry = RecentDocument(
        source=str(source.resolve()),
        output=str(output.resolve()),
        action=action,
        workspace=str(workspace.resolve()),
        created_at=datetime.now(timezone.utc).isoformat(),
        settings=dict(settings or {}),
    )
    existing = load_recent(limit=limit)
    key = (entry.source.casefold(), entry.output.casefold(), entry.action)
    kept = [x for x in existing if (x.source.casefold(), x.output.casefold(), x.action) != key]
    payload = [asdict(entry), *(asdict(x) for x in kept[: max(0, limit - 1)])]
    path = recent_path()
    try:
        atomic_write_bytes(path, json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
    except OSError:
        # Recent history is a convenience feature and must never make rendering fail.
        return
