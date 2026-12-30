"""Read-only GitHub Releases update check.

MTCO does not self-update or download executables silently: unsigned automatic
updates would weaken the project's integrity posture.  This module only asks
the public GitHub releases API for the latest version and returns links; the
user downloads and verifies a release manually.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from mtco import __version__
from mtco.core.errors import MtcoError
from mtco.core.logging_config import get_logger

log = get_logger(__name__)

DEFAULT_REPO = "urwurw-code/MTCO"


class UpdateCheckError(MtcoError):
    """The update check could not be completed."""


@dataclass(slots=True)
class UpdateInfo:
    current_version: str
    latest_version: str
    update_available: bool
    release_url: str = ""
    published_at: str = ""
    notes: str = ""
    assets: list[dict[str, Any]] = field(default_factory=list)


def _version_tuple(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", str(value or ""))
    if not numbers:
        raise UpdateCheckError(f"Некорректная версия: {value!r}")
    return tuple(int(item) for item in numbers[:4])


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True when candidate is a strictly newer dotted version."""
    return _version_tuple(candidate) > _version_tuple(current)


def check_for_updates(
    repo: str = DEFAULT_REPO, *, current_version: str = __version__, timeout: float = 8.0,
) -> UpdateInfo:
    """Query the latest public release.  Never downloads an executable."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MTCO/{__version__} update-check",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise UpdateCheckError(f"Не удалось проверить обновления: {exc}") from exc
    if not isinstance(payload, dict):
        raise UpdateCheckError("GitHub API вернул неожиданный ответ.")
    tag = str(payload.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    if not latest:
        raise UpdateCheckError("В последнем релизе не указана версия.")
    try:
        available = is_newer_version(latest, current_version)
    except UpdateCheckError:
        available = False
    assets = []
    for asset in payload.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        assets.append({
            "name": str(asset.get("name") or ""),
            "size": asset.get("size"),
            "download_url": str(asset.get("browser_download_url") or ""),
            "sha256": str(asset.get("digest") or ""),
        })
    return UpdateInfo(
        current_version=str(current_version),
        latest_version=latest,
        update_available=available,
        release_url=str(payload.get("html_url") or ""),
        published_at=str(payload.get("published_at") or ""),
        notes=str(payload.get("body") or "")[:4000],
        assets=assets,
    )
