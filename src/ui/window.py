"""Main Qt window: coordinates views, application state, and background work."""

import copy
import json
import re
import sys
import weakref
from pathlib import Path
from urllib.parse import quote_plus

import requests
from PySide6.QtCore import QEvent, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..application import Session
from ..app_utils.audio_utils import AudioDownloader
from ..app_utils.decks import CardStatus, SavedDataDeck as S
from ..app_utils.global_bindings import Binder
from ..app_utils.image_utils import ImageSearch
from ..app_utils.query_language.query_processing import get_card_filter
from ..configuration import load_configuration
from ..consts import CardFields as F
from ..consts.paths import CARDS_DIR, MEDIA_DOWNLOADED_LOCATION, TEMP_DIR, WORDS_DIR
from ..plugins_loading.chaining import ChainDataStorage
from ..plugins_loading.wrappers import ExternalDataGenerator
from .dialogs import (
    ChainsDialog,
    ConfigDialog,
    SavedBrowser,
    SettingsDialog,
    text_dialog,
)
from .editor import CardEditor
from .jobs import Jobs
from .media import atomic_audio
from .theme import apply_theme


class App(QMainWindow):
    captured = Signal(str)

    def __init__(self, config=None, plugins=None, chains=None, start_hotkeys=True):
        super().__init__()
        self.ready = self._force_close = self._saving = self._closing = False
        self._commit_pending = self._lookup_pending = False
        self.generation = 0
        self.preview_generation = 0
        self._app_shortcuts = {}
        self.editors = weakref.WeakSet()
        self.jobs, self.media_jobs = Jobs(self), Jobs(self, threads=4)
        self.jobs.failed.connect(self.report_error)
        self.media_jobs.failed.connect(self.report_error)
        self.binder = Binder()
        self.config = config if config is not None else load_configuration()
        if plugins is None:
            from ..plugins_loading.factory import loaded_plugins

            plugins = loaded_plugins
        self.plugins = plugins
        self.lang = plugins.get_language_package(self.config["app"]["language_package"])
        if not self._choose_directories():
            self._force_close = True
            return
        self.session = Session(
            self.config, plugins, chains if chains is not None else ChainDataStorage()
        )
        custom = WORDS_DIR / "custom.json"
        if not custom.exists():
            custom.write_text("[]", encoding="utf-8")
        self.apply_theme()
        self._build()
        QApplication.instance().installEventFilter(self)
        # Audio services need not be available just to edit a deck.
        self.audio_output = self.player = None
        self._restore_geometry()
        self.autosave = QTimer(self)
        self.autosave.setInterval(300_000)
        self.autosave.timeout.connect(self._autosave)
        self.autosave.start()
        self.captured.connect(self._capture, Qt.ConnectionType.QueuedConnection)
        if start_hotkeys:
            self.binder.bind(
                "Control", "c", "space", action=lambda: self.captured.emit("word")
            )
            self.binder.bind(
                "Control", "c", "Alt", action=lambda: self.captured.emit("sentence")
            )
            try:
                self.binder.start()
            except Exception as exc:
                self.binder.stop()
                self.statusBar().showMessage(f"Global shortcuts unavailable: {exc}")
        self.ready = True
        self.display_current()

    def _choose_directories(self):
        directories = self.config["directories"]
        for key, title, initial in [
            (
                "media_dir",
                self.lang.choose_media_dir_message,
                MEDIA_DOWNLOADED_LOCATION,
            ),
            ("last_open_file", self.lang.choose_deck_file_message, CARDS_DIR),
            ("last_save_dir", self.lang.choose_save_dir_message, CARDS_DIR),
        ]:
            path = Path(directories[key]) if directories[key] else None
            valid = path and (
                path.is_file() if key == "last_open_file" else path.is_dir()
            )
            if valid:
                continue
            if key == "last_open_file":
                value, _ = QFileDialog.getOpenFileName(
                    self, title, str(initial), "JSON (*.json)"
                )
            else:
                value = QFileDialog.getExistingDirectory(self, title, str(initial))
            if not value:
                return False
            directories[key] = value
        return True

    def _build(self):
        lang = self.lang
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(3)
        self.editor = CardEditor(self.session, self.jobs, lang)
        self.connect_editor(self.editor)
        self.word_parser = QComboBox()
        self.word_parser.setMinimumContentsLength(10)
        self.word_parser.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.word_parser.activated.connect(
            lambda _: self.change_parser("word", self.word_parser.currentText())
        )
        self.editor.header.addWidget(self.word_parser, 1)
        configure = QPushButton("</>")
        configure.setMaximumWidth(42)
        configure.clicked.connect(lambda: self.configure_parser("word"))
        self.editor.header.addWidget(configure)
        layout.addWidget(self.editor, 1)
        for label, action in [
            ("<", lambda: self.navigate(-1)),
            (lang.bury_button_text, self.bury),
            (">", lambda: self.navigate(1)),
            (">>>", lambda: self.navigate(self.session.deck.get_n_cards_left())),
        ]:
            button = QPushButton(label)
            button.clicked.connect(action)
            self.editor.navigation.addWidget(button)
        self.commit_button = QPushButton("→")
        self.commit_button.setToolTip(
            lang.configuration_window_save_button_text + " (Ctrl+Enter)"
        )
        self.commit_button.setMaximumWidth(38)
        self.commit_button.clicked.connect(self.save_and_refresh)
        self.editor.footer.addWidget(self.commit_button)
        self.setCentralWidget(central)
        file_menu = self.menuBar().addMenu(lang.file_master_menu_label)
        for label, action, shortcut in [
            (lang.create_file_menu_label, self.create_file, None),
            (lang.open_file_menu_label, self.change_file, "Ctrl+O"),
            (lang.save_files_menu_label, self.save_files, "Ctrl+S"),
            (lang.download_audio_menu_label, self.download_file, None),
            (lang.change_media_folder_menu_label, self.change_media_dir, None),
            (lang.settings_menu_label, lambda: self.management(SettingsDialog), None),
        ]:
            self._action(file_menu, label, action, shortcut)
        for label, action, shortcut in [
            (lang.add_card_menu_label, self.add_word_dialog, "Ctrl+Shift+A"),
            (lang.search_inside_deck_menu_label, self.find_dialog, "Ctrl+F"),
            (
                lang.added_cards_browser_menu_label,
                lambda: self.management(SavedBrowser),
                "Ctrl+B",
            ),
            (lang.statistics_menu_label, self.statistics, "Ctrl+E"),
            (
                lang.chain_management_menu_label,
                lambda: self.management(ChainsDialog),
                None,
            ),
            (lang.exit_menu_label, self.close, None),
        ]:
            self._action(self.menuBar(), label, action, shortcut)
        help_menu = file_menu.addMenu(lang.help_master_menu_label)
        self._action(
            help_menu,
            lang.hotkeys_and_buttons_help_menu_label,
            lambda: text_dialog(
                self,
                lang.buttons_hotkeys_help_window_title,
                lang.buttons_hotkeys_help_message,
            ),
        )
        self._action(
            help_menu, lang.query_settings_language_label_text, self.query_help
        )
        for shortcut, action in [
            ("Ctrl+Return", self.save_and_refresh),
            ("Ctrl+`", self.save_and_refresh),
            ("Ctrl+Z", lambda: self.navigate(-1)),
            ("Ctrl+Q", self.bury),
            ("Ctrl+D", lambda: self.navigate(1)),
            (
                "Ctrl+Shift+D",
                lambda: self.navigate(self.session.deck.get_n_cards_left()),
            ),
            ("Ctrl+0", lambda: self.move(0, 0)),
            ("Escape", self.close),
        ]:
            self._action(self, shortcut, action, shortcut)
        for index in range(9):
            self._action(
                self,
                str(index + 1),
                lambda i=index: self.editor.choose_sentence(i),
                f"Ctrl+{index + 1}",
            )
        self.refresh_parsers()

    def _action(self, owner, label, action, shortcut=None):
        item = QAction(label, self)
        if shortcut:
            item.setShortcut(QKeySequence(shortcut))
            item.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            key = QKeySequence(shortcut).toString(
                QKeySequence.SequenceFormat.PortableText
            )
            self._app_shortcuts[key] = action
        item.triggered.connect(lambda checked=False: self._invoke(action))
        owner.addAction(item)
        return item

    def eventFilter(self, watched, event):
        # Text editors otherwise consume Ctrl+Z as Undo before a window action
        # can receive it. Preserve the app's documented navigation shortcuts.
        if (
            event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and isinstance(watched, QWidget)
            and watched.window() is self
        ):
            key = QKeySequence(event.keyCombination()).toString(
                QKeySequence.SequenceFormat.PortableText
            )
            action = self._app_shortcuts.get(key)
            if action is not None:
                event.accept()
                if event.type() == QEvent.Type.KeyPress:
                    self._invoke(action)
                return True
        return super().eventFilter(watched, event)

    def _invoke(self, action):
        if self._closing or self._saving or self._commit_pending:
            return
        try:
            action()
        except Exception as exc:
            self.report_error(str(exc))

    def connect_editor(self, editor):
        self.editors.add(editor)
        editor.parserChanged.connect(self.change_parser)
        editor.configureRequested.connect(self.configure_parser)
        editor.imagesRequested.connect(self.image_search)
        editor.previewRequested.connect(self.preview_audio)
        editor.ankiRequested.connect(self.open_anki)
        editor.browseRequested.connect(self.web_search)
        editor.failed.connect(self.report_error)

    def apply_theme(self):
        apply_theme(
            QApplication.instance(), self.plugins.get_theme(self.config["app"]["theme"])
        )

    def _restore_geometry(self):
        geometry = self.config["app"]["main_window_geometry"]
        match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry)
        if match:
            width, height, x, y = map(int, match.groups())
            self.resize(max(450, width), max(650, height))
            self.move(x, y)
        else:
            self.resize(500, 850)

    def _store_geometry(self):
        self.config["app"]["main_window_geometry"] = (
            f"{self.width()}x{self.height()}{self.x():+}{self.y():+}"
        )
        self.config["deck"]["tags_hierarchical_pref"] = (
            self.editor.prefix.text().strip()
        )

    @Slot(str)
    def report_error(self, message):
        QMessageBox.warning(self, self.lang.error_title, str(message))

    def display_current(self):
        self.generation += 1
        self.preview_generation += 1
        if self.player is not None:
            self.player.stop()
        self.editor.set_data(self.session.current_source, self.session.current)
        self.setWindowTitle(
            f"{self.session.current_source} · {self.lang.main_window_cards_left}: {self.session.deck.get_n_cards_left()}"
        )

    def refresh_parsers(self):
        self.word_parser.blockSignals(True)
        self.word_parser.clear()
        self.word_parser.addItems(self.session.parser_names("word"))
        self.word_parser.setCurrentText(
            self.session.generators["word"].parser_info.full_name
        )
        self.word_parser.blockSignals(False)
        for editor in list(self.editors):
            if editor.active:
                editor.update_parsers()

    def change_parser(self, kind, name):
        self.generation += 1

        def done(_):
            self.refresh_parsers()

        self.jobs.submit(
            lambda: self.session.select_parser(kind, name),
            done,
            lambda message: (self.refresh_parsers(), self.report_error(message)),
        )

    def configure_parser(self, kind):
        if self.jobs.busy:
            self.statusBar().showMessage("Waiting for plugin work to finish…", 3000)
            return
        generator = self.session.generators[kind]
        if generator is None:
            return
        wrapped = generator if kind == "word" else generator.data_generator
        dialog = ConfigDialog(self, wrapped.parser_info.full_name, wrapped.config)
        dialog.changed.connect(self.refresh_parsers)
        dialog.exec()

    def navigate(self, offset):
        if self._saving or self._closing or self._commit_pending:
            return
        self.session.navigate(offset)
        self.display_current()

    def bury(self):
        if self._saving or self._closing or self._commit_pending:
            return
        data = self.editor.draft()
        data[F.sentences] = [
            text.toPlainText().strip()
            for _, text in self.editor.sentences
            if text.toPlainText().strip()
        ]
        self.session.commit(CardStatus.BURY, data)
        self.display_current()

    def save_and_refresh(self):
        if self._saving or self._closing or self._commit_pending:
            return
        if not any(check.isChecked() for check, _ in self.editor.sentences):
            self.navigate(1)
            return
        self._commit_pending = True
        self.centralWidget().setEnabled(False)
        self.menuBar().setEnabled(False)

        def prepare():
            if self.editor.pending:
                QTimer.singleShot(30, prepare)
                return
            data = self.editor.collect()
            mode = self.config["app"]["audio_autochoose_mode"]
            explicit = any(
                item.checkState() == Qt.CheckState.Checked
                for item in self.editor.audio_items()
            )
            dictionary = data.get(F.audio_links, [])
            external = self.session.generators["audio"]
            needs_external = (
                not explicit
                and external is not None
                and (
                    mode == "all"
                    or mode in ("first_available_audio", "first_available_audio_source")
                    and not dictionary
                )
            )

            def commit(result=None):
                if result is not None:
                    groups = [
                        (default, records)
                        for default, records in self.editor.audio_groups
                        if default
                    ]
                    for group in result:
                        records = [
                            self.session.audio_record(
                                data[F.word], data, group.parser_info, source
                            )
                            for source, _ in group.result
                        ]
                        groups.append((False, records))
                    records = self.session.choose_audio(data, [], groups)
                    data[S.ADDITIONAL_DATA][S.AUDIO_DATA] = {
                        S.AUDIO_SRCS_TYPE: [r[0] for r in records],
                        S.AUDIO_SRCS: [r[1] for r in records],
                        S.AUDIO_SAVING_PATHS: [r[2] for r in records],
                    }
                    errors = [
                        group.error_message for group in result if group.error_message
                    ]
                    if errors:
                        self.statusBar().showMessage("; ".join(errors), 15000)
                self.session.commit(CardStatus.ADD, data)
                self._commit_pending = False
                self.centralWidget().setEnabled(True)
                self.menuBar().setEnabled(True)
                self.display_current()

            def failed(message):
                self._commit_pending = False
                self.centralWidget().setEnabled(True)
                self.menuBar().setEnabled(True)
                self.report_error(message)

            if needs_external:
                generator = ExternalDataGenerator(external.data_generator)
                word = self.editor.audio_query.text().strip() or data[F.word]
                self.jobs.submit(
                    lambda: self.session.fetch(
                        "audio",
                        generator,
                        word,
                        data,
                        1 if mode == "first_available_audio" else 9999,
                    ),
                    commit,
                    failed,
                )
            else:
                commit()

        prepare()

    def define_word(self, word, query=""):
        if (
            not word.strip()
            or self._lookup_pending
            or self._closing
            or self._saving
            or self._commit_pending
        ):
            return
        try:
            card_filter = get_card_filter(query) if query else None
        except Exception as exc:
            self.report_error(str(exc))
            return
        self._lookup_pending = True
        generation, generator = self.generation, self.session.generators["word"]
        self.statusBar().showMessage(self.lang.add_word_start_parsing_button_text + "…")

        def done(results):
            self._lookup_pending = False
            self.statusBar().clearMessage()
            if generation != self.generation or self._closing or self._saving:
                return
            count = sum(len(result.result) for result in results)
            if (
                count >= 2000
                and QMessageBox.question(
                    self,
                    self.lang.card_insertion_limit_exceed_title,
                    self.lang.card_insertion_limit_exceed_message.format(count),
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            errors = [
                result.error_message for result in results if result.error_message
            ]
            if self.session.insert_results(results):
                self.display_current()
            elif not errors:
                errors.append(self.lang.define_word_word_not_found_message)
            if errors:
                self.report_error("\n".join(errors))

        def failed(message):
            self._lookup_pending = False
            self.report_error(message)

        self.jobs.submit(lambda: generator.get(word.strip(), card_filter), done, failed)

    @Slot(str)
    def _capture(self, kind):
        if (
            self._saving
            or self._closing
            or self._commit_pending
            or QApplication.activeModalWidget()
        ):
            return
        text = QApplication.clipboard().text().strip()
        if kind == "word":
            self.define_word(text)
        elif text:
            self.editor.add_sentence(text, "Ctrl+c+Alt")

    def image_search(self, editor):
        revision = editor.revision
        dialog = ImageSearch(
            self,
            self.session,
            self.jobs,
            self.media_jobs,
            self.lang,
            editor.word.text().strip(),
            editor.draft(),
        )
        dialog.saved.connect(
            lambda paths: (
                editor.set_images(paths)
                if editor.active and editor.revision == revision
                else None
            )
        )
        dialog.finished.connect(
            lambda _: self.config["image_search"].update(
                starting_position=f"{dialog.x():+}{dialog.y():+}"
            )
        )
        position = re.fullmatch(
            r"([+-]\d+)([+-]\d+)", self.config["image_search"]["starting_position"]
        )
        if position:
            dialog.move(*map(int, position.groups()))
        dialog.start()
        dialog.exec()

    def preview_audio(self, record):
        self.preview_generation += 1
        generation = self.preview_generation
        if self.player is None:
            self.audio_output = QAudioOutput(self)
            self.player = QMediaPlayer(self)
            self.player.setAudioOutput(self.audio_output)
            self.player.errorOccurred.connect(
                lambda error, message: self.report_error(message) if message else None
            )
        source_type, source, destination = record
        if source_type == "local":
            self.player.setSource(QUrl.fromLocalFile(str(Path(source).resolve())))
            self.player.play()
            return
        cache = TEMP_DIR / Path(destination).name

        def done(path):
            if not self._closing and generation == self.preview_generation:
                self.player.setSource(QUrl.fromLocalFile(str(Path(path).resolve())))
                self.player.play()

        self.media_jobs.submit(
            lambda: (
                str(cache)
                if cache.exists()
                else atomic_audio(
                    source_type,
                    source,
                    cache,
                    self.config["web_audio_downloader"]["timeout"],
                )
            ),
            done,
        )

    def open_anki(self, word):
        settings = copy.deepcopy(self.config["anki"])
        query = [f'deck:"{settings["deck"]}"'] if settings["deck"] else []
        query.append(
            f'"{settings["field"]}:*{word}*"' if settings["field"] else f"*{word}*"
        )

        def request():
            response = requests.post(
                "http://localhost:8765",
                json={
                    "action": "guiBrowse",
                    "version": 6,
                    "params": {"query": " and ".join(query)},
                },
                timeout=3,
            )
            response.raise_for_status()
            result = response.json()
            if result.get("error"):
                raise ValueError(result["error"])

        self.media_jobs.submit(request)

    def web_search(self, word):
        for suffix in (" definition", " sentence examples"):
            QDesktopServices.openUrl(
                QUrl("https://www.google.com/search?q=" + quote_plus(word + suffix))
            )

    def save_files(self, checked=False, notify=True, callback=None):
        if self._saving or self._commit_pending:
            return
        self._saving = True
        self._store_geometry()
        self.centralWidget().setEnabled(False)
        self.menuBar().setEnabled(False)

        def done(_):
            self._saving = False
            self.centralWidget().setEnabled(True)
            self.menuBar().setEnabled(True)
            if notify:
                self.statusBar().showMessage(self.lang.save_files_message, 5000)
            if callback:
                callback()

        def failed(message):
            self._saving = self._closing = False
            self.centralWidget().setEnabled(True)
            self.menuBar().setEnabled(True)
            self.autosave.start()
            self.report_error(message)

        self.jobs.submit(self.session.save, done, failed)

    def _autosave(self):
        if not QApplication.activeModalWidget() and not self._closing:
            self.save_files(notify=False)

    def _download(self, records, closing=False):
        dialog = AudioDownloader(
            self,
            self.media_jobs,
            self.lang,
            copy.deepcopy(self.config["web_audio_downloader"]),
            TEMP_DIR,
        )

        def complete(success):
            if closing and success:
                self._finish_close()
            elif closing:
                self._closing = False
                self.autosave.start()

        dialog.completed.connect(complete)
        dialog.download_audio(records)
        dialog.exec()

    def download_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.lang.download_audio_choose_audio_file_title,
            str(CARDS_DIR),
            "JSON (*.json)",
        )
        if path:
            self._download(json.loads(Path(path).read_text(encoding="utf-8")))

    def management(self, dialog_type):
        if self._saving or self._closing or self._commit_pending:
            return
        if self.jobs.busy:
            self.statusBar().showMessage("Waiting for plugin work to finish…", 3000)
            return
        dialog_type(self).exec()

    def add_word_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.lang.add_word_window_title)
        layout = QFormLayout(dialog)
        word, query = QLineEdit(), QLineEdit()
        layout.addRow(self.lang.add_word_entry_placeholder, word)
        layout.addRow(self.lang.add_word_additional_filter_entry_placeholder, query)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addRow(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec():
            self.define_word(word.text(), query.text())

    def find_dialog(self):
        query, ok = QInputDialog.getText(
            self,
            self.lang.find_dialog_find_window_title,
            self.lang.add_word_additional_filter_entry_placeholder,
        )
        if not ok:
            return
        try:
            if query.startswith("->"):
                self.navigate(int(query[2:]))
                return
            if not query.strip():
                raise ValueError(self.lang.find_dialog_empty_query_message)
            card_filter = get_card_filter(query)
            positions = [self.session.deck.get_pointer_position()] + [
                index
                for index in range(
                    self.session.deck.get_pointer_position() + 1, len(self.session.deck)
                )
                if card_filter(self.session.deck[index][1])
            ]
            if len(positions) == 1:
                raise ValueError(self.lang.find_dialog_nothing_found_message)
        except Exception as exc:
            self.report_error(str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.lang.find_dialog_find_window_title)
        row = QHBoxLayout(dialog)
        label = QLabel()
        previous, following = QPushButton("<"), QPushButton(">")
        index = 0

        def rotate(offset):
            nonlocal index
            index = min(max(0, index + offset), len(positions) - 1)
            self.navigate(positions[index] - self.session.deck.get_pointer_position())
            label.setText(f"{index + 1}/{len(positions)}")
            previous.setEnabled(index > 0)
            following.setEnabled(index < len(positions) - 1)

        previous.clicked.connect(lambda: rotate(-1))
        following.clicked.connect(lambda: rotate(1))
        row.addWidget(previous)
        row.addWidget(label)
        row.addWidget(following)
        rotate(0)
        dialog.exec()

    def statistics(self):
        lines = [
            f"{label}: {self.session.saved.get_card_status_stats(status)}"
            for label, status in [
                (self.lang.statistics_dialog_added_label, CardStatus.ADD),
                (self.lang.statistics_dialog_buried_label, CardStatus.BURY),
                (self.lang.statistics_dialog_skipped_label, CardStatus.SKIP),
            ]
        ]
        lines += [
            f"{key}: {value}" for key, value in self.config["directories"].items()
        ]
        lines.append(
            f"{self.lang.statistics_dialog_cards_left_label}: {self.session.deck.get_n_cards_left()}"
        )
        text_dialog(
            self, self.lang.statistics_dialog_statistics_window_title, "\n".join(lines)
        )

    def query_help(self):
        text_dialog(
            self,
            self.lang.query_language_window_title,
            self.lang.query_language_docs
            + "\n\n"
            + self.session.generators["word"].scheme_docs,
        )

    def change_media_dir(self):
        path = QFileDialog.getExistingDirectory(
            self,
            self.lang.choose_media_dir_message,
            self.config["directories"]["media_dir"],
        )
        if path:
            self.config["directories"]["media_dir"] = path

    def change_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.lang.choose_deck_file_message, str(CARDS_DIR), "JSON (*.json)"
        )
        if path:
            self._open_deck(path)

    def create_file(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.lang.create_file_choose_dir_message,
            str(WORDS_DIR / "custom.json"),
            "JSON (*.json)",
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        # QFileDialog handles overwrite confirmation before this point.
        self._open_deck(path, create=True)

    def _open_deck(self, path, create=False):
        directory = QFileDialog.getExistingDirectory(
            self,
            self.lang.choose_save_dir_message,
            self.config["directories"]["last_save_dir"],
        )
        if not directory:
            return

        def open_saved():
            try:
                if create:
                    Path(path).write_text("[]", encoding="utf-8")
                self.session.open_deck(path)
                self.config["directories"]["last_save_dir"] = directory
                self.display_current()
            except Exception as exc:
                self.report_error(str(exc))

        self.save_files(notify=False, callback=open_saved)

    def closeEvent(self, event):
        if self._force_close:
            event.accept()
            return
        event.ignore()
        if self._closing or self._saving or self._commit_pending:
            return
        if (
            QMessageBox.question(
                self, self.lang.on_closing_message_title, self.lang.on_closing_message
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self._closing = True
        self.autosave.stop()
        if self.player is not None:
            self.player.stop()
        self.save_files(
            notify=False,
            callback=lambda: self._download(
                self.session.saved.get_audio_data(CardStatus.ADD), closing=True
            ),
        )

    def _finish_close(self):
        if self.jobs.busy or self.media_jobs.busy:
            QTimer.singleShot(30, self._finish_close)
            return
        self.binder.stop()
        self._force_close = True
        self.close()


def main():
    application = QApplication.instance() or QApplication(sys.argv)
    application.setApplicationName("Dict2Flashcards")
    try:
        window = App()
    except Exception as exc:
        QMessageBox.critical(None, "Dict2Flashcards", str(exc))
        return 1
    if not window.ready:
        return 0
    window.show()
    return application.exec()
