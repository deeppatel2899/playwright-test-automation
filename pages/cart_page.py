from pages.base_page import BasePage
from pages.inventory_page import slug


class CartPage(BasePage):
    path = "/cart.html"

    def __init__(self, page):
        super().__init__(page)
        self.items = page.locator(".cart_item")
        # Scoped to cart rows: the inventory page uses the same name class, and the
        # cart is reached by client-side routing, so an unscoped locator read right
        # after tapping the cart link can still see all six catalog products.
        self.item_names = self.items.locator(".inventory_item_name")
        self.checkout_button = page.locator('[data-test="checkout"]')
        self.continue_shopping_button = page.locator('[data-test="continue-shopping"]')
        self.cart_badge = page.locator(".shopping_cart_badge")

    def names(self) -> list[str]:
        return self.item_names.all_inner_texts()

    def checkout(self):
        self.checkout_button.click()

    def remove(self, product_name: str):
        self.page.locator(f'[data-test="remove-{slug(product_name)}"]').click()

    def continue_shopping(self):
        self.continue_shopping_button.click()
