"""Session and state tests: what survives a reload, a logout or a reset, and
which pages are guarded when nobody is logged in.

Sauce Demo keeps the session in a `session-username` cookie and the cart in
localStorage (`cart-contents`). These tests assert on that storage as well as
on the UI, so a failure says whether the state or only its display is wrong."""

import json
import re

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, InventoryPage, LoginPage

SESSION_COOKIE = "session-username"
PRODUCT = "Sauce Labs Backpack"


def session_cookie(page: Page) -> dict | None:
    return next((c for c in page.context.cookies() if c["name"] == SESSION_COOKIE), None)


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


@pytest.mark.parametrize(
    "path",
    [
        "/inventory.html",
        "/inventory-item.html?id=4",
        "/cart.html",
        "/checkout-step-one.html",
        "/checkout-step-two.html",
        "/checkout-complete.html",
    ],
)
def test_protected_pages_redirect_to_login(page: Page, path):
    """Deep-linking to any logged-in page while logged out should bounce to login."""
    page.goto(config.UI_BASE_URL + path)

    expect(page).to_have_url(config.UI_BASE_URL + "/")
    page_name = path.split("?")[0]
    expect(LoginPage(page).error).to_contain_text(f"only access '{page_name}' when you are logged in")


@pytest.mark.smoke
def test_logout_ends_the_session(inventory: InventoryPage):
    assert session_cookie(inventory.page), "logging in should set the session cookie"

    inventory.menu.logout()

    expect(LoginPage(inventory.page).login_button).to_be_visible()
    assert session_cookie(inventory.page) is None, "logout should clear the session cookie"


def test_back_button_after_logout_does_not_restore_session(inventory: InventoryPage):
    inventory.menu.logout()
    inventory.page.go_back()

    expect(inventory.page).not_to_have_url(re.compile(r"/inventory\.html$"))
    expect(LoginPage(inventory.page).error).to_contain_text("when you are logged in")


def test_cart_survives_reload_and_relogin(inventory: InventoryPage):
    inventory.add_to_cart(PRODUCT)
    expect(inventory.cart_badge).to_have_text("1")

    inventory.page.reload()
    expect(inventory.cart_badge).to_have_text("1")

    inventory.menu.logout()
    LoginPage(inventory.page).login(config.STANDARD_USER, config.UI_PASSWORD)
    expect(inventory.cart_badge).to_have_text("1")

    inventory.go_to_cart()
    assert CartPage(inventory.page).names() == [PRODUCT]


def test_reset_app_state_empties_the_cart(inventory: InventoryPage):
    inventory.add_to_cart(PRODUCT)
    expect(inventory.cart_badge).to_have_text("1")

    inventory.menu.reset_app_state()

    expect(inventory.cart_badge).to_have_count(0)
    assert stored_cart(inventory.page) == [], "reset should clear the stored cart"
    inventory.go_to_cart()
    expect(CartPage(inventory.page).items).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: after Reset App State the product button still says 'Remove' until a reload",
    strict=True,
)
def test_reset_app_state_restores_add_buttons(inventory: InventoryPage):
    inventory.add_to_cart(PRODUCT)
    inventory.menu.reset_app_state()
    expect(inventory.cart_badge).to_have_count(0)

    expect(inventory.remove_button(PRODUCT)).to_have_count(0, timeout=3000)
