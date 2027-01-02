"""Offline and dropped-connection tests.

Shoppers lose signal on trains and in lifts. Sauce Demo is a single-page app:
after the first load, routing, the cart (localStorage) and the checkout run in
the browser, so a connection drop mid-session should not lose anything. These
tests cut the whole browser context off with `context.set_offline(True)` and
check what still works, what is kept, and what happens when the network
returns:

* a full purchase can be completed with no connection after the first load;
* cart changes made offline are still there after reconnecting and reloading;
* a reload while offline has no fallback page (tracked as a known defect,
  since the store ships no service worker);
* login is checked in the browser, so credentials are accepted or rejected
  with no request to a server.

Every test restores the connection in a `finally` block so a failure never
leaks an offline context into the report hook's screenshot."""

import json
from contextlib import contextmanager

import pytest
from playwright.sync_api import Error, Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

BACKPACK = "Sauce Labs Backpack"  # product id 4
BIKE_LIGHT = "Sauce Labs Bike Light"  # product id 0


@contextmanager
def offline(page: Page):
    """Drop every connection of the page's browser context for the block."""
    page.context.set_offline(True)
    try:
        yield
    finally:
        page.context.set_offline(False)


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return sorted(json.loads(raw)) if raw else []


def test_purchase_completes_without_a_connection(inventory: InventoryPage):
    page = inventory.page
    with offline(page):
        inventory.add_to_cart(BACKPACK)
        expect(inventory.cart_badge).to_have_text("1")
        inventory.go_to_cart()

        cart = CartPage(page)
        expect(cart.items).to_have_count(1)
        cart.checkout()

        checkout = CheckoutPage(page)
        checkout.fill_info("Ada", "Lovelace", "V5K 0A1")
        expect(checkout.items).to_have_count(1)
        subtotal, tax, total = checkout.amounts()
        assert subtotal == 29.99
        assert total == pytest.approx(subtotal + tax)
        checkout.finish()

        expect(checkout.complete_header).to_have_text("Thank you for your order!")
        assert stored_cart(page) == [], "a finished order should empty the cart"


def test_cart_changes_made_offline_survive_reconnecting(inventory: InventoryPage):
    page = inventory.page
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")

    with offline(page):
        inventory.add_to_cart(BIKE_LIGHT)
        inventory.remove_from_cart(BACKPACK)
        expect(inventory.cart_badge).to_have_text("1")

    page.reload()
    expect(inventory.title).to_have_text("Products")
    expect(inventory.cart_badge).to_have_text("1")
    expect(inventory.remove_button(BIKE_LIGHT)).to_be_visible()
    expect(inventory.add_button(BACKPACK)).to_be_visible()
    assert stored_cart(page) == [0], "the stored cart should hold only the bike light"


def test_page_recovers_when_the_connection_returns(inventory: InventoryPage):
    """A failed offline navigation must not leave the session broken: once the
    network is back, the same URL loads normally with the cart intact."""
    page = inventory.page
    inventory.add_to_cart(BACKPACK)

    with offline(page), pytest.raises(Error, match="ERR_INTERNET_DISCONNECTED|NS_ERROR_OFFLINE"):
        page.reload()

    url = config.UI_BASE_URL + InventoryPage.path
    try:
        page.goto(url)
    except Error as exc:
        # Firefox's network-error page retries the failed URL by itself as soon as
        # the connection returns, and that load can supersede ours. It is the same
        # page either way, so wait for it instead of failing the test.
        if "interrupted by another navigation" not in str(exc):
            raise
        page.wait_for_load_state()
    expect(page).to_have_url(url)
    expect(inventory.title).to_have_text("Products")
    expect(inventory.cart_badge).to_have_text("1")


@pytest.mark.xfail(
    reason="Known defect: no service worker or offline fallback, so a reload "
    "while offline shows the browser's error page instead of the store",
    raises=Error,
    strict=True,
)
def test_reload_while_offline_keeps_the_store_usable(inventory: InventoryPage):
    page = inventory.page
    with offline(page):
        page.reload()
        expect(inventory.title).to_have_text("Products")


def test_login_is_decided_without_a_server_round_trip(login_page: LoginPage):
    """The login form is validated in the browser: offline, a wrong password is
    still rejected with the usual message and the right one still gets in.
    Useful to know, because it means the server never sees failed logins."""
    page = login_page.page
    with offline(page):
        login_page.login(config.STANDARD_USER, "not-the-password")
        expect(login_page.error).to_contain_text("Username and password do not match")

        login_page.login(config.STANDARD_USER, config.UI_PASSWORD)
        expect(InventoryPage(page).title).to_have_text("Products")
