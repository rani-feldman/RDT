"""The Help menu's windows and the update check (INS-7, INS-9, INS-12, INS-13).

``DocDialog`` shows a shipped Markdown file (user manual, release notes, licence); ``about`` shows
the version; ``UpdateDialog`` says a newer RDT is out and what changed in it; ``UpdateCheck`` asks GitHub for the latest release off the GUI thread and hands the
answer back as a signal.
"""

from __future__ import annotations

import platform
import sys
import threading

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QTextBrowser, QVBoxLayout

from .. import appfiles, updates
from .._version import __version__


class DocDialog(QDialog):
    """A shipped Markdown file in a read-only window; links open in the browser."""

    def __init__(self, parent, title: str, name: str, size=(760, 640)):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(*size)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        path = appfiles.doc_path(name)
        self.browser.setSearchPaths([str(path.parent)])   # the manual's images/ folder
        text = appfiles.read_doc(name)
        if text is None:
            self.browser.setPlainText(f"{path.name} is not part of this installation.")
        elif path.suffix == ".md":
            self.browser.setMarkdown(text)
        else:
            self.browser.setPlainText(text)
        layout.addWidget(self.browser)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setAttribute(Qt.WA_DeleteOnClose)


def about_text() -> str:
    return (f"<h3>RDT {__version__}</h3>"
            "<p>Remote Debugger Tool: read and write firmware variables and memory over a COM port or LAN.</p>"
            f"<p>Python {platform.python_version()}, PySide6 {pyside_version}, {platform.system()} {platform.release()}"
            f"{' (installed)' if getattr(sys, 'frozen', False) else ''}</p>"
            f'<p><a href="{updates.RELEASES_URL}">Releases on GitHub</a> · MIT licence</p>')


def about(parent) -> QMessageBox:
    box = QMessageBox(parent)
    box.setWindowTitle("About RDT")
    box.setTextFormat(Qt.RichText)
    box.setText(about_text())
    box.setStandardButtons(QMessageBox.Close)
    box.setAttribute(Qt.WA_DeleteOnClose)
    box.show()
    return box


class UpdateDialog(QDialog):
    """"RDT X.Y.Z is available": what changed since the running version. An installed RDT gets an
    Install now button that downloads and runs the setup (INS-19, rani 2026-12-31: "do not open
    the github"); the portable zip and a source checkout keep the Download button that opens the
    release page. ``install`` is emitted with the Release when Install now is pressed."""

    install = Signal(object)

    def __init__(self, parent, release: updates.Release, can_install: bool | None = None):
        super().__init__(parent)
        self.release = release
        self.setWindowTitle("Update available")
        self.resize(640, 480)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        notes = release.notes or f"The changes are listed on the [release page]({release.url})."
        self.browser.setMarkdown(f"**RDT {release.version} is available** (you have {__version__}).\n\n"
                                 f"What changed:\n\n{notes}")
        layout.addWidget(self.browser)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        if can_install is None:
            can_install = updates.installed_copy()
        if can_install:
            self.action = buttons.addButton("Install now", QDialogButtonBox.AcceptRole)
            self.action.setToolTip("Download the setup, close RDT, install the update and open RDT again")
            self.action.clicked.connect(lambda: self.install.emit(release))
        else:
            self.action = buttons.addButton("Download", QDialogButtonBox.AcceptRole)
            self.action.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.url)))
        self.action.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setAttribute(Qt.WA_DeleteOnClose)


class InstallerDownload(QObject):
    """Runs ``updates.download_installer`` on a thread. ``progress`` carries (done, total) bytes,
    ``finished`` the setup's path, ``failed`` a message for the user ("" when cancelled)."""

    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, parent, version: str):
        super().__init__(parent)
        self.version = version
        self._cancel = False

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="rdt-update-download").start()

    def cancel(self) -> None:
        self._cancel = True

    def _run(self) -> None:
        try:
            path = updates.download_installer(self.version, progress=self.progress.emit,
                                              cancelled=lambda: self._cancel)
        except updates.Cancelled:
            self.failed.emit("")
        except updates.UpdateError as e:
            self.failed.emit(str(e))
        else:
            self.finished.emit(path)


class UpdateCheck(QObject):
    """Runs ``updates.fetch_latest`` on a thread; ``done`` carries the Release, or None when GitHub
    couldn't be read."""

    done = Signal(object)

    def start(self) -> None:
        threading.Thread(target=lambda: self.done.emit(updates.fetch_latest()), daemon=True,
                         name="rdt-update-check").start()
