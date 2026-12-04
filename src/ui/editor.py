"""One card editor shared by the mining window and saved-card browser."""

import copy
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTreeView,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..app_utils.cards import Card
from ..app_utils.decks import SavedDataDeck as S
from ..consts import CardFields as F, ParserType, TypedParserName
from ..plugins_loading.wrappers import ExternalDataGenerator
from .widgets import SentenceTextEdit


class CardEditor(QWidget):
    parserChanged = Signal(str, str)
    configureRequested = Signal(str)
    imagesRequested = Signal(object)
    previewRequested = Signal(object)
    ankiRequested = Signal(str)
    browseRequested = Signal(str)
    failed = Signal(str)

    def __init__(self, session, jobs, lang, parent=None, saved=False):
        super().__init__(parent)
        self.session, self.jobs, self.lang = session, jobs, lang
        self.saved_editor = saved
        self.revision = 0
        self.active = True
        self.data, self.source = {}, ""
        self.sentences, self.audio_groups = [], []
        self.sentence_groups, self.audio_sections = [], {}
        self.generators, self.selectors = {}, {}
        self.pending = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.header = QHBoxLayout()
        self.header.setSpacing(3)
        for label, action in [
            (lang.anki_button_text, self.ankiRequested),
            (lang.browse_button_text, self.browseRequested),
        ]:
            button = QPushButton(label)
            button.clicked.connect(
                lambda checked=False, signal=action: signal.emit(
                    self.word.text().strip()
                )
            )
            self.header.addWidget(button)
        layout.addLayout(self.header)
        # The source is available in the window title and field tooltip, rather
        # than consuming a row in the editing surface.
        self.source_label = QLabel(self)
        self.source_label.hide()
        self.word = QLineEdit()
        self.word.setPlaceholderText(lang.word_text_placeholder)
        self.word.setAccessibleName(lang.word_text_placeholder)
        layout.addWidget(self.word)
        self.special = QLabel()
        self.special.setWordWrap(True)
        self.special.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.special.setFrameShape(QFrame.Shape.StyledPanel)
        self.special.setContentsMargins(3, 2, 3, 2)
        self.special.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        # Reserve notes space for every card, matching the dictionary tags area.
        self.special.setMinimumHeight(self.special.fontMetrics().lineSpacing() * 2 + 6)
        layout.addWidget(self.special)
        self.definition = QPlainTextEdit()
        self.definition.setPlaceholderText(lang.definition_text_placeholder)
        self.definition.setAccessibleName(lang.definition_text_placeholder)
        self.definition.setMinimumHeight(65)
        self.definition.setMaximumHeight(100)
        layout.addWidget(self.definition)
        self.tags = QLabel()
        self.tags.setWordWrap(True)
        self.tags.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tags.setFrameShape(QFrame.Shape.StyledPanel)
        self.tags.setContentsMargins(3, 2, 3, 2)
        self.tags.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        # Reserve the original two-line tags area even for untagged cards.
        self.tags.setMinimumHeight(self.tags.fontMetrics().lineSpacing() * 2 + 6)
        layout.addWidget(self.tags)

        image_row = self._parser_row("image")
        self.images_button = QPushButton(lang.fetch_images_button_normal_text)
        self.images_button.clicked.connect(lambda: self.imagesRequested.emit(self))
        image_row.insertWidget(0, self.images_button, 1)
        layout.addLayout(image_row)
        # Saved image paths are exposed as a tooltip on the image action.
        self.image_paths = QLabel(self)
        self.image_paths.hide()
        self.navigation = QHBoxLayout()
        self.navigation.setSpacing(3)
        layout.addLayout(self.navigation)

        sentence_row = self._parser_row("sentence")
        self.fetch_sentences = QPushButton(lang.fetch_ext_sentences_button)
        self.fetch_sentences.clicked.connect(self.load_sentences)
        sentence_row.insertWidget(0, self.fetch_sentences, 1)
        layout.addLayout(sentence_row)
        self.sentence_query = QLineEdit()
        self.sentence_query.setPlaceholderText(lang.sentence_search_entry_text)
        self.sentence_query.setAccessibleName(lang.sentence_search_entry_text)
        layout.addWidget(self.sentence_query)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(100)
        self.sentence_container = QWidget()
        self.sentence_layout = QVBoxLayout(self.sentence_container)
        self.sentence_layout.setContentsMargins(0, 0, 0, 0)
        self.sentence_layout.setSpacing(0)
        self.sentence_layout.addStretch()
        scroll.setWidget(self.sentence_container)
        layout.addWidget(scroll, 1)

        audio_row = self._parser_row("audio")
        self.fetch_audio = QPushButton(lang.fetch_audio_data_button_text)
        self.fetch_audio.clicked.connect(self.load_audio)
        audio_row.insertWidget(0, self.fetch_audio, 1)
        layout.addLayout(audio_row)
        self.audio_query = QLineEdit()
        self.audio_query.setPlaceholderText(lang.audio_search_entry_text)
        self.audio_query.setAccessibleName(lang.audio_search_entry_text)
        layout.addWidget(self.audio_query)
        self.audio_model = QStandardItemModel(self)
        self.audio_list = QTreeView()
        self.audio_list.setModel(self.audio_model)
        self.audio_list.setHeaderHidden(True)
        self.audio_list.setRootIsDecorated(False)
        self.audio_list.setIndentation(0)
        self.audio_list.setItemsExpandable(False)
        self.audio_list.doubleClicked.connect(self.preview_audio)
        self.audio_list.setMinimumHeight(55)
        self.audio_list.setMaximumHeight(95)
        self.audio_list.setWordWrap(True)
        self.audio_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        audio_body = QHBoxLayout()
        audio_body.setSpacing(3)
        audio_body.addWidget(self.audio_list, 1)
        self.play_button = QPushButton("▶")
        self.play_button.setMaximumWidth(32)
        self.play_button.setToolTip(lang.play_audio_playaudio_window_title)
        self.play_button.clicked.connect(
            lambda: self.preview_audio(self.audio_list.currentIndex())
        )
        audio_body.addWidget(self.play_button)
        layout.addLayout(audio_body)
        self.footer = QHBoxLayout()
        self.footer.setSpacing(3)
        self.user_tags = QLineEdit()
        self.user_tags.setPlaceholderText(lang.user_tags_field_placeholder)
        self.user_tags.setAccessibleName(lang.user_tags_field_placeholder)
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText("Prefix")
        self.prefix.setToolTip("Hierarchical tag prefix")
        self.prefix.setMaximumWidth(80)
        self.footer.addWidget(self.user_tags, 1)
        self.footer.addWidget(self.prefix)
        layout.addLayout(self.footer)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.update_parsers()

    def _parser_row(self, kind):
        row = QHBoxLayout()
        row.setSpacing(3)
        selector = QComboBox()
        selector.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        selector.setMinimumContentsLength(10)
        selector.activated.connect(
            lambda index: self._select_parser(kind, selector.currentText())
        )
        self.selectors[kind] = selector
        row.addWidget(selector, 1)
        configure = QPushButton("</>")
        configure.setMaximumWidth(42)
        configure.clicked.connect(lambda: self.configureRequested.emit(kind))
        configure.setObjectName(kind + "_configuration")
        row.addWidget(configure)
        return row

    def _select_parser(self, kind, name):
        self.revision += 1
        self.pending.clear()
        self.parserChanged.emit(kind, name)

    def update_parsers(self):
        self.revision += 1
        self.pending.clear()
        for kind, selector in self.selectors.items():
            selector.blockSignals(True)
            selector.clear()
            selector.addItems(self.session.parser_names(kind))
            generator = self.session.generators[kind]
            selector.setCurrentText(
                generator.parser_info.full_name if generator else "default"
            )
            selector.blockSignals(False)
        self.generators = {
            kind: ExternalDataGenerator(gen.data_generator) if gen else None
            for kind, gen in self.session.generators.items()
            if kind != "word"
        }
        self.fetch_audio.setEnabled(self.generators["audio"] is not None)
        self.findChild(QPushButton, "audio_configuration").setEnabled(
            self.generators["audio"] is not None
        )
        self.fetch_sentences.setEnabled(True)

    def set_data(self, source, data):
        self.update_parsers()
        self.data, self.source = copy.deepcopy(data), source
        self.source_label.setText(source)
        self.word.setToolTip(source)
        self.word.setText(data.get(F.word, ""))
        self.definition.setPlainText(data.get(F.definition, ""))
        self.special.setText(" ".join(data.get(F.special, [])))
        self.tags.setText(Card.get_str_dict_tags(data))
        self.sentence_query.setText(self.word.text())
        self.audio_query.setText(self.word.text())
        additional = data.get(S.ADDITIONAL_DATA, {})
        self.user_tags.setText(additional.get(S.USER_TAGS, ""))
        self.prefix.setText(
            additional.get(
                S.HIERARCHICAL_PREFIX,
                self.session.config["deck"]["tags_hierarchical_pref"],
            )
        )
        self._show_image_paths()
        while self.sentence_layout.count() > 1:
            item = self.sentence_layout.takeAt(0)
            item.widget().deleteLater()
        self.sentences.clear()
        self.sentence_groups.clear()
        for sentence in data.get(F.sentences, []):
            if sentence.strip():
                self.add_sentence(sentence, picked=self.saved_editor)
        self.add_sentence("")
        self.audio_model.clear()
        self.audio_groups.clear()
        self.audio_sections.clear()
        self.audio_list.hide()
        self.play_button.hide()
        previous = additional.get(S.AUDIO_DATA, {})
        if previous:
            records = list(
                zip(
                    previous[S.AUDIO_SRCS_TYPE],
                    previous[S.AUDIO_SRCS],
                    previous[S.AUDIO_SAVING_PATHS],
                )
            )
            self._add_audio_group(
                f"Saved audio: {self.word.text()}",
                records,
                [Path(record[2]).name for record in records],
                True,
                False,
            )
        links = data.get(F.audio_links, [])
        if links:
            parser = TypedParserName.split_full_name(source).name if source else ""
            info = TypedParserName(ParserType.web, f"dict! {parser}")
            records = [
                self.session.audio_record(self.word.text(), data, info, link)
                for link in links
            ]
            self._add_audio_group(
                f"{info.full_name}: {self.word.text()}",
                records,
                ["" for _ in records],
                False,
                True,
            )
        self.status.clear()
        self.status.hide()
        if self.generators["audio"] is not None and self.word.text():
            self.load_audio(silent=True)

    def add_sentence(self, sentence, source="", picked=False):
        if not self.sentence_groups or self.sentence_groups[-1][0] != source:
            group = QGroupBox(source) if source else QWidget()
            group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(0)
            self.sentence_groups.append((source, group_layout))
            self.sentence_layout.insertWidget(self.sentence_layout.count() - 1, group)
        group_layout = self.sentence_groups[-1][1]
        row = QWidget()
        row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        check = QPushButton(str(len(self.sentences) + 1))
        check.setCheckable(True)
        check.setMaximumWidth(32)
        check.setStyleSheet(
            "QPushButton:checked {background-color: palette(highlight); color: palette(highlighted-text);}"
        )
        text = SentenceTextEdit(sentence)
        text.setPlaceholderText(self.lang.sentence_text_placeholder_prefix)
        text.setToolTip(source)
        layout.addWidget(text, 1)
        layout.addWidget(check)

        def highlight(selected):
            text.setReadOnly(selected)
            text.setStyleSheet(
                "QPlainTextEdit {border: 1px solid palette(highlight);}"
                if selected
                else ""
            )

        check.toggled.connect(highlight)
        check.setChecked(picked)
        highlight(picked)
        self.sentences.append((check, text))
        group_layout.addWidget(row)

    def choose_sentence(self, index):
        if 0 <= index < len(self.sentences):
            check, _ = self.sentences[index]
            check.setChecked(not check.isChecked())

    def _fetch(self, kind, query, batch, callback, silent=False):
        if kind in self.pending or self.generators[kind] is None:
            return
        self.pending.add(kind)
        revision = self.revision
        generator, word = (
            self.generators[kind],
            query.strip() or self.word.text().strip(),
        )
        data = self.draft()
        button = self.fetch_audio if kind == "audio" else self.fetch_sentences
        button.setEnabled(False)
        self.status.clear()
        self.status.hide()

        def done(results):
            if not self.active or revision != self.revision:
                return
            self.pending.discard(kind)
            button.setEnabled(True)
            callback(results, word, data)
            errors = [
                f"{r.parser_info.full_name}: {r.error_message}"
                for r in results
                if r.error_message
            ]
            if errors:
                self.status.setText("\n".join(errors))
                self.status.show()
                if not any(result.result for result in results):
                    # A failed request must be retried on the next button click,
                    # rather than treated as an exhausted successful search.
                    self.generators[kind] = ExternalDataGenerator(
                        generator.data_generator
                    )
                if not silent:
                    self.failed.emit("\n".join(errors))

        def failed(message):
            if self.active and revision == self.revision:
                self.pending.discard(kind)
                button.setEnabled(True)
                self.generators[kind] = ExternalDataGenerator(generator.data_generator)
                self.status.setText(message)
                self.status.show()
                if not silent:
                    self.failed.emit(message)

        self.jobs.submit(
            lambda: self.session.fetch(kind, generator, word, data, batch), done, failed
        )

    def load_sentences(self):
        def show(results, word, data):
            for result in results:
                for sentence in result.result:
                    self.add_sentence(
                        sentence, f"{result.parser_info.full_name}: {word}"
                    )

        self._fetch(
            "sentence",
            self.sentence_query.text(),
            max(
                1,
                self.session.config["extern_sentence_placer"]["n_sentences_per_batch"],
            ),
            show,
        )

    def load_audio(self, checked=False, silent=False):
        def show(results, word, data):
            for result in results:
                records = [
                    self.session.audio_record(word, data, result.parser_info, source)
                    for source, _ in result.result
                ]
                self._add_audio_group(
                    f"{result.parser_info.full_name}: {word}",
                    records,
                    [info for _, info in result.result],
                    False,
                    False,
                )
            if not any(result.result for result in results) and not silent:
                self.status.setText(
                    self.lang.display_audio_getter_results_audio_not_found_message
                )
                self.status.show()

        self._fetch(
            "audio",
            self.audio_query.text(),
            max(1, self.session.config["extern_audio_placer"]["n_audios_per_batch"]),
            show,
            silent,
        )

    def _add_audio_group(self, label, records, descriptions, picked, default):
        added = []
        existing = {tuple(item.data()) for item in self.audio_items()}
        section = self.audio_sections.get(label)
        for record, description in zip(records, descriptions):
            if tuple(record) in existing:
                continue
            if section is None:
                section = QStandardItem(label)
                section.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.audio_model.appendRow(section)
                self.audio_sections[label] = section
            item = QStandardItem(description or Path(record[2]).name)
            item.setEditable(False)
            item.setCheckable(True)
            item.setCheckState(
                Qt.CheckState.Checked if picked else Qt.CheckState.Unchecked
            )
            item.setData(record)
            section.appendRow(item)
            added.append(record)
            existing.add(tuple(record))
        if added:
            self.audio_groups.append((default, added))
            self.audio_list.show()
            self.audio_list.expand(section.index())
            self.play_button.show()
            if not self.audio_list.currentIndex().isValid():
                self.audio_list.setCurrentIndex(section.child(0).index())

    def audio_items(self):
        for i in range(self.audio_model.rowCount()):
            section = self.audio_model.item(i)
            for j in range(section.rowCount()):
                yield section.child(j)

    def preview_audio(self, index):
        if index.isValid():
            record = self.audio_model.itemFromIndex(index).data()
            if record is not None:
                self.previewRequested.emit(record)

    def draft(self):
        data = copy.deepcopy(self.data)
        data[F.word] = self.word.text().strip()
        data[F.definition] = self.definition.toPlainText().strip()
        additional = data.setdefault(S.ADDITIONAL_DATA, {})
        # Always assign, so clearing a previously saved tag actually removes it.
        additional[S.USER_TAGS] = self.user_tags.text().strip()
        additional[S.HIERARCHICAL_PREFIX] = self.prefix.text().strip()
        return data

    def collect(self, auto_audio=True):
        data = self.draft()
        data[F.sentences] = [
            text.toPlainText().strip() or data[F.word]
            for check, text in self.sentences
            if check.isChecked()
        ]
        explicit = [
            item.data()
            for item in self.audio_items()
            if item.checkState() == Qt.CheckState.Checked
        ]
        records = (
            self.session.choose_audio(data, explicit, self.audio_groups)
            if auto_audio
            else explicit
        )
        data[S.ADDITIONAL_DATA][S.AUDIO_DATA] = {
            S.AUDIO_SRCS_TYPE: [record[0] for record in records],
            S.AUDIO_SRCS: [record[1] for record in records],
            S.AUDIO_SAVING_PATHS: [record[2] for record in records],
        }
        return data

    def set_images(self, paths):
        self.data.setdefault(S.ADDITIONAL_DATA, {})[S.SAVED_IMAGES_PATHS] = paths
        self._show_image_paths()

    def _show_image_paths(self):
        paths = self.data.get(S.ADDITIONAL_DATA, {}).get(S.SAVED_IMAGES_PATHS, [])
        self.image_paths.setText("\n".join(paths))
        self.images_button.setToolTip("\n".join(paths))
        self.images_button.setText(
            self.lang.fetch_images_button_normal_text
            + (
                self.lang.fetch_images_button_image_link_encountered_postfix
                if self.data.get(F.img_links) or paths
                else ""
            )
        )

    def deactivate(self):
        self.active = False
        self.revision += 1
