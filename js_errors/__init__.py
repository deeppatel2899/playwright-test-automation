"""JavaScript error monitoring for UI tests.

An uncaught exception rarely shows up on screen: the click simply does nothing.
Asserting on visible text alone can therefore pass while a feature is broken,
so this log records what the browser knew and the shopper was never told."""

from dataclasses import dataclass, field

from playwright.sync_api import Dialog, Error, Page


@dataclass
class JsErrorLog:
    """Collects uncaught exceptions and alert() popups from a page.

    Only uncaught exceptions count, not console.error() output: browsers also log
    their own warnings there (Chromium reports a permissions policy notice on
    every visit), which would make a clean run impossible.

    Attach it before navigating, so errors during page load are caught too."""

    errors: list[str] = field(default_factory=list)
    dialogs: list[str] = field(default_factory=list)

    def attach(self, page: Page) -> "JsErrorLog":
        page.on("pageerror", self._on_error)
        page.on("dialog", self._on_dialog)
        return self

    def _on_error(self, error: Error) -> None:
        self.errors.append(f"{error.name}: {error.message}")

    def _on_dialog(self, dialog: Dialog) -> None:
        self.dialogs.append(dialog.message)
        # Playwright stops auto-dismissing dialogs once something listens for
        # them, and an open alert would freeze the page.
        dialog.dismiss()
