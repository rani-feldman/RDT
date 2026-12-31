"""Versions, release notes and the update check (INS-7, INS-9, INS-11, INS-13, INS-14)."""

import importlib.util
import re
from datetime import date
from pathlib import Path

import pytest

import rdt
from rdt import appfiles, updates
from rdt.workspace import FORMAT, Workspace

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """The update tests stand in for GitHub: a real request would make them depend on the
    network and on what is released (L18)."""
    def refuse(*a, **k):
        pytest.fail("a test asked the network")   # not an Exception, so fetch_* can't swallow it
    monkeypatch.setattr(updates.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(updates._no_redirect, "open", refuse)

LOG = """# Release notes

Intro.

## Unreleased

### New features

- Feature A

### Bug fixes

## 1.0.0 (2026-10-17)

### New features

- First
"""


def test_one_version_everywhere():
    assert rdt.__version__ == release.current_version()
    assert updates.parse_version(rdt.__version__) is not None


def test_close_changelog_keeps_filled_sections_and_starts_a_new_unreleased():
    out = release.close_changelog(LOG, "1.1.0", date(2026, 11, 2))
    assert out.index("## Unreleased") < out.index("## 1.1.0 (2026-11-02)") < out.index("## 1.0.0")
    assert release.notes(out, "1.1.0") == "### New features\n\n- Feature A\n"   # the empty Bug fixes is dropped
    unreleased = out.split("## Unreleased")[1].split("## 1.1.0")[0]
    assert "### New features" in unreleased and "### Bug fixes" in unreleased and "- " not in unreleased
    assert release.notes(out, "1.0.0").strip() == "### New features\n\n- First"


def test_close_changelog_refuses_empty_or_repeated_releases():
    empty = release.close_changelog(LOG, "1.1.0", date(2026, 11, 2))
    with pytest.raises(release.ReleaseError, match="no new features or bug fixes"):
        release.close_changelog(empty, "1.2.0", date(2026, 11, 3))
    with pytest.raises(release.ReleaseError, match="already has a 1.0.0"):
        release.close_changelog(LOG, "1.0.0", date(2026, 11, 2))


def test_the_changelog_in_the_repository_can_be_released():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## Unreleased" in text
    for head in [line for line in text.splitlines() if line.startswith("### ")]:
        assert head in ("### New features", "### Bug fixes"), head


def test_versions_must_look_like_1_2_3():
    assert release.check_version("v1.2.3") == "1.2.3"
    for bad in ("1.2", "1.2.3-rc1", "latest"):
        with pytest.raises(release.ReleaseError):
            release.check_version(bad)


def test_prepare_sets_the_version_file(tmp_path):
    f = tmp_path / "_version.py"
    f.write_text('"""doc"""\n\n__version__ = "0.1.0"\n')
    release.set_version("1.0.0", f)
    assert release.current_version(f) == "1.0.0"
    assert f.read_text().startswith('"""doc"""')


def test_newer_versions():
    assert updates.is_newer("1.0.1", "1.0.0")
    assert updates.is_newer("v1.10.0", "1.9.9")
    assert updates.is_newer("2", "1.9")
    assert not updates.is_newer("1.0.0", "1.0.0")
    assert not updates.is_newer("1.0", "1.0.0")
    assert not updates.is_newer("0.9.0", "1.0.0")
    assert not updates.is_newer("nightly", "1.0.0")


def test_check_once_a_day():
    assert updates.due(None)
    assert updates.due("garbage")
    assert updates.due("2026-10-16", date(2026, 10, 17))
    assert not updates.due("2026-10-17", date(2026, 10, 17))


def test_release_from_the_latest_redirect():
    r = updates.release_from_location("https://github.com/rani-feldman/rdt/releases/tag/v1.2.0")
    assert r == updates.Release("1.2.0", "https://github.com/rani-feldman/rdt/releases/tag/v1.2.0")
    assert updates.release_from_location("https://GitHub.com/Rani-Feldman/RDT/releases/tag/v1.2.0") == \
        updates.Release("1.2.0", "https://github.com/Rani-Feldman/RDT/releases/tag/v1.2.0")
    assert updates.release_from_location("/rani-feldman/rdt/releases/tag/v1.3.0") == \
        updates.Release("1.3.0", f"{updates.RELEASES_URL}/tag/v1.3.0")
    assert updates.release_from_location("https://github.com/rani-feldman/rdt/releases") is None  # no release yet
    assert updates.release_from_location("https://github.com/rani-feldman/rdt/releases/tag/nightly") is None
    assert updates.release_from_location("") is None


@pytest.mark.parametrize("location", [
    "https://github.com/x/releases/tag/v1.2.0",                     # another repository
    "https://github.com/someone/rdt/releases/tag/v1.2.0",
    "https://evil.example/rani-feldman/rdt/releases/tag/v1.2.0",    # another host
    "https://github.com.evil.example/rani-feldman/rdt/releases/tag/v1.2.0",
    "https://github.com@evil.example/rani-feldman/rdt/releases/tag/v1.2.0",
    "https://github.com:8443/rani-feldman/rdt/releases/tag/v1.2.0",
    "http://github.com/rani-feldman/rdt/releases/tag/v1.2.0",       # not https
    "https://github.com/rani-feldman/rdt/releases/tag/v1.2.0?x=1",
    "https://github.com/a/rani-feldman/rdt/releases/tag/v1.2.0",
])
def test_only_this_repositorys_release_pages_count(location):
    """L18: the redirect's URL becomes the Download link, so only github.com/rani-feldman/rdt."""
    assert updates.release_from_location(location) is None


def test_the_redirect_response_is_closed(monkeypatch):
    closed = []

    class Redirect(updates.urllib.error.HTTPError):
        def close(self):
            closed.append(1)
            super().close()

    def open_(req, timeout):
        raise Redirect(req.full_url, 302, "", {"Location": "/rani-feldman/rdt/releases/tag/v0.0.1"}, None)
    monkeypatch.setattr(updates._no_redirect, "open", open_)
    assert updates.fetch_latest().version == "0.0.1"
    assert closed == [1]


def test_fetch_latest_gives_none_when_github_cannot_be_read(monkeypatch):
    def fail(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(updates._no_redirect, "open", fail)
    assert updates.fetch_latest() is None


def _answer(monkeypatch, status, location=""):
    sent = []

    def open_(req, timeout):
        sent.append(req)
        raise updates.urllib.error.HTTPError(req.full_url, status, "", {"Location": location}, None)
    monkeypatch.setattr(updates._no_redirect, "open", open_)
    return sent


def test_fetch_latest_reads_the_redirect_not_the_api(monkeypatch):
    sent = _answer(monkeypatch, 302, "https://github.com/rani-feldman/RDT/releases/tag/v9.0.0")
    monkeypatch.setattr(updates, "fetch_changelog", lambda v, t=None: "")   # no real network (L18)
    assert updates.fetch_latest() == updates.Release("9.0.0", "https://github.com/rani-feldman/RDT/releases/tag/v9.0.0")
    assert sent[0].full_url == "https://github.com/rani-feldman/rdt/releases/latest"
    assert "api.github.com" not in sent[0].full_url


def test_fetch_latest_gives_none_on_a_rate_limit_or_error(monkeypatch):
    _answer(monkeypatch, 429)
    assert updates.fetch_latest() is None
    _answer(monkeypatch, 404)
    assert updates.fetch_latest() is None


def test_shipped_documents_are_found_in_the_repository():
    for name in appfiles.DOCS:
        assert appfiles.read_doc(name), name


def test_workspace_carries_its_file_format(tmp_path):
    ws = Workspace.load(ROOT / "examples" / "sim_bench.rdtw")
    path = ws.save(tmp_path / "bench.rdtw")
    assert re.search(rf"(?m)^format\s*=\s*{FORMAT}$", path.read_text(encoding="utf-8"))
    assert Workspace.load(path).warnings == []


def test_workspace_from_a_newer_rdt_loads_with_a_warning():
    raw = {"format": FORMAT + 1, "connection": {"transport": "tcp", "address": "127.0.0.1:5025"},
           "mcu": [{"id": 0, "name": "main"}], "something_new": 1}
    ws = Workspace.from_dict(raw)
    assert any("newer RDT" in w for w in ws.warnings)
    with pytest.raises(Exception, match="format"):
        Workspace.from_dict({**raw, "format": "two"})


CHANGELOG = """# Release notes

## Unreleased

### New features

- Not out yet.

## 1.2.0 (2026-11-02)

### New features

- Faster block reads.

### Bug fixes

## 1.1.0 (2026-10-25)

### Bug fixes

- The COM port list is rescanned.

## 1.0.0 (2026-10-17)

### New features

- First release.
"""


def test_changes_since_keeps_only_newer_versions():
    notes = updates.changes_since(CHANGELOG, "1.0.0")
    assert notes.startswith("## 1.2.0") and "## 1.1.0" in notes and "Faster block reads" in notes
    assert "COM port list" in notes
    assert "First release" not in notes and "Not out yet" not in notes
    assert "### Bug fixes\n\n## 1.1.0" not in notes          # an empty heading is left out
    assert updates.changes_since(CHANGELOG, "1.2.0") == ""
    assert updates.changes_since("", "1.0.0") == ""


def test_fetch_latest_adds_the_changes_when_newer(monkeypatch):
    _answer(monkeypatch, 302, "https://github.com/rani-feldman/rdt/releases/tag/v1.2.0")
    asked = []
    monkeypatch.setattr(updates, "fetch_changelog", lambda v, t=None: asked.append(v) or CHANGELOG)
    r = updates.fetch_latest(current="1.1.0")
    assert r.version == "1.2.0" and "Faster block reads" in r.notes and "COM port" not in r.notes
    assert asked == ["1.2.0"]
    assert updates.fetch_latest(current="1.2.0").notes == ""     # not newer: no second request
    assert asked == ["1.2.0"]


def test_changelog_comes_from_the_tag_not_the_api():
    url = updates.CHANGELOG_URL.format(tag="v1.2.0")
    assert url == "https://raw.githubusercontent.com/rani-feldman/rdt/v1.2.0/CHANGELOG.md"


# --- installing the update (INS-19) ------------------------------------------------------------

import hashlib  # noqa: E402
import io  # noqa: E402


def test_expected_sha256_reads_the_release_sums():
    h = "ab" * 32
    sums = f"{'cd' * 32}  RDT-1.2.0-portable.zip\n{h.upper()}  RDT-Setup-1.2.0.exe\n"
    assert updates.expected_sha256(sums, "RDT-Setup-1.2.0.exe") == h
    assert updates.expected_sha256(sums, "RDT-Setup-9.9.9.exe") is None
    assert updates.expected_sha256("nonsense  RDT-Setup-1.2.0.exe", "RDT-Setup-1.2.0.exe") is None


class _Reply(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _serve(monkeypatch, files):
    asked = []

    def urlopen(req, timeout=None):
        url = req.full_url
        asked.append(url)
        name = url.rsplit("/", 1)[-1]
        if name not in files:
            raise OSError("404")
        return _Reply(files[name])
    monkeypatch.setattr(updates.urllib.request, "urlopen", urlopen)
    return asked


def test_download_installer_checks_the_checksum(monkeypatch, tmp_path):
    setup = b"MZ" + b"x" * 600_000
    sums = f"{hashlib.sha256(setup).hexdigest()}  RDT-Setup-1.2.0.exe\n".encode()
    asked = _serve(monkeypatch, {"SHA256SUMS.txt": sums, "RDT-Setup-1.2.0.exe": setup})
    seen = []
    path = updates.download_installer("1.2.0", progress=lambda d, t: seen.append((d, t)), folder=tmp_path)
    assert path.read_bytes() == setup and seen[-1] == (len(setup), len(setup))
    # the release's own download links on github.com, never the API
    assert asked == [f"https://github.com/rani-feldman/rdt/releases/download/v1.2.0/{n}"
                     for n in ("SHA256SUMS.txt", "RDT-Setup-1.2.0.exe")]


def test_download_installer_refuses_a_file_that_does_not_match(monkeypatch, tmp_path):
    sums = f"{'0' * 64}  RDT-Setup-1.2.0.exe\n".encode()
    _serve(monkeypatch, {"SHA256SUMS.txt": sums, "RDT-Setup-1.2.0.exe": b"tampered"})
    with pytest.raises(updates.UpdateError, match="does not match"):
        updates.download_installer("1.2.0", folder=tmp_path)
    assert not (tmp_path / "RDT-Setup-1.2.0.exe").exists()


def test_download_installer_needs_a_checksum_and_can_be_cancelled(monkeypatch, tmp_path):
    _serve(monkeypatch, {"SHA256SUMS.txt": b"", "RDT-Setup-1.2.0.exe": b"x"})
    with pytest.raises(updates.UpdateError, match="no checksum"):
        updates.download_installer("1.2.0", folder=tmp_path)
    sums = f"{hashlib.sha256(b'x').hexdigest()}  RDT-Setup-1.2.0.exe\n".encode()
    _serve(monkeypatch, {"SHA256SUMS.txt": sums, "RDT-Setup-1.2.0.exe": b"x"})
    with pytest.raises(updates.Cancelled):
        updates.download_installer("1.2.0", cancelled=lambda: True, folder=tmp_path)
    assert not (tmp_path / "RDT-Setup-1.2.0.exe").exists()
    _serve(monkeypatch, {})
    with pytest.raises(updates.UpdateError, match="SHA256SUMS"):
        updates.download_installer("1.2.0", folder=tmp_path)


def test_installer_runs_silently_and_reopens_rdt(tmp_path):
    args = updates.installer_args(tmp_path / "RDT-Setup-1.2.0.exe")
    assert {"/SILENT", "/RELAUNCH", "/NORESTART"} <= set(args)
    assert "/VERYSILENT" not in args    # the progress window shows (rani, 2026-12-31)
    iss = (ROOT / "packaging" / "rdt.iss").read_text()
    assert "Check: Relaunch" in iss and "'/RELAUNCH'" in iss


def test_only_an_installed_copy_installs_updates(tmp_path, monkeypatch):
    exe = tmp_path / "rdt-gui.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(updates.sys, "platform", "win32")
    assert not updates.installed_copy(str(exe))           # the portable zip has no uninstaller
    (tmp_path / "unins000.exe").write_bytes(b"")
    assert updates.installed_copy(str(exe))
    monkeypatch.delattr(updates.sys, "frozen", raising=False)
    assert not updates.installed_copy()                   # a source checkout
