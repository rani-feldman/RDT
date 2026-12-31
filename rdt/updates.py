"""Is there a newer RDT? (INS-9)

RDT asks GitHub for the repository's latest published release, at most once a day, and the GUI
says when it is newer than the running version. It asks the plain web page
github.com/<repo>/releases/latest, not api.github.com: GitHub answers that page with a redirect to
/releases/tag/vX.Y.Z, and RDT reads the version from the redirect without following it. The web
page isn't counted against the API's limit of 60 requests an hour per IP address, which many PCs
behind one office IP could reach. Drafts and pre-releases are never "latest". The check needs no
sign-in because the repository is public.

When the release is newer, RDT also reads that tag's CHANGELOG.md from raw.githubusercontent.com
(not the API either) and keeps the sections of the versions newer than the running one, so the
GUI can show what changed.

    latest = fetch_latest()            # Release("1.1.0", "https://github.com/...") or None
    if latest and is_newer(latest.version, __version__): ...

Any failure (no network, a proxy, GitHub down) gives None and the GUI says nothing.

An installed RDT can also install the update itself (INS-19, rani 2026-12-31): it downloads the
release's setup exe and SHA256SUMS.txt from the release's download links (plain github.com URLs,
not the API), refuses the file unless its SHA-256 matches, and runs the setup with no questions;
the setup reopens RDT when it is done.

    path = download_installer("1.2.0", progress=lambda done, total: ...)   # raises UpdateError
    launch_installer(path)                                                 # then RDT quits
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Callable

from ._version import __version__

REPO = "rani-feldman/rdt"
RELEASES_URL = f"https://github.com/{REPO}/releases"
LATEST_URL = f"{RELEASES_URL}/latest"     # redirects to {RELEASES_URL}/tag/vX.Y.Z
CHANGELOG_URL = "https://raw.githubusercontent.com/" + REPO + "/{tag}/CHANGELOG.md"
DOWNLOAD_URL = RELEASES_URL + "/download/v{version}/{name}"
TIMEOUT_S = 5
DOWNLOAD_TIMEOUT_S = 30   # per network read while downloading the setup, not for the whole file


@dataclass(frozen=True)
class Release:
    version: str     # "1.1.0", without the tag's v
    url: str         # the release's page on GitHub
    notes: str = ""  # CHANGELOG.md sections newer than the running version, Markdown; "" if unknown


def parse_version(text: str) -> tuple[int, ...] | None:
    """(1, 1, 0) from "1.1.0" or "v1.1.0"; None for anything that isn't numbers and dots."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", text.strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def is_newer(candidate: str, current: str = __version__) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    if a is None or b is None:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def due(last_check: str | None, today: date | None = None) -> bool:
    """Whether to check today: not yet checked today (last_check is an ISO date, as saved in ui.toml)."""
    today = today or date.today()
    try:
        return date.fromisoformat(last_check or "") < today
    except ValueError:
        return True


def fetch_latest(timeout: float = TIMEOUT_S, current: str = __version__) -> Release | None:
    """The latest published release on GitHub, or None when it can't be read. When it is newer than
    ``current`` it carries the release notes since ``current`` (empty when those can't be read)."""
    release = _latest_release(timeout)
    if release and is_newer(release.version, current):
        return replace(release, notes=changes_since(fetch_changelog(release.version, timeout), current))
    return release


def _latest_release(timeout: float) -> Release | None:
    req = urllib.request.Request(LATEST_URL, method="HEAD", headers={"User-Agent": f"RDT/{__version__}"})
    try:
        _no_redirect.open(req, timeout=timeout).close()
        return None       # no redirect: the repository has no published release
    except urllib.error.HTTPError as e:
        try:              # the error carries the open response: close it, not leave it to the GC
            if e.code not in (301, 302, 303, 307, 308):
                return None
            return release_from_location(e.headers.get("Location", ""))
        finally:
            e.close()
    except Exception:     # network, proxy, timeout: never worth bothering the user about
        return None


def release_from_location(location: str) -> Release | None:
    """Release("1.2.0", url) from the redirect target
    "https://github.com/rani-feldman/rdt/releases/tag/v1.2.0" (or that path alone); None otherwise.
    Only this repository's release pages on github.com count: the URL becomes the Download
    button's link, so a redirect anywhere else (a proxy, a captive portal) is ignored. GitHub
    may spell the repository with other capitals, as RDT (rani, 2026-10-18, code review)."""
    parts = urllib.parse.urlsplit(location.strip())
    if parts.scheme or parts.netloc:
        if parts.scheme != "https" or parts.netloc.lower() != "github.com":
            return None
    if parts.query or parts.fragment:
        return None
    m = re.fullmatch(r"/([^/]+/[^/]+)/releases/tag/([^/]+)", parts.path)
    if not m or m.group(1).lower() != REPO.lower() or parse_version(m.group(2)) is None:
        return None
    return Release(m.group(2).lstrip("v"), f"https://github.com{parts.path}")


def fetch_changelog(version: str, timeout: float = TIMEOUT_S) -> str:
    """CHANGELOG.md as tagged v<version>, or "" when it can't be read."""
    req = urllib.request.Request(CHANGELOG_URL.format(tag=f"v{version}"),
                                 headers={"User-Agent": f"RDT/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(1_000_000).decode("utf-8", "replace")
    except Exception:
        return ""


def changes_since(changelog: str, current: str = __version__) -> str:
    """The "## X.Y.Z (date)" sections of CHANGELOG.md newer than ``current``, newest first, with
    empty headings (a "### Bug fixes" with no lines) left out. Unreleased is never included."""
    out: list[str] = []
    keep = False
    for line in changelog.splitlines():
        if line.startswith("## "):
            m = re.match(r"##\s+v?(\d+(?:\.\d+)*)\b", line)
            keep = bool(m) and is_newer(m.group(1), current)
        if keep:
            out.append(line)
    return _drop_empty_headings("\n".join(out)).strip()


def _drop_empty_headings(text: str) -> str:
    lines = text.splitlines()
    kept = []
    for i, line in enumerate(lines):
        if line.startswith("### "):
            nxt = next((n for n in lines[i + 1:] if n.strip()), "")
            if not nxt or nxt.startswith("#"):
                continue
        kept.append(line)
    return "\n".join(kept)


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    """Don't follow redirects: urllib then raises HTTPError carrying the Location header."""

    def redirect_request(self, *args, **kwargs):
        return None


_no_redirect = urllib.request.build_opener(_KeepRedirect)


# --- installing the update (INS-19) -------------------------------------------------------------

class UpdateError(Exception):
    """The update could not be downloaded or checked; the message is for the user."""


class Cancelled(UpdateError):
    pass


def installer_name(version: str) -> str:
    return f"RDT-Setup-{version}.exe"


def installed_copy(executable: str | None = None) -> bool:
    """Whether this RDT was installed by the setup, so the setup can update it in place: a frozen
    exe with the setup's uninstaller beside it. The portable zip and a source checkout have none."""
    if executable is None:
        if not getattr(sys, "frozen", False):
            return False
        executable = sys.executable
    return sys.platform == "win32" and (Path(executable).parent / "unins000.exe").is_file()


def expected_sha256(sums: str, name: str) -> str | None:
    """The SHA-256 that SHA256SUMS.txt ("<hex>  <file name>" per line) gives for name."""
    for line in sums.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return None


def download_installer(version: str, progress: Callable[[int, int], None] | None = None,
                       cancelled: Callable[[], bool] | None = None, folder: Path | None = None) -> Path:
    """Download RDT-Setup-<version>.exe into folder (a temporary folder by default) and return its
    path once its SHA-256 matches the release's SHA256SUMS.txt. progress(done, total) is called as
    bytes arrive (total 0 when unknown); cancelled() is asked between reads. Raises UpdateError."""
    if parse_version(version) is None:
        raise UpdateError(f"{version!r} is not a version")
    name = installer_name(version)
    sums = _get(DOWNLOAD_URL.format(version=version, name="SHA256SUMS.txt"), 100_000).decode("ascii", "replace")
    expected = expected_sha256(sums, name)
    if expected is None:
        raise UpdateError(f"The release has no checksum for {name}.")
    folder = Path(folder or tempfile.mkdtemp(prefix="rdt-update-"))
    path = folder / name
    digest = hashlib.sha256()
    req = urllib.request.Request(DOWNLOAD_URL.format(version=version, name=name),
                                 headers={"User-Agent": f"RDT/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_S) as r, open(path, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise Cancelled("Cancelled.")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except UpdateError:
        path.unlink(missing_ok=True)
        raise
    except Exception as e:
        path.unlink(missing_ok=True)
        raise UpdateError(f"Could not download {name}: {e}") from e
    if digest.hexdigest() != expected:
        path.unlink(missing_ok=True)
        raise UpdateError(f"The downloaded {name} does not match the release's checksum, so it was not run.")
    return path


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"RDT/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_S) as r:
            return r.read(limit)
    except Exception as e:
        raise UpdateError(f"Could not read {url.rsplit('/', 1)[-1]} from the release: {e}") from e


def installer_args(path: Path) -> list[str]:
    """The setup's command line: a progress window and no questions (/SILENT), the tasks chosen at
    the last install kept, and /RELAUNCH so it starts RDT again when it is done (rdt.iss). The log
    goes beside the setup, for when something fails."""
    return [str(path), "/SILENT", "/NORESTART", "/RELAUNCH", f"/LOG={path.with_suffix('.log')}"]


def launch_installer(path: Path) -> None:
    """Start the setup on its own, so it keeps running after RDT exits. The caller releases RDT's
    mutex first and quits straight after: a setup that still finds the mutex stops to ask for RDT
    to be closed, and files still in use are closed by the setup's Restart Manager."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(installer_args(path), close_fds=True, creationflags=flags, cwd=str(path.parent),
                     env=os.environ.copy())
