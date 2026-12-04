"""Small native Qt widgets shared by application dialogs."""

from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QScrollArea


class EntryWithPlaceholder(QLineEdit):
    def __init__(self, parent=None, placeholder=""):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)


class TextWithPlaceholder(QPlainTextEdit):
    def __init__(self, parent=None, placeholder=""):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)


class ScrolledFrame(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
