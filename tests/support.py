"""Isolated QGIS settings and dialog cleanup helpers for tests."""


class MemorySettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None, type=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def close_without_prompt(widget):
    """Clean up unrelated test dialogs without invoking interactive prompts."""
    if hasattr(widget, '_mark_clean'):
        widget._mark_clean()
    widget.close()
