"""System-wide keyboard capture; callbacks marshal into the GUI thread."""


class Binder:
    def __init__(self):
        self.bindings = []
        self.listener = None

    def bind(self, *key_seq, action):
        names = {"control": "<ctrl>", "alt": "<alt>", "space": "<space>"}
        self.bindings.append(
            ("+".join(names.get(key.lower(), key.lower()) for key in key_seq), action)
        )

    def start(self):
        if self.listener is not None:
            return
        from pynput.keyboard import GlobalHotKeys

        self.listener = GlobalHotKeys(dict(self.bindings))
        self.listener.start()
        self.listener.wait()

    def stop(self):
        if self.listener is not None:
            self.listener.stop()
            self.listener = None
