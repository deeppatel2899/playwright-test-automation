"""Mobile tests: the store on an emulated Pixel 7.

Every other UI test runs at Playwright's 1280x720 desktop default. Here the
browser context is a phone instead: a 412px-wide viewport, a mobile user agent
and touch input, taken from Playwright's device registry. Interactions use
`tap()` rather than `click()`, so a control that only reacts to mouse events
fails here even when the desktop suite passes.

Firefox cannot emulate `is_mobile` (the mobile meta-viewport behaviour), so on
Firefox the context keeps the phone's size, user agent and touch support and
drops only that flag."""

import re

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

DEVICE = "Pixel 7"
PRODUCT = "Sauce Labs Backpack"

# WCAG 2.2 SC 2.5.8 (Target Size, Minimum, level AA): 24x24 CSS pixels.
MIN_TARGET_PX = 24


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, playwright, browser_name):
    """Overrides pytest-playwright's context options for this module only, so the
    standard `page` fixture (with tracing and failure screenshots) is a phone."""
    device = dict(playwright.devices[DEVICE])
    device.pop("default_browser_type", None)
    if browser_name == "firefox":
        device.pop("is_mobile", None)
    return {**browser_context_args, **device}


def horizontal_overflow(page: Page) -> int:
    """How many CSS pixels the page is wider than the viewport (0 = no sideways scroll)."""
    return page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")


def tap_login(login_page: LoginPage, username: str = config.STANDARD_USER):
    login_page.username.fill(username)
    login_page.password.fill(config.UI_PASSWORD)
    login_page.login_button.tap()


@pytest.fixture
def mobile_inventory(login_page: LoginPage) -> InventoryPage:
    tap_login(login_page)
    inventory = InventoryPage(login_page.page)
    expect(inventory.title).to_have_text("Products")
    return inventory


def test_context_is_a_touch_phone(page: Page):
    page.goto(config.UI_BASE_URL)
    assert page.viewport_size["width"] < 500
    # `pointer: coarse` is what responsive CSS keys on; Chromium and Firefox
    # both report it under touch emulation (Firefox leaves maxTouchPoints at 0).
    assert page.evaluate("() => matchMedia('(pointer: coarse)').matches")
    assert "Mobile" in page.evaluate("() => navigator.userAgent")


def test_login_page_fits_the_screen(login_page: LoginPage):
    expect(login_page.login_button).to_be_in_viewport()
    assert horizontal_overflow(login_page.page) == 0


@pytest.mark.parametrize(
    "path",
    ["/inventory.html", "/inventory-item.html?id=4", "/cart.html", "/checkout-step-one.html"],
)
def test_logged_in_pages_do_not_scroll_sideways(mobile_inventory: InventoryPage, path):
    page = mobile_inventory.page
    page.goto(config.UI_BASE_URL + path)
    expect(page).to_have_url(re.compile(re.escape(path) + "$"))
    assert horizontal_overflow(page) == 0


def test_catalog_collapses_to_one_column(mobile_inventory: InventoryPage):
    expect(mobile_inventory.items).to_have_count(6)
    boxes = [card.bounding_box() for card in mobile_inventory.items.all()]

    assert len({box["x"] for box in boxes}) == 1, "cards should share one left edge"
    tops = [box["y"] for box in boxes]
    assert tops == sorted(tops) and len(set(tops)) == len(tops), "cards should stack vertically"
    width = mobile_inventory.page.viewport_size["width"]
    assert all(box["x"] + box["width"] <= width for box in boxes)


def test_purchase_by_touch(mobile_inventory: InventoryPage):
    """The whole happy path with taps only: add, cart, customer info, finish."""
    mobile_inventory.add_button(PRODUCT).tap()
    expect(mobile_inventory.cart_badge).to_have_text("1")

    mobile_inventory.cart_link.tap()
    cart = CartPage(mobile_inventory.page)
    expect(cart.page).to_have_url(re.compile(r"/cart\.html$"))
    expect(cart.item_names).to_have_text([PRODUCT])
    cart.checkout_button.tap()

    checkout = CheckoutPage(cart.page)
    checkout.first_name.fill("Deep")
    checkout.last_name.fill("Patel")
    checkout.postal_code.fill("V2N 4Z9")
    checkout.continue_button.tap()
    expect(checkout.page).to_have_url(re.compile(r"/checkout-step-two\.html$"))

    checkout.finish_button.scroll_into_view_if_needed()
    checkout.finish_button.tap()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    expect(checkout.page.locator(".shopping_cart_badge")).to_have_count(0)


def test_side_menu_covers_the_screen_and_closes(mobile_inventory: InventoryPage):
    page = mobile_inventory.page
    menu = mobile_inventory.menu
    menu.open_button.tap()
    expect(menu.logout_link).to_be_visible()

    # Firefox reports layout boxes with sub-pixel noise (412.00001 for 412), so compare within half a pixel.
    panel = page.locator(".bm-menu-wrap").bounding_box()
    assert panel["width"] == pytest.approx(page.viewport_size["width"], abs=0.5), (
        "on a phone the menu should be full width"
    )

    page.locator("#react-burger-cross-btn").tap()
    expect(menu.logout_link).to_be_hidden()


def test_logout_by_touch(mobile_inventory: InventoryPage):
    menu = mobile_inventory.menu
    menu.open_button.tap()
    menu.logout_link.tap()
    expect(mobile_inventory.page).to_have_url(re.compile(re.escape(config.UI_BASE_URL) + r"/?$"))
    expect(LoginPage(mobile_inventory.page).login_button).to_be_visible()


@pytest.mark.parametrize(
    "control",
    [
        pytest.param(
            "#react-burger-menu-btn",
            id="menu-button",
            marks=pytest.mark.xfail(
                reason="Known defect: the menu button is a 20x20 px touch target, below WCAG 2.5.8's 24x24",
                strict=True,
            ),
        ),
        pytest.param(".shopping_cart_link", id="cart-link"),
        pytest.param('[data-test="product-sort-container"]', id="sort-select"),
        pytest.param('[data-test="add-to-cart-sauce-labs-backpack"]', id="add-to-cart"),
    ],
)
def test_header_and_catalog_controls_are_big_enough_to_tap(mobile_inventory: InventoryPage, control):
    box = mobile_inventory.page.locator(control).bounding_box()
    assert box is not None, f"{control} is not rendered"
    size = (round(box["width"]), round(box["height"]))
    assert min(size) >= MIN_TARGET_PX, f"{control} is {size[0]}x{size[1]} px"
