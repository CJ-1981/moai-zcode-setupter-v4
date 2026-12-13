"""MoAI-ADK v4 -> ZCode setupter.

Pick a git repo folder and copy the installed moai-adk v4 skill, base agents
and /moai commands into its `.zcode/` layout. Project setup itself happens in
a ZCode session with `/moai:project`; afterwards 'Sync AGENTS.md' copies the
moai block of CLAUDE.md into AGENTS.md.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from porter import (
    SETUPTER_VERSION,
    SetupReport,
    _version_tuple,
    download_setupter_update,
    get_latest_moai_v4_version,
    get_latest_setupter_version,
    install_or_update_moai,
    locate_moai_v4,
    moai_on_path,
    port_project,
    sync_agents_md,
)


class LatestVersionWorker(QThread):
    """Fetch the latest moai-adk and setupter release tags in the background."""

    got_latest = Signal(str, str)  # (moai-adk latest, setupter latest)

    def run(self) -> None:
        try:
            moai = get_latest_moai_v4_version() or "unknown"
        except Exception:
            moai = "unknown"
        try:
            app = get_latest_setupter_version() or "unknown"
        except Exception:
            app = "unknown"
        self.got_latest.emit(moai, app)


class PortWorker(QThread):
    finished_report = Signal(object)
    failed = Signal(str)

    def __init__(self, target: str, action: str):
        super().__init__()
        self.target = target
        self.action = action

    def run(self) -> None:
        report = SetupReport(target=self.target)
        try:
            (port_project if self.action == "port" else sync_agents_md)(self.target, report)
        except Exception as exc:  # surfaced in the log pane
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.finished_report.emit(report)


class InstallWorker(QThread):
    finished_report = Signal(object)
    failed = Signal(str)

    def run(self) -> None:
        report = SetupReport(target="(moai-adk v4 install)")
        try:
            ok = install_or_update_moai(report)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        if not ok:
            self.failed.emit("the installer did not produce a v4 moai binary")
            return
        self.finished_report.emit(report)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"MoAI-ADK v4 → ZCode Setupter v{SETUPTER_VERSION}")
        version, _binary = locate_moai_v4()
        self.latest_version: str | None = None
        self.app_latest = "unknown"
        self.worker: PortWorker | None = None
        self.install_worker: InstallWorker | None = None

        self.status_label = QLabel(f"moai-adk v4: {version or 'not found'} | latest: checking ...")
        self.latest_worker = LatestVersionWorker()
        self.latest_worker.got_latest.connect(self.on_latest)
        self.latest_worker.start()

        self.resize(760, 520)
        layout = QVBoxLayout()

        row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Path to target git repo ...")
        browse = QPushButton("Choose ...")
        browse.clicked.connect(self.choose_folder)
        row.addWidget(QLabel("Project:"))
        row.addWidget(self.folder_edit, stretch=1)
        row.addWidget(browse)
        layout.addLayout(row)
        layout.addWidget(self.status_label)

        buttons = QHBoxLayout()
        self.port_btn = QPushButton("Port moai-adk v4 to ZCode")
        self.port_btn.setToolTip(
            "Copy the moai skill, the base agents and the /moai commands into "
            "the project's .zcode folder.")
        self.port_btn.clicked.connect(lambda: self.run_action("port"))
        self.sync_btn = QPushButton("Sync AGENTS.md")
        self.sync_btn.setToolTip(
            "Copy the moai block of CLAUDE.md into AGENTS.md. Run /moai:project "
            "in a ZCode session first.")
        self.sync_btn.clicked.connect(lambda: self.run_action("sync"))
        self.update_btn = QPushButton("Update moai-adk")
        self.update_btn.clicked.connect(self.run_update)
        self.update_btn.setVisible(False)
        buttons.addWidget(self.port_btn, stretch=1)
        buttons.addWidget(self.sync_btn)
        buttons.addWidget(self.update_btn)
        layout.addLayout(buttons)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log, stretch=1)

        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose target project folder")
        if folder:
            self.folder_edit.setText(folder)

    def _installed_text(self) -> str:
        version, _binary = locate_moai_v4()
        if not version:
            return "not found"
        path, on_path = moai_on_path()
        if on_path:
            return version
        return f"{version} ({'not on PATH' if path is None else 'not first on PATH'})"

    def _refresh_status(self) -> None:
        app_line = f" | app: v{SETUPTER_VERSION}"
        if self.app_latest not in ("unknown", SETUPTER_VERSION):
            app_line += f" (v{self.app_latest} available)"
        self.status_label.setText(
            f"moai-adk v4: {self._installed_text()}"
            f" | latest: {self.latest_version or 'unknown'}{app_line}"
        )
        self.update_btn.setVisible(self._update_available() is not None)

    def _update_available(self) -> str | None:
        """Latest version when an older v4 is installed, else None."""
        version, _binary = locate_moai_v4()
        if version and self.latest_version and \
                _version_tuple(version) < _version_tuple(self.latest_version):
            return self.latest_version
        return None

    def on_latest(self, latest: str, app_latest: str) -> None:
        self.latest_version = None if latest == "unknown" else latest
        self.app_latest = app_latest
        self._refresh_status()
        if app_latest not in ("unknown", SETUPTER_VERSION):
            self.log.appendPlainText(
                f"Setupter update available: v{app_latest} (this app is v{SETUPTER_VERSION})."
            )
            answer = QMessageBox.question(
                self,
                "Setupter update available",
                f"A new version (v{app_latest}) of this app is available.\n\n"
                "Download it now to ~/Downloads? (You then quit this app and "
                "replace the installed copy manually.)",
            )
            if answer == QMessageBox.StandardButton.Yes:
                report = SetupReport(target="(setupter update)")
                download_setupter_update(report)
                self.show_report(report)

    def show_report(self, report: SetupReport) -> None:
        for line in report.steps:
            self.log.appendPlainText(line)
        for w in report.warnings:
            self.log.appendPlainText(f"WARNING: {w}")

    def _target(self) -> str | None:
        target = self.folder_edit.text().strip()
        if not target:
            self.log.appendPlainText("Please choose a project folder first.")
        return target or None

    def _set_busy(self, busy: bool) -> None:
        for btn in (self.port_btn, self.sync_btn, self.update_btn):
            btn.setEnabled(not busy)
        if not busy:
            self.update_btn.setVisible(self._update_available() is not None)

    def run_action(self, action: str) -> None:
        target = self._target()
        if not target:
            return
        self.log.appendPlainText(
            f"=== {'Porting moai-adk v4 to ZCode in' if action == 'port' else 'Syncing AGENTS.md in'}"
            f" {target} ==="
        )
        self._set_busy(True)
        self.worker = PortWorker(target, action)
        self.worker.finished_report.connect(
            lambda report, action=action: self.on_done(report, action))
        self.worker.failed.connect(self.on_fail)
        self.worker.start()

    def run_update(self) -> None:
        update_to = self._update_available()
        if update_to is None:
            return
        answer = QMessageBox.question(
            self,
            "Update moai-adk?",
            f"Update moai-adk to v{update_to} now (requires internet)?\n\n"
            "This installs the new binary. It does not update the copy inside "
            "Claude Code; run 'moai update' in a terminal for that.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.log.appendPlainText(f"=== Updating moai-adk to v{update_to} ===")
        self._set_busy(True)
        self.install_worker = InstallWorker()
        self.install_worker.finished_report.connect(self.on_installed)
        self.install_worker.failed.connect(self.on_install_fail)
        self.install_worker.start()

    def on_done(self, report: SetupReport, action: str) -> None:
        self.show_report(report)
        if action == "port" and not report.changed:
            closing = "=== Nothing was ported. Read the warnings above. ==="
        elif action == "port":
            closing = "=== Done. Open the project in ZCode and run /moai:project. ==="
        else:
            closing = (
                "=== AGENTS.md is in sync with CLAUDE.md. ==="
                if report.changed else "=== Nothing was changed. ==="
            )
        self.log.appendPlainText(closing + "\n")
        self._set_busy(False)
        self.worker = None

    def on_fail(self, msg: str) -> None:
        self.log.appendPlainText(f"FAILED: {msg}\n")
        self._set_busy(False)
        self.worker = None

    def on_installed(self, report: SetupReport) -> None:
        self.show_report(report)
        self.log.appendPlainText("=== moai-adk install/update finished. "
                                 "Port your projects again to pick up the new skill. ===\n")
        self.install_worker = None
        self._set_busy(False)
        self._refresh_status()

    def on_install_fail(self, msg: str) -> None:
        self.log.appendPlainText(f"moai-adk INSTALL FAILED: {msg}\n")
        self.install_worker = None
        self._set_busy(False)
        self._refresh_status()


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
