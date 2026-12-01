import config
from pages.base_page import BasePage


class ProductPage(BasePage):
    """A single product's detail page, reached from the catalog or by deep link.

    The site reuses the listing's data-test ids here (inventory-item-name and
    so on), so locators are scoped to the details container to avoid also
    matching the header, which shares the inventory_details class."""

    path = "/inventory-item.html"

    def __init__(self, page):
        super().__init__(page)
        details = page.locator("div.inventory_details_container")
        self.name = details.locator('[data-test="inventory-item-name"]')
        self.description = details.locator('[data-test="inventory-item-desc"]')
        self.price = details.locator('[data-test="inventory-item-price"]')
        self.image = details.locator("img.inventory_details_img")
        self.add_button = details.locator('[data-test="add-to-cart"]')
        self.remove_button = details.locator('[data-test="remove"]')
        self.back_button = page.locator('[data-test="back-to-products"]')
        self.cart_badge = page.locator(".shopping_cart_badge")

    def open_id(self, item_id: int | str):
        self.page.goto(f"{config.UI_BASE_URL}{self.path}?id={item_id}")
        return self

    def details(self) -> dict:
        return {
            "name": self.name.inner_text(),
            "description": self.description.inner_text(),
            "price": self.parse_price(self.price.inner_text()),
        }

    def add_to_cart(self):
        self.add_button.click()

    def remove_from_cart(self):
        self.remove_button.click()

    def back_to_products(self):
        self.back_button.click()
