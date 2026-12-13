"""Tool chest: reusable markup presets saved as JSON."""
from __future__ import annotations

import json
import os

from .measurement_tools import describe, place_measurement

DEFAULT_PATH = os.path.join(os.path.expanduser("~"), ".config", "openrevu", "toolchest.json")


class ToolChest:
    def __init__(self, path: str = DEFAULT_PATH):
        self.path = path
        self.items: dict[str, dict] = {}
        if os.path.exists(path):
            with open(path) as f:
                self.items = json.load(f)

    @staticmethod
    def can_add(markup) -> bool:
        """Chest eligibility is deliberately independent of clipboard eligibility."""
        try:
            describe(markup)
        except (ValueError, TypeError, OverflowError):
            return False
        return True

    def add(self, name: str, markup) -> None:
        self.items[name] = describe(markup)
        self.save()

    def remove(self, name: str) -> None:
        del self.items[name]
        self.save()

    def place(self, doc, name: str, pno: int, at) -> object:
        """Place the saved markup so that its top-left lands on `at`."""
        d = self.items[name]
        if "measurement" in d:
            return place_measurement(doc, pno, at, d)
        x0, y0 = d["rect"][0], d["rect"][1]
        return doc.add_from_dict(pno, d, offset=(at[0] - x0, at[1] - y0))

    def import_btx(self, path: str):
        """Add the tools of a Bluebeam tool set (.btx). Returns an ImportResult. See openrevu.btx for what is supported."""
        from .btx import ImportResult, read_btx
        title, tools, skipped = read_btx(path)
        res = ImportResult(title=title, skipped=skipped)
        for name, tool in tools:
            final, n = name, 2
            while final in self.items:
                final, n = f"{name} ({n})", n + 1
            self.items[final] = tool
            res.imported.append(final)
        if res.imported:
            self.save()
        return res

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(self.items, f, indent=1)
