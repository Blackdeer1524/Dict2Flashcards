"""Qt bulk audio download dialog."""

from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from .decks import SavedDataDeck as S
from ..ui.media import atomic_audio


class AudioDownloader(QDialog):
    completed = Signal(bool)

    def __init__(self, parent, jobs, lang_pack, config, temp_dir):
        super().__init__(parent)
        self.jobs, self.lang, self.config, self.temp_dir = (
            jobs,
            lang_pack,
            config,
            Path(temp_dir),
        )
        self.setWindowTitle(lang_pack.audio_downloader_title)
        self.setModal(True)
        self.resize(450, 140)
        layout = QVBoxLayout(self)
        self.progress = QProgressBar()
        self.label = QLabel()
        self.cancel = QPushButton(lang_pack.configuration_window_cancel_button_text)
        self.cancel.clicked.connect(self.reject)
        for widget in (self.progress, self.label, self.cancel):
            layout.addWidget(widget)
        self.records, self.errors, self.seen = [], [], set()
        self.policy = None
        self.running = self.cancelled = False
        self.total = self.index = 0
        self._completed = False

    @staticmethod
    def fetch_audio(
        url, save_path, headers=None, timeout=5, exception_action=lambda exc: None
    ):
        try:
            atomic_audio("web", url, save_path, timeout)
            return True
        except Exception as exc:
            exception_action(exc)
            return False

    def download_audio(self, audio_links_list):
        self.records = [
            record
            for item in audio_links_list
            for record in zip(
                item[S.AUDIO_SRCS_TYPE], item[S.AUDIO_SRCS], item[S.AUDIO_SAVING_PATHS]
            )
        ]
        self.total = len(self.records)
        self.show()
        QTimer.singleShot(0, self._next)

    def _next(self):
        if self._completed:
            return
        if self.cancelled:
            self._completed = True
            self.completed.emit(False)
            super().reject()
            return
        if not self.records:
            self._completed = True
            self.progress.setValue(100)
            if self.errors:
                QMessageBox.warning(self, self.lang.error_title, "\n".join(self.errors))
            self.completed.emit(not self.errors)
            super().accept()
            return
        source_type, source, destination = self.records.pop(0)
        self.index += 1
        self.label.setText(Path(destination).name)
        self.progress.setValue(round((self.index - 1) / max(self.total, 1) * 100))
        if destination in self.seen:
            QTimer.singleShot(0, self._next)
            return
        self.seen.add(destination)
        if Path(destination).exists():
            overwrite = self.policy
            if overwrite is None:
                box = QMessageBox(self)
                box.setText(
                    self.lang.audio_downloader_file_exists_message.format(destination)
                )
                box.addButton(
                    self.lang.audio_downloader_skip_encounter_button_text,
                    QMessageBox.ButtonRole.RejectRole,
                )
                replace = box.addButton(
                    self.lang.audio_downloader_rewrite_encounter_button_text,
                    QMessageBox.ButtonRole.AcceptRole,
                )
                all_files = QCheckBox(
                    self.lang.audio_downloader_apply_to_all_button_text
                )
                box.setCheckBox(all_files)
                box.exec()
                overwrite = box.clickedButton() is replace
                if all_files.isChecked():
                    self.policy = overwrite
            if not overwrite:
                QTimer.singleShot(0, self._next)
                return
        self.running = True
        cache = self.temp_dir / Path(destination).name

        def done(_):
            self.running = False
            self.progress.setValue(round(self.index / max(self.total, 1) * 100))
            delay = self.config["request_delay"] if source_type == "web" else 0
            QTimer.singleShot(0 if self.cancelled else max(0, delay), self._next)

        def failed(message):
            self.errors.append(f"{destination}: {message}")
            done(None)

        self.jobs.submit(
            lambda: atomic_audio(
                source_type, source, destination, self.config["timeout"], cache
            ),
            done,
            failed,
        )

    def reject(self):
        self.cancelled = True
        self.cancel.setEnabled(False)
        if not self.running:
            self._next()

    def closeEvent(self, event):
        event.ignore()
        self.reject()
