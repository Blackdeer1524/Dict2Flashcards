"""Small Qt widgets shared by the card editing views."""

from math import ceil

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QPlainTextEdit, QSizePolicy


class SentenceTextEdit(QPlainTextEdit):
    """Fit all wrapped text; the surrounding sentence panel owns scrolling."""

    def __init__(self, text="", parent=None):
        self._fitting = True
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._fit_height)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self._fitting = False
        self._fit_height()

    def _fit_height(self, *_):
        if self._fitting:
            return
        self._fitting = True
        try:
            document = self.document()
            layout = document.documentLayout()
            height = document.documentMargin()
            block = document.firstBlock()
            while block.isValid():
                # This also lays out blocks below the viewport, including long
                # prompts. QPlainTextEdit's document size is in lines, not pixels.
                height += layout.blockBoundingRect(block).height()
                block = block.next()
            margins = self.contentsMargins()
            # Qt needs one trailing pixel to count the last line as fully
            # visible, rather than keep a one-line internal scroll range.
            height = ceil(height + margins.top() + margins.bottom()) + 1
            if self.height() != height or self.minimumHeight() != height:
                self.setFixedHeight(height)
        finally:
            self._fitting = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_height()
