from playwright.sync_api import Page


class SideMenu:
    """The burger menu shared by every logged-in page.

    It is a component rather than a page, so page objects hold one instead of
    inheriting from it."""

    def __init__(self, page: Page):
        self.page = page
        self.open_button = page.locator("#react-burger-menu-btn")
        self.logout_link = page.locator('[data-test="logout-sidebar-link"]')
        self.reset_link = page.locator('[data-test="reset-sidebar-link"]')
        self.about_link = page.locator('[data-test="about-sidebar-link"]')

    def logout(self):
        self.open_button.click()
        self.logout_link.click()

    def about(self):
        self.open_button.click()
        self.about_link.click()

    def reset_app_state(self):
        self.open_button.click()
        self.reset_link.click()
