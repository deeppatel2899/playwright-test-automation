"""Shared-device tests: one browser, several shoppers taking turns.

A kiosk, a family laptop or a tester switching accounts all log in as someone
else in a browser that still holds the previous user's state. Sauce Demo keeps
the session in a `session-username` cookie and the cart in localStorage
(`cart-contents`), and only the cookie carries the user's name. These tests
check which state follows the person who logged in and which is left behind
for the next one.

Two defects are strict `xfail`s: the stored cart is not tied to a user, so the
next shopper inherits the previous one's items after a logout, and a refused
login for a locked-out user still overwrites the session cookie, which logs the
current shopper out."""

import json

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

SESSION_COOKIE = "session-username"
PRODUCT = "Sauce Labs Backpack"
# problem_user is served a placeholder image for every product.
BROKEN_IMAGE = "sl-404"


def session_user(page: Page) -> str | None:
    cookie = next((c for c in page.context.cookies() if c["name"] == SESSION_COOKIE), None)
    return cookie["value"] if cookie else None


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


def log_in_as(page: Page, username: str) -> InventoryPage:
    LoginPage(page).login(username, config.UI_PASSWORD)
    inventory = InventoryPage(page)
    # performance_glitch_user's login takes several seconds by design.
    expect(inventory.title).to_have_text("Products", timeout=15_000)
    return inventory


def first_image_src(inventory: InventoryPage) -> str:
    return inventory.page.locator(".inventory_item_img img").first.get_attribute("src") or ""


def test_login_page_while_logged_in_keeps_the_session(inventory: InventoryPage):
    """Opening the login page is not a logout: the store stays reachable."""
    inventory.page.goto(config.UI_BASE_URL + "/")

    expect(LoginPage(inventory.page).login_button).to_be_visible()
    assert session_user(inventory.page) == config.STANDARD_USER

    inventory.page.goto(config.UI_BASE_URL + InventoryPage.path)
    expect(inventory.title).to_have_text("Products")


def test_user_specific_behaviour_follows_the_latest_login(inventory: InventoryPage):
    """Logging in over an existing session switches identity completely, and back again."""
    page = inventory.page
    assert BROKEN_IMAGE not in first_image_src(inventory)

    page.goto(config.UI_BASE_URL + "/")
    problem = log_in_as(page, config.PROBLEM_USER)
    assert session_user(page) == config.PROBLEM_USER
    assert BROKEN_IMAGE in first_image_src(problem), "problem_user's faults should apply once they log in"

    problem.menu.logout()
    standard = log_in_as(page, config.STANDARD_USER)
    assert session_user(page) == config.STANDARD_USER
    assert BROKEN_IMAGE not in first_image_src(standard), (
        "problem_user's faults should not outlive their session"
    )


@pytest.mark.parametrize(
    ("username", "password"),
    [(config.STANDARD_USER, "wrong-password"), ("no_such_user", config.UI_PASSWORD)],
    ids=["wrong-password", "unknown-user"],
)
def test_failed_login_keeps_the_current_session(inventory: InventoryPage, username, password):
    """A mistyped login on the shared screen must not end the session already open."""
    page = inventory.page
    page.goto(config.UI_BASE_URL + "/")
    login = LoginPage(page)
    login.login(username, password)

    expect(login.error).to_contain_text("do not match any user")
    assert session_user(page) == config.STANDARD_USER

    page.goto(config.UI_BASE_URL + InventoryPage.path)
    expect(inventory.title).to_have_text("Products")


@pytest.mark.xfail(
    reason="Known defect: a refused login for locked_out_user still sets the session cookie to that user, "
    "which logs out whoever was signed in",
    strict=True,
)
def test_locked_out_attempt_keeps_the_current_session(inventory: InventoryPage):
    page = inventory.page
    page.goto(config.UI_BASE_URL + "/")
    login = LoginPage(page)
    login.login(config.LOCKED_OUT_USER, config.UI_PASSWORD)
    expect(login.error).to_contain_text("locked out")

    assert session_user(page) == config.STANDARD_USER


def test_completed_order_leaves_nothing_for_the_next_user(inventory: InventoryPage):
    page = inventory.page
    inventory.add_to_cart(PRODUCT)
    inventory.go_to_cart()
    CartPage(page).checkout()
    checkout = CheckoutPage(page)
    checkout.fill_info("Ada", "Lovelace", "V6B 1A1")
    checkout.finish()
    expect(checkout.complete_header).to_be_visible()
    checkout.back_home()

    inventory.menu.logout()
    next_user = log_in_as(page, config.PERFORMANCE_GLITCH_USER)

    expect(next_user.cart_badge).to_have_count(0)
    assert stored_cart(page) == []


@pytest.mark.xfail(
    reason="Known defect: the stored cart is not tied to a user, so after a logout the next shopper "
    "on the same browser inherits the previous shopper's items",
    strict=True,
)
def test_next_user_starts_with_an_empty_cart(inventory: InventoryPage):
    page = inventory.page
    inventory.add_to_cart(PRODUCT)
    expect(inventory.cart_badge).to_have_text("1")
    inventory.menu.logout()

    next_user = log_in_as(page, config.PERFORMANCE_GLITCH_USER)
    next_user.go_to_cart()

    assert CartPage(page).names() == [], "the previous shopper's items should not appear"
    assert stored_cart(page) == []
