"""Translate existing theme plugin dictionaries into Qt widget styling."""
from PySide6.QtGui import QColor, QPalette


def apply_theme(app, theme):
    palette = QPalette()
    mappings = [
        (QPalette.ColorRole.Window, theme.root_cfg, ("bg", "background")),
        (QPalette.ColorRole.WindowText, theme.label_cfg, ("fg", "foreground")),
        (QPalette.ColorRole.Base, theme.text_cfg, ("bg", "background")),
        (QPalette.ColorRole.Text, theme.text_cfg, ("fg", "foreground")),
        (QPalette.ColorRole.Button, theme.button_cfg, ("bg", "background")),
        (QPalette.ColorRole.ButtonText, theme.button_cfg, ("fg", "foreground")),
        (QPalette.ColorRole.Highlight, theme.text_cfg, ("selectbackground",)),
        (QPalette.ColorRole.HighlightedText, theme.text_cfg, ("selectforeground",)),
    ]
    for role, config, keys in mappings:
        for key in keys:
            color = QColor(config.get(key, ""))
            if color.isValid():
                palette.setColor(role, color)
                break
    app.setStyle("Fusion")
    app.setPalette(palette)
    styles = []
    for selector, config in [("QLineEdit", theme.entry_cfg), ("QPlainTextEdit", theme.text_cfg),
                              ("QLabel", theme.label_cfg), ("QPushButton", theme.button_cfg),
                              ("QCheckBox", theme.checkbutton_cfg), ("QComboBox", theme.option_menu_cfg),
                              ("QMenu", theme.option_submenus_cfg), ("QDialog", theme.toplevel_cfg),
                              ("QGroupBox", theme.frame_cfg)]:
        rules = []
        for keys, attribute in [(("bg", "background"), "background-color"),
                                 (("fg", "foreground"), "color"),
                                 (("selectbackground",), "selection-background-color"),
                                 (("selectforeground",), "selection-color")]:
            value = next((config[k] for k in keys if k in config), "")
            color = QColor(value)
            if color.isValid():
                rules.append(f"{attribute}: {color.name()}")
        if config.get("relief") in ("ridge", "solid", "sunken", "raised"):
            rules.append("border: 1px solid palette(mid)")
        font = config.get("font")
        if isinstance(font, (tuple, list)) and font:
            rules.append(f'font-family: "{str(font[0]).replace(chr(34), "")}"')
            if len(font) > 1 and isinstance(font[1], int):
                rules.append(f"font-size: {abs(font[1])}pt")
        if rules:
            styles.append(f"{selector} {{ {'; '.join(rules)}; }}")
    app.setStyleSheet("\n".join(styles))
