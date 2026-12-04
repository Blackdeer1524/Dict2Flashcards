"""Qt image browser with clipboard, MIME drag/drop, and safe save-on-close."""

import copy
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
)

from ..plugins_loading.wrappers import ExternalDataGenerator
from ..ui.media import fetch_bytes, save_images, scaled_image


class _ImageTileDelegate(QStyledItemDelegate):
    # Each tile is rendered by its tool button, including its selection counter.
    def paint(self, painter, option, index):
        pass

    def sizeHint(self, option, index):
        return index.data(Qt.ItemDataRole.SizeHintRole)

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)


class ImageSearch(QDialog):
    saved = Signal(list)

    def __init__(self, parent, session, jobs, media_jobs, lang, word, data):
        super().__init__(parent)
        self.session, self.jobs, self.media_jobs, self.lang = (
            session,
            jobs,
            media_jobs,
            lang,
        )
        self.word, self.data = word, copy.deepcopy(data)
        self.config = copy.deepcopy(session.config["image_search"])
        self.processor = session.processor
        self.directory = session.config["directories"]["media_dir"]
        self.provider = session.config["scrappers"]["image"]["name"]
        self.generation = 0
        self.urls = deque(data.get("image_links") or [])
        self.images = []
        self.pending = self.saving = self.close_requested = False
        self._closed = False
        self.finished.connect(self._mark_closed)
        self.exhausted = False
        self.setWindowTitle(lang.image_search_title)
        self.setModal(True)
        self.resize(850, 600)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        search = QHBoxLayout()
        self.query = QLineEdit(word)
        self.search_button = QPushButton(lang.image_search_start_search_button_text)
        self.search_button.clicked.connect(self.restart)
        self.query.returnPressed.connect(self.restart)
        search.addWidget(self.query, 1)
        search.addWidget(self.search_button)
        layout.addLayout(search)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.list.setAcceptDrops(False)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setIconSize(
            QSize(
                self.config["show_image_width"] or 250,
                self.config["show_image_height"] or 200,
            )
        )
        self.list.setGridSize(self.list.iconSize() + QSize(16, 36))
        self.list.setItemDelegate(_ImageTileDelegate(self.list))
        self.list.itemChanged.connect(self._selection_changed)
        layout.addWidget(self.list, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.more = QPushButton(lang.image_search_show_more_button_text)
        self.more.clicked.connect(self.show_more)
        self.save = QPushButton(lang.image_search_save_button_text)
        self.save.clicked.connect(self.commit)
        controls.addWidget(self.more)
        controls.addStretch()
        controls.addWidget(self.save)
        layout.addLayout(controls)
        self.paste_shortcut = QShortcut(QKeySequence.StandardKey.Paste, self)
        self.paste_shortcut.activated.connect(self.paste_image)
        self.generator = ExternalDataGenerator(
            session.generators["image"].data_generator
        )
        for path in data.get("additional", {}).get("local_images", []):
            self.add_image(path, QImage(path), True)

    def start(self):
        self.show()
        self.show_more()

    def add_image(self, source, image, selected=False):
        if image.isNull():
            return
        if any(existing_source == source for existing_source, _ in self.images):
            return
        self.images.append((source, image))
        thumb = scaled_image(
            image,
            self.config["show_image_width"],
            self.config["show_image_height"] or 200,
        )
        item = QListWidgetItem(QIcon(QPixmap.fromImage(thumb)), "")
        item.setToolTip(source)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setSizeHint(self.list.gridSize())
        item.setCheckState(
            Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked
        )
        self.list.addItem(item)
        tile = QToolButton()
        tile.setFixedSize(self.list.gridSize())
        tile.setText(str(len(self.images)))
        tile.setToolTip(source)
        tile.setAccessibleName(f"Image {len(self.images)}")
        tile.setCheckable(True)
        tile.setChecked(selected)
        tile.setIcon(item.icon())
        tile.setIconSize(self.list.iconSize())
        tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tile.setAutoFillBackground(True)
        tile.setStyleSheet("""
            QToolButton { border: 2px solid transparent; border-radius: 3px;
                          padding: 2px; font-size: 16px; font-weight: bold; }
            QToolButton:checked { color: #ff2525; border-color: #ff2525; }
        """)
        tile.toggled.connect(
            lambda checked: item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
        )
        self.list.setItemWidget(item, tile)

    def _selection_changed(self, item):
        tile = self.list.itemWidget(item)
        if tile is not None:
            tile.setChecked(item.checkState() == Qt.CheckState.Checked)

    def restart(self):
        if not self.query.text().strip():
            QMessageBox.warning(
                self,
                self.lang.error_title,
                self.lang.image_search_empty_search_query_message,
            )
            return
        self.generation += 1
        kept = [
            (src, img)
            for i, (src, img) in enumerate(self.images)
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]
        self.images.clear()
        self.list.clear()
        for src, img in kept:
            self.add_image(src, img, True)
        self.urls.clear()
        self.exhausted = self.pending = False
        self.generator = ExternalDataGenerator(
            self.session.generators["image"].data_generator
        )
        self.show_more()

    def show_more(self):
        if self.pending or self.saving:
            return
        self.pending = True
        self.more.setEnabled(False)
        self.status.clear()
        generation = self.generation
        generator, word = self.generator, self.query.text().strip()
        batch = max(1, self.config["n_images_in_row"] * self.config["n_rows"])

        def generated(results):
            if generation != self.generation:
                return
            if results is None:
                self.exhausted = True
            else:
                errors = []
                for result in results:
                    self.urls.extend(result.result)
                    if result.error_message:
                        errors.append(result.error_message)
                if errors:
                    self.status.setText("\n".join(errors))
                    if not any(result.result for result in results):
                        self.generator = ExternalDataGenerator(generator.data_generator)
            urls = [self.urls.popleft() for _ in range(min(batch, len(self.urls)))]
            self._download(urls, generation)

        if self.exhausted or len(self.urls) >= batch:
            generated([])
        else:
            self.jobs.submit(
                lambda: generator.get(batch, word=word),
                generated,
                lambda error: self._failed(error, generation),
            )

    def _download(self, urls, generation):
        timeout, retries = self.config["timeout"], self.config["max_request_tries"]

        def fetch():
            images, errors = [], []
            for url in urls:
                try:
                    image = QImage.fromData(fetch_bytes(url, timeout, retries))
                    if image.isNull():
                        raise ValueError(f"Unsupported image: {url}")
                    images.append((url, image))
                except Exception as exc:
                    errors.append(str(exc))
            return images, errors

        def done(result):
            if generation != self.generation:
                return
            self.pending = False
            images, errors = result
            for source, image in images:
                self.add_image(source, image)
            if errors:
                self.status.setText("\n".join(errors))
            self.more.setEnabled(bool(self.urls) or not self.exhausted)
            if self.close_requested:
                self.commit()

        self.media_jobs.submit(
            fetch, done, lambda error: self._failed(error, generation)
        )

    def _failed(self, message, generation):
        if generation != self.generation:
            return
        self.pending = False
        self.close_requested = False
        self.status.setText(message)
        self.generator = ExternalDataGenerator(self.generator.data_generator)
        self.more.setEnabled(True)
        self.save.setEnabled(True)

    def paste_image(self):
        mime = QApplication.clipboard().mimeData()
        if mime.hasImage():
            self.add_image(
                f"clipboard-{time.time_ns()}", QApplication.clipboard().image(), True
            )
        else:
            self._ingest(mime)

    def _ingest(self, mime):
        urls = (
            mime.urls()
            if mime.hasUrls()
            else [QUrl(line.strip()) for line in mime.text().splitlines()]
        )
        for url in urls:
            if url.isLocalFile():
                self.add_image(url.toLocalFile(), QImage(url.toLocalFile()), True)
            elif url.scheme() in ("http", "https"):
                self.urls.appendleft(url.toString())
        if self.urls and not self.pending:
            urls = list(self.urls)
            self.urls.clear()
            self.pending = True
            self._download(urls, self.generation)

    def dragEnterEvent(self, event):
        if (
            event.mimeData().hasImage()
            or event.mimeData().hasUrls()
            or event.mimeData().hasText()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if event.mimeData().hasImage():
            image = event.mimeData().imageData()
            self.add_image(f"drop-{time.time_ns()}", QImage(image), True)
        else:
            self._ingest(event.mimeData())
        event.acceptProposedAction()

    def commit(self):
        if self.saving or self._closed:
            return
        if self.pending:
            self.close_requested = True
            self.save.setEnabled(False)
            return
        self.saving = True
        self.setEnabled(False)
        selected = [
            (source, image.copy())
            for i, (source, image) in enumerate(self.images)
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]

        def name(source):
            if source in self.data.get("additional", {}).get("local_images", []):
                return Path(source).name
            return self.processor.get_save_image_name(
                self.word, source, self.provider, self.data
            )

        # Naming callbacks are plugins too, so execute them in the serialized queue.
        def prepared(names):
            if self._closed:
                return
            mapping = dict(names)
            self.media_jobs.submit(
                lambda: save_images(
                    selected,
                    mapping.__getitem__,
                    self.directory,
                    self.config["saving_image_width"],
                    self.config["saving_image_height"],
                ),
                self._saved,
                self._save_failed,
            )

        self.jobs.submit(
            lambda: [(source, name(source)) for source, _ in selected],
            prepared,
            self._save_failed,
        )

    def _saved(self, paths):
        if self._closed:
            return
        self.saved.emit(paths)
        super().accept()

    def _mark_closed(self, result):
        self._closed = True
        self.generation += 1

    def _save_failed(self, error):
        if self._closed:
            return
        self.saving = self.close_requested = False
        self.setEnabled(True)
        self.save.setEnabled(True)
        self.status.setText(error)

    def reject(self):
        self.commit()

    def closeEvent(self, event):
        event.ignore()
        self.commit()
