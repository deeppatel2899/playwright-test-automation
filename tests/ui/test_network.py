"""Network tests: intercept the store's traffic with `page.route` to check how
it behaves when parts of the network fail, and watch every request to catch
broken first-party resources that the UI would not visibly report.

The routes are set up before the first navigation, so they also cover the
login page and the app bundle."""

import re

import pytest
from playwright.sync_api import Page, Route, expect

import config
from network import NetworkLog, is_cancellation, is_first_party
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

PRODUCT = "Sauce Labs Backpack"


def log_in(page: Page) -> InventoryPage:
    LoginPage(page).open().login(config.STANDARD_USER, config.UI_PASSWORD)
    inventory = InventoryPage(page)
    expect(inventory.title).to_have_text("Products")
    return inventory


def add_product_and_open_cart(inventory: InventoryPage) -> CartPage:
    inventory.add_to_cart(PRODUCT)
    expect(inventory.cart_badge).to_have_text("1")
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    expect(cart.items).to_have_count(1)
    return cart


def test_purchase_flow_has_no_failed_first_party_requests(page: Page):
    log = NetworkLog().attach(page)

    cart = add_product_and_open_cart(log_in(page))
    cart.checkout()
    checkout = CheckoutPage(page)
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    page.wait_for_load_state("networkidle")

    assert log.failures == [], "first-party requests failed:\n" + "\n".join(log.failures)


def test_store_works_when_third_parties_are_unreachable(page: Page):
    """Fonts and error telemetry are third-party. Blocking them, as an ad blocker
    or a strict corporate proxy would, must not stop anyone from shopping."""
    blocked: list[str] = []

    def block_third_party(route: Route):
        if is_first_party(route.request.url):
            route.continue_()
        else:
            blocked.append(route.request.url)
            route.abort("blockedbyclient")

    page.route("**/*", block_third_party)

    cart = add_product_and_open_cart(log_in(page))

    assert cart.names() == [PRODUCT]
    assert blocked, "expected the store to request at least one third-party resource"


def test_shopping_still_works_when_product_images_fail(page: Page):
    """A CDN outage should cost the pictures, not the sale."""
    page.route(re.compile(r"\.(jpe?g|png|webp)(\?.*)?$"), lambda route: route.fulfill(status=404))

    inventory = log_in(page)
    expect(inventory.items).to_have_count(6)
    images = page.locator(".inventory_item img")
    expect(images).to_have_count(6)
    page.wait_for_function("() => [...document.images].every(img => img.complete)")
    widths = images.evaluate_all("imgs => imgs.map(img => img.naturalWidth)")
    assert widths == [0] * 6, f"images should have failed to load, natural widths: {widths}"

    assert all(price > 0 for price in inventory.prices())
    cart = add_product_and_open_cart(inventory)
    assert cart.names() == [PRODUCT]


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.saucedemo.com/assets/index.js", True),
        ("https://www.saucedemo.com/", True),
        ("https://fonts.googleapis.com/css2?family=DM+Sans", False),
        ("https://events.backtrace.io/api/submit", False),
        ("http://www.saucedemo.com/", False),
        ("https://www.saucedemo.com:8443/", False),
        ("https://saucedemo.com.evil.example/", False),
    ],
)
def test_first_party_check(url, expected):
    assert is_first_party(url, "https://www.saucedemo.com") is expected


@pytest.mark.parametrize(
    "failure, expected",
    [
        ("net::ERR_ABORTED", True),
        ("NS_BINDING_ABORTED", True),
        ("cancelled", True),
        ("net::ERR_CONNECTION_REFUSED", False),
        ("NS_ERROR_NET_RESET", False),
        (None, False),
    ],
)
def test_cancellation_check(failure, expected):
    assert is_cancellation(failure) is expected
