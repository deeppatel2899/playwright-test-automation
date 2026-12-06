"""Keyboard-only navigation (WCAG 2.1 SC 2.1.1 Keyboard, 2.4.3 Focus Order).

axe-core (test_accessibility.py) checks markup, but it cannot tell whether a
shopper who cannot use a mouse can actually buy something. These tests drive
the store with Tab, Enter, Space, the arrow keys and Escape only. Elements are
never focused directly: `Keyboard.tab_to` presses Tab until the browser reports
the target as focused, so an element Tab cannot reach fails the test.

Each test starts from a freshly loaded page, because browsers differ in where
Tab continues from after focus is lost, and Firefox does not wrap around."""

import re

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage
from pages.inventory_page import slug
from pages.keyboard import Keyboard

BACKPACK = "Sauce Labs Backpack"
BIKE_LIGHT = "Sauce Labs Bike Light"


@pytest.fixture
def keyboard(page: Page) -> Keyboard:
    return Keyboard(page)


@pytest.fixture
def catalog(inventory: InventoryPage) -> InventoryPage:
    """Logged in, products page reloaded so keyboard focus starts at the top."""
    inventory.page.reload()
    expect(inventory.title).to_have_text("Products")
    return inventory


def test_login_with_keyboard_only(login_page, keyboard: Keyboard):
    """Tab order is username, password, button, and Enter submits the form."""
    page = login_page.page
    assert keyboard.tab_sequence(1) == ["username"]
    page.keyboard.type(config.STANDARD_USER)
    assert keyboard.tab_sequence(1) == ["password"]
    page.keyboard.type(config.UI_PASSWORD)
    assert keyboard.tab_sequence(1) == ["login-button"]
    page.keyboard.press("Enter")

    expect(login_page.page).to_have_url(re.compile(r"/inventory\.html$"))


def test_catalog_tab_order_follows_visual_order(catalog: InventoryPage, keyboard: Keyboard):
    """Menu, sort, then for each product in display order: image, title, Add button."""
    expected = ["react-burger-menu-btn", "product-sort-container"]
    for name in catalog.names():
        expected.append("add-to-cart-" + slug(name))

    stops = keyboard.tab_sequence(2 + 3 * len(catalog.names()))
    buttons = [s for s in stops if s.startswith("add-to-cart-")]

    assert stops[:2] == expected[:2]
    assert buttons == expected[2:]


def test_add_to_cart_with_enter_and_space(catalog: InventoryPage, keyboard: Keyboard):
    keyboard.tab_to(catalog.add_button(BACKPACK))
    catalog.page.keyboard.press("Enter")
    expect(catalog.cart_badge).to_have_text("1")

    catalog.page.reload()  # the cart is kept in localStorage
    keyboard.tab_to(catalog.add_button(BIKE_LIGHT))
    catalog.page.keyboard.press("Space")
    expect(catalog.cart_badge).to_have_text("2")
    expect(catalog.remove_button(BACKPACK)).to_be_visible()
    expect(catalog.remove_button(BIKE_LIGHT)).to_be_visible()


def test_sort_with_arrow_keys(catalog: InventoryPage, keyboard: Keyboard):
    keyboard.tab_to(catalog.sort_select)
    catalog.page.keyboard.press("ArrowDown")

    expect(catalog.sort_select).to_have_value(InventoryPage.SORT_Z_TO_A)
    names = catalog.names()
    assert names == sorted(names, reverse=True)


def test_menu_opens_with_enter_and_closes_with_escape(catalog: InventoryPage, keyboard: Keyboard):
    keyboard.tab_to(catalog.menu.open_button)
    catalog.page.keyboard.press("Enter")

    expect(catalog.menu.logout_link).to_be_visible()
    expect(catalog.page.locator('[data-test="inventory-sidebar-link"]')).to_be_focused()

    catalog.page.keyboard.press("Escape")
    expect(catalog.menu.logout_link).to_be_hidden()


def test_checkout_with_keyboard_only(catalog: InventoryPage, keyboard: Keyboard):
    """From the cart page to the confirmation without a single click.

    The test opens the cart by URL because its header link is not focusable
    (see test_cart_link_is_reachable_with_tab)."""
    page = catalog.page
    keyboard.tab_to(catalog.add_button(BACKPACK))
    page.keyboard.press("Enter")

    cart = CartPage(page).open()
    keyboard.tab_to(cart.checkout_button)
    page.keyboard.press("Enter")

    checkout = CheckoutPage(page)
    keyboard.tab_to(checkout.first_name)
    page.keyboard.type("Deep")
    assert keyboard.tab_sequence(1) == ["lastName"]
    page.keyboard.type("Patel")
    assert keyboard.tab_sequence(1) == ["postalCode"]
    page.keyboard.type("V2N 4Z9")
    # Enter in a field would hit Cancel (see test_enter_in_checkout_form_continues),
    # so Tab past Cancel to Continue.
    assert keyboard.tab_sequence(2) == ["cancel", "continue"]
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(r"/checkout-step-two\.html$"))

    keyboard.tab_to(checkout.finish_button)
    page.keyboard.press("Enter")

    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    expect(cart.cart_badge).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: the header cart link is an <a> without href, so Tab never reaches it "
    "and keyboard users cannot open the cart",
    strict=True,
)
def test_cart_link_is_reachable_with_tab(catalog: InventoryPage, keyboard: Keyboard):
    keyboard.tab_to(catalog.cart_link)


@pytest.mark.xfail(
    reason="Known defect: Cancel is a <button> with no type, so it is the form's default submit "
    "button and Enter in any field throws the shopper back to the cart",
    strict=True,
)
def test_enter_in_checkout_form_continues(catalog: InventoryPage, keyboard: Keyboard):
    page = catalog.page
    catalog.add_to_cart(BACKPACK)
    checkout = CheckoutPage(page).open()
    keyboard.tab_to(checkout.first_name)
    page.keyboard.type("Deep")
    page.keyboard.press("Tab")
    page.keyboard.type("Patel")
    page.keyboard.press("Tab")
    page.keyboard.type("V2N 4Z9")

    page.keyboard.press("Enter")

    expect(page).to_have_url(re.compile(r"/checkout-step-two\.html$"))


@pytest.mark.xfail(
    reason="Known defect: Add to cart swaps the button for a new Remove button and focus "
    "falls back to <body>, so keyboard users lose their place in the catalog",
    strict=True,
)
def test_focus_stays_on_product_after_adding_to_cart(catalog: InventoryPage, keyboard: Keyboard):
    keyboard.tab_to(catalog.add_button(BACKPACK))
    catalog.page.keyboard.press("Enter")

    expect(catalog.remove_button(BACKPACK)).to_be_focused()
