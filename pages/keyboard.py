from playwright.sync_api import Locator, Page

# Enough to walk the longest page (the catalog: 6 products x 3 stops + header + footer).
MAX_TAB_STOPS = 40


class Keyboard:
    """Drives a page with the Tab key only, the way a keyboard or switch user would.

    `focus()` would skip straight to an element even if Tab can never reach it,
    so these helpers only ever press Tab and then ask the browser what has focus."""

    def __init__(self, page: Page):
        self.page = page

    def focused(self) -> str:
        """data-test id (or id, or tag) of the focused element; 'BODY' when focus is lost."""
        return self.page.evaluate(
            """() => {
                const el = document.activeElement;
                if (!el || el === document.body) return "BODY";
                return el.getAttribute("data-test") || el.id || el.tagName;
            }"""
        )

    def tab_sequence(self, stops: int) -> list[str]:
        """Press Tab `stops` times and record where focus lands each time."""
        sequence = []
        for _ in range(stops):
            self.page.keyboard.press("Tab")
            sequence.append(self.focused())
        return sequence

    def tab_to(self, target: Locator, limit: int = MAX_TAB_STOPS) -> int:
        """Press Tab until `target` has focus and return how many presses it took.

        Raises AssertionError listing the stops visited if `target` is never reached."""
        visited = []
        for presses in range(1, limit + 1):
            self.page.keyboard.press("Tab")
            if target.evaluate("el => el === document.activeElement"):
                return presses
            visited.append(self.focused())
        raise AssertionError(f"{target} is not reachable with Tab; focus visited {visited}")
