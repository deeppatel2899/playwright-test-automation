from playwright.sync_api import Page


class Footer:
    """The footer shared by every logged-in page: social links and copyright.

    Like SideMenu, a component that page objects hold rather than a page."""

    SOCIAL = ("x", "facebook", "linkedin")

    def __init__(self, page: Page):
        self.page = page
        self.links = page.locator("footer a")
        self.copyright = page.locator(".footer_copy")

    def social_link(self, network: str):
        return self.page.locator(f'[data-test="social-{network}"]')
