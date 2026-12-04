"""Management dialogs built from Qt widgets and the shared card editor."""

import copy
import json
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..app_utils.decks import CardStatus, SavedDataDeck as S
from ..configuration import SECTION_DOCS
from ..consts import CardFields as F, ParserType, TypedParserName
from ..plugins_management.config_management import Config
from .editor import CardEditor


def text_dialog(parent, title, text):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(750, 550)
    layout = QVBoxLayout(dialog)
    display = QPlainTextEdit(text)
    display.setReadOnly(True)
    layout.addWidget(display)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()


class ConfigDialog(QDialog):
    changed = Signal()

    def __init__(self, app, name, config, save=None):
        super().__init__(app)
        self.app, self.config = app, config
        self.save_action = save or config.save
        self.setWindowTitle(f"{name} {app.lang.configuration_window_conf_window_title}")
        self.resize(850, 600)
        layout = QVBoxLayout(self)
        splitter = QSplitter()
        self.text = QPlainTextEdit(
            json.dumps(config.data, indent=4, ensure_ascii=False)
        )
        docs = QPlainTextEdit(config.docs)
        docs.setReadOnly(True)
        splitter.addWidget(self.text)
        splitter.addWidget(docs)
        layout.addWidget(splitter, 1)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        self.error.hide()
        layout.addWidget(self.error)
        row = QHBoxLayout()
        restore = QPushButton(
            app.lang.configuration_window_restore_defaults_button_text
        )
        restore.clicked.connect(
            lambda: self.text.setPlainText(
                json.dumps(config.default_scheme, indent=4, ensure_ascii=False)
            )
        )
        row.addWidget(restore)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        row.addWidget(self.buttons)
        layout.addLayout(row)
        self.saving = False

    def save(self):
        try:
            data = json.loads(self.text.toPlainText())
            if not isinstance(data, dict):
                raise ValueError(
                    self.app.lang.configuration_window_bad_json_scheme_message
                )
            errors = self.config.validate_config(
                copy.deepcopy(data), self.config.validation_scheme
            )
            if errors:
                raise ValueError(str(errors))
        except (ValueError, TypeError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.saving = True
        self.setEnabled(False)

        def action():
            previous = self.config.data
            try:
                self.config.data = data
                self.save_action()
            except Exception:
                self.config.data = previous
                raise

        def done(_):
            self.saving = False
            self.changed.emit()
            self.accept()

        def failed(message):
            self.saving = False
            self.setEnabled(True)
            self.error.setText(message)
            self.error.show()

        self.app.jobs.submit(action, done, failed)

    def reject(self):
        if not self.saving:
            super().reject()


class SettingsDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle(app.lang.settings_menu_label)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        session, lang = app.session, app.lang
        self.options = []
        for section, key, label, values in [
            (
                "app",
                "theme",
                lang.settings_themes_label_text,
                session.plugins.themes.loaded,
            ),
            (
                "app",
                "language_package",
                lang.settings_language_label_text,
                session.plugins.language_packages.loaded,
            ),
            (
                "deck",
                "card_processor",
                lang.settings_card_processor_label_text,
                session.plugins.card_processors.loaded,
            ),
            (
                "deck",
                "saving_format",
                lang.settings_format_processor_label_text,
                session.plugins.deck_saving_formats.loaded,
            ),
            (
                "app",
                "audio_autochoose_mode",
                lang.settings_audio_autopick_label_text,
                [
                    "off",
                    "first_default_audio",
                    "all_default_audios",
                    "first_available_audio",
                    "first_available_audio_source",
                    "all",
                ],
            ),
        ]:
            combo = QComboBox()
            for value in values:
                caption = value
                if key == "audio_autochoose_mode":
                    caption = getattr(
                        lang,
                        {
                            "off": "settings_audio_autopick_off",
                            "first_default_audio": "settings_audio_autopick_first_default_audio",
                            "all_default_audios": "settings_audio_autopick_all_default_audios",
                            "first_available_audio": "settings_audio_autopick_first_available_audio",
                            "first_available_audio_source": "settings_audio_autopick_first_available_audio_source",
                            "all": "settings_audio_autopick_all",
                        }[value],
                    )
                combo.addItem(caption, value)
            combo.setCurrentIndex(max(0, combo.findData(session.config[section][key])))
            form.addRow(label, combo)
            self.options.append((section, key, combo))
        self.anki_deck = QLineEdit(session.config["anki"]["deck"])
        self.anki_field = QLineEdit(session.config["anki"]["field"])
        form.addRow(lang.anki_dialog_anki_deck_entry_placeholder, self.anki_deck)
        form.addRow(lang.anki_dialog_anki_field_entry_placeholder, self.anki_field)
        for section, label in [
            ("image_search", lang.settings_image_search_configuration_label_text),
            (
                "web_audio_downloader",
                lang.setting_web_audio_downloader_configuration_label_text,
            ),
            (
                "extern_audio_placer",
                lang.settings_extern_audio_placer_configuration_label_text,
            ),
            (
                "extern_sentence_placer",
                lang.settings_extern_sentence_placer_configuration_label,
            ),
        ]:
            button = QPushButton("</>")
            button.clicked.connect(
                lambda checked=False, s=section, title=label: self.configure_section(
                    s, title
                )
            )
            form.addRow(label, button)
        configure_format = QPushButton("</>")
        configure_format.clicked.connect(self.configure_format)
        form.addRow(
            lang.settings_format_processor_configuration_label, configure_format
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def configure_section(self, section, label):
        session = self.app.session
        config = Config(
            copy.deepcopy(session.config.validation_scheme[section]),
            SECTION_DOCS.get(section, ""),
            copy.deepcopy(session.config[section]),
        )

        def save():
            session.config[section] = copy.deepcopy(config.data)
            session.config.save()

        ConfigDialog(self.app, label, config, save).exec()

    def configure_format(self):
        combo = next(
            combo for section, key, combo in self.options if key == "saving_format"
        )
        config = self.app.session.plugins.get_deck_saving_formats(
            combo.currentData()
        ).config
        ConfigDialog(
            self.app,
            self.app.lang.settings_format_processor_configuration_label,
            config,
        ).exec()

    def save(self):
        session = self.app.session
        previous_language = session.config["app"]["language_package"]
        values = [
            (section, key, combo.currentData()) for section, key, combo in self.options
        ]
        anki = {
            "deck": self.anki_deck.text().strip(),
            "field": self.anki_field.text().strip(),
        }
        self.setEnabled(False)

        def action():
            previous = copy.deepcopy(session.config.data)
            try:
                for section, key, value in values:
                    session.config[section][key] = value
                session.config["anki"] = anki
                session.config.save()
            except Exception:
                session.config.data = previous
                raise

        def done(_):
            self.app.apply_theme()
            if previous_language != session.config["app"]["language_package"]:
                QMessageBox.information(
                    self,
                    self.app.lang.settings_menu_label,
                    self.app.lang.restart_app_text,
                )
            self.accept()

        def failed(message):
            self.setEnabled(True)
            self.app.report_error(message)

        self.app.jobs.submit(action, done, failed)


class SavedBrowser(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app, self.current = app, None
        self.setWindowTitle(app.lang.added_cards_browser_menu_label)
        self.resize(1200, 800)
        self.setModal(True)
        layout = QVBoxLayout(self)
        splitter = QSplitter()
        splitter.setHandleWidth(10)
        splitter.setChildrenCollapsible(False)
        splitter.setStyleSheet("""
            QSplitter::handle:horizontal { background: palette(mid); margin: 0 2px; }
            QSplitter::handle:horizontal:hover { background: palette(highlight); }
        """)
        layout.addWidget(splitter)
        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(
            [
                app.lang.word_text_placeholder,
                app.lang.definition_text_placeholder,
                app.lang.sentence_text_placeholder_prefix,
            ]
        )
        for index, page in enumerate(app.session.saved):
            if page[S.CARD_STATUS] == CardStatus.ADD:
                self._append_row(index, page[S.CARD_DATA])
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        splitter.addWidget(self.table)
        self.editor = CardEditor(app.session, app.jobs, app.lang, saved=True)
        app.connect_editor(self.editor)
        self.editor.setEnabled(False)
        splitter.addWidget(self.editor)
        splitter.handle(1).setToolTip("Drag to resize the table and editor")
        splitter.setSizes([350, 850])
        self.table.selectionModel().currentRowChanged.connect(self.selected)
        if self.model.rowCount():
            self.table.selectRow(0)

    def _append_row(self, index, card):
        items = [
            QStandardItem(str(value).replace("\n", " "))
            for value in (
                card.get(F.word, ""),
                card.get(F.definition, ""),
                " | ".join(card.get(F.sentences, [])),
            )
        ]
        items[0].setData(index)
        self.model.appendRow(items)

    def save_current(self):
        if self.current is None:
            return
        row, index = self.current
        data = self.editor.collect(auto_audio=False)
        self.app.session.replace_saved(index, data)
        for column, value in enumerate(
            (data[F.word], data[F.definition], " | ".join(data[F.sentences]))
        ):
            self.model.item(row, column).setText(str(value).replace("\n", " "))

    def selected(self, current, previous):
        self.save_current()
        index = self.model.item(current.row(), 0).data()
        self.current = current.row(), index
        page = self.app.session.saved[index]
        data = page[S.CARD_DATA].to_dict()
        data[S.ADDITIONAL_DATA] = copy.deepcopy(
            page.to_dict().get(S.ADDITIONAL_DATA, {})
        )
        self.editor.setEnabled(True)
        self.editor.set_data("", data)

    def done(self, result):
        self.save_current()
        self.editor.deactivate()
        super().done(result)

    def closeEvent(self, event):
        self.reject()
        event.accept()


class ChainsDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle(app.lang.chain_management_menu_label)
        self.resize(800, 500)
        layout = QVBoxLayout(self)
        self.kind = QComboBox()
        for key, label in [
            ("word", app.lang.chain_management_word_parsers_option),
            ("sentence", app.lang.chain_management_sentence_parsers_option),
            ("image", app.lang.chain_management_image_parsers_option),
            ("audio", app.lang.chain_management_audio_getters_option),
        ]:
            self.kind.addItem(label, key)
        layout.addWidget(self.kind)
        self.model = QStandardItemModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        for label, action in [
            (
                app.lang.chain_management_call_chain_building_button_text,
                lambda: self.edit(False),
            ),
            (app.lang.chain_management_pop_up_menu_edit_label, lambda: self.edit(True)),
            (app.lang.chain_management_pop_up_menu_remove_label, self.remove),
        ]:
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.refresh()

    @property
    def key(self):
        from ..application import CHAIN_KEYS

        return CHAIN_KEYS[self.kind.currentData()]

    def refresh(self):
        self.model.clear()
        self.model.setHorizontalHeaderLabels(
            [
                self.app.lang.chain_management_existing_chains_treeview_name_column,
                self.app.lang.chain_management_existing_chains_treeview_chain_column,
            ]
        )
        for name, info in self.app.session.chains[self.key].items():
            self.model.appendRow(
                [
                    QStandardItem(name),
                    QStandardItem(" → ".join(p.full_name for p in info["chain"])),
                ]
            )
        self.table.horizontalHeader().setStretchLastSection(True)

    def selected(self):
        index = self.table.currentIndex()
        return self.model.item(index.row(), 0).text() if index.isValid() else None

    def edit(self, editing):
        old_name = self.selected() if editing else None
        if editing and old_name is None:
            return
        storage = self.app.session.chains
        dialog = QDialog(self)
        dialog.setWindowTitle(self.app.lang.chain_management_menu_label)
        dialog.resize(650, 450)
        layout = QVBoxLayout(dialog)
        name = QLineEdit(old_name or "")
        name.setPlaceholderText(
            self.app.lang.chain_management_chain_name_entry_placeholder
        )
        layout.addWidget(name)
        available = QComboBox()
        blocked = (
            set(storage.get_dependent_chains(self.key, old_name)) | {old_name}
            if old_name
            else set()
        )
        for full_name in self.app.session.parser_names(self.kind.currentData()):
            if full_name == "default":
                continue
            info = TypedParserName.split_full_name(full_name)
            if info.parser_t != ParserType.chain or info.name not in blocked:
                available.addItem(full_name)
        layout.addWidget(available)
        sequence = QListWidget()
        if old_name:
            sequence.addItems(
                [info.full_name for info in storage[self.key][old_name]["chain"]]
            )
        sequence.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        layout.addWidget(sequence)
        row = QHBoxLayout()
        add = QPushButton("+")
        add.clicked.connect(
            lambda: (
                sequence.addItem(available.currentText())
                if available.currentText()
                else None
            )
        )
        remove = QPushButton("−")
        remove.clicked.connect(lambda: sequence.takeItem(sequence.currentRow()))
        row.addWidget(add)
        row.addWidget(remove)
        layout.addLayout(row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)

        def save():
            new_name = name.text().strip()
            if (
                not new_name
                or (new_name != old_name and new_name in storage[self.key])
                or not sequence.count()
            ):
                QMessageBox.warning(
                    dialog,
                    self.app.lang.error_title,
                    "Choose a unique, nonempty name and at least one parser.",
                )
                return
            parsers = [
                TypedParserName.split_full_name(sequence.item(i).text())
                for i in range(sequence.count())
            ]
            key = self.key
            kind = self.kind.currentData()

            def action():
                entries = storage[key]
                config_name = (
                    entries[old_name]["config_name"]
                    if old_name
                    else f"{uuid4().hex}.json"
                )
                if old_name and old_name != new_name:
                    entries.pop(old_name)
                    for entry in entries.values():
                        entry["chain"] = [
                            TypedParserName(p.parser_t, new_name)
                            if p.parser_t == ParserType.chain and p.name == old_name
                            else p
                            for p in entry["chain"]
                        ]
                    selected = self.app.session.config["scrappers"][kind]
                    if selected["type"] == "chain" and selected["name"] == old_name:
                        selected["name"] = new_name
                entries[new_name] = {"chain": parsers, "config_name": config_name}
                storage.compute_chains_dependencies()
                storage.save()
                self.app.session.reset_generators()

            def done(_):
                self.app.refresh_parsers()
                self.refresh()
                dialog.accept()

            dialog.setEnabled(False)

            def failed(message):
                dialog.setEnabled(True)
                self.app.report_error(message)

            self.app.jobs.submit(action, done, failed)

        buttons.accepted.connect(save)
        dialog.exec()

    def remove(self):
        name = self.selected()
        if name is None:
            return
        storage, key = self.app.session.chains, self.key
        names = [name, *storage.get_dependent_chains(key, name)]
        if (
            QMessageBox.question(
                self,
                self.app.lang.chain_management_menu_label,
                "Remove: " + ", ".join(names) + "?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def action():
            for item in names:
                storage[key].pop(item, None)
            storage.compute_chains_dependencies()
            storage.save()
            self.app.session.reset_generators()

        def done(_):
            self.app.refresh_parsers()
            self.refresh()

        self.app.jobs.submit(action, done)
