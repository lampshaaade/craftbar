"""Update check (GitHub releases) and one-click update (download the latest installer, run it with /UPDATE)."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import urllib.request
from pathlib import Path

from . import __version__

log = logging.getLogger("barre")

API_LATEST = "https://api.github.com/repos/lampshaaade/craftbar/releases/latest"
# stable download URL base of the release assets; CRAFTBAR_RELEASE_BASE overrides it (tests, same as bootstrap.ps1)
DEFAULT_RELEASE_BASE = "https://github.com/lampshaaade/craftbar/releases/latest/download"
INSTALLER_NAME = "CraftBar-Setup.exe"
MIN_INSTALLER_SIZE = 1_000_000   # the real installer is ~18 MB: anything smaller is an error page
USER_AGENT = f"CraftBar/{__version__}"


class _RenameError(OSError):
    pass


class UpdateError(Exception):
    """A French, user-facing reason why the update could not start."""


def urlopen_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _parse(v: str):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(v).strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(candidate: str, current: str) -> bool:
    a, b = _parse(candidate), _parse(current)
    return a is not None and b is not None and a > b


def latest_release(fetch=urlopen_json) -> dict | None:
    """{"version", "title", "url"} of the latest release, None on any error (offline, rate limit...)."""
    try:
        d = fetch(API_LATEST)
        tag = str(d["tag_name"])
        if _parse(tag) is None:
            return None
        return {"version": tag.lstrip("v"), "title": str(d.get("name") or tag), "url": str(d.get("html_url") or "")}
    except Exception as e:
        log.info("update check failed: %s", e)
        return None


def is_dev_checkout(repo: Path) -> bool:
    return (Path(repo) / ".git").exists()


def updater_path(paths) -> Path:
    return Path(paths.root) / INSTALLER_NAME


def _installer_url() -> str:
    return (os.environ.get("CRAFTBAR_RELEASE_BASE") or DEFAULT_RELEASE_BASE).rstrip("/") + "/" + INSTALLER_NAME


def _download(url: str, dest: Path, progress=None):
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(done / total, 1.0), "Téléchargement de la mise à jour…")
            if total and done != total:
                raise OSError("fichier incomplet")
        if done < MIN_INSTALLER_SIZE:
            raise OSError("fichier trop petit")
        with open(part, "rb") as f:
            if f.read(2) != b"MZ":
                raise OSError("ce n'est pas un programme Windows")
        if progress:
            progress(1.0, "Téléchargement de la mise à jour…")
        try:
            os.replace(part, dest)
        except OSError as e:
            raise _RenameError(str(e)) from e
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def start_update(paths, progress=None, launch=subprocess.Popen) -> bool:
    """Download the latest installer into <root>\\downloads and run it with /UPDATE (not silent: its
    finish page relaunches CraftBar). Raises UpdateError (French message) if the download fails."""
    dest = Path(paths.root) / "downloads" / INSTALLER_NAME
    try:
        _download(_installer_url(), dest, progress)
    except _RenameError as e:
        raise UpdateError(f"Impossible d'enregistrer l'installateur de mise à jour : {e}") from e
    except Exception as e:
        log.warning("update download failed: %s", e)
        raise UpdateError("Téléchargement de la mise à jour impossible ou invalide : vérifiez la connexion Internet.") from e
    try:
        launch([str(dest), "/UPDATE"])
    except OSError as e:
        log.warning("update launch failed: %s", e)
        raise UpdateError(f"Impossible de lancer l'installateur de mise à jour : {e}") from e
    return True
