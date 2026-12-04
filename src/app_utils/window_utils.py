"""Window placement using Qt screen geometry."""


def spawn_window_in_center(parent, window):
    center = parent.frameGeometry().center()
    geometry = window.frameGeometry()
    geometry.moveCenter(center)
    window.move(geometry.topLeft())
