"""Client-side security tests: what a shopper's browser is trusted with, and
whether the store holds up when that trust is abused.

Sauce Demo has no server-side session. Who is logged in lives in the
`session-username` cookie and the cart in localStorage, both under the
browser's control. These tests check the protections that still apply in that
design (masked passwords, typed input never executed, unknown or locked users
turned away, a short-lived session cookie) and record the gaps as strict
`xfail`s: a forgeable session, a cookie scripts can read, a store any site can
frame, and a cart that breaks on stored data it did not write itself.

Nothing here attacks the real site: payloads only touch the test's own browser,
and the framing page is served locally with `page.route`."""

import time

import pytest
from playwright.sync_api import Dialog, Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

SESSION_COOKIE = "session-username"
CART_KEY = "cart-contents"
BACKPACK = "Sauce Labs Backpack"

# Each payload sets window.__xss if the browser ever runs it as markup or script.
PAYLOADS = [
    '<img src=x onerror="window.__xss=1">',
    '"><svg onload="window.__xss=1">',
    "<script>window.__xss=1</script>",
]

ATTACKER_URL = "https://attacker.example/"


@pytest.fixture
def dialogs(page: Page) -> list[str]:
    """Records (and dismisses) any alert, confirm or prompt the page opens."""
    opened: list[str] = []

    def record(dialog: Dialog):
        opened.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", record)
    return opened


def assert_not_executed(page: Page, dialogs: list[str]):
    assert page.evaluate("() => window.__xss") is None, "injected markup ran in the page"
    assert dialogs == [], f"page opened dialogs: {dialogs}"


def forge_session(page: Page, username: str):
    """Sets the session cookie by hand, without going through the login form."""
    page.context.add_cookies([{"name": SESSION_COOKIE, "value": username, "url": config.UI_BASE_URL}])


def store_cart(inventory: InventoryPage, raw: str) -> CartPage:
    """Writes raw text to the stored cart, then opens the cart page."""
    inventory.page.evaluate("([key, value]) => localStorage.setItem(key, value)", [CART_KEY, raw])
    return CartPage(inventory.page).open()


# --- Credentials and typed input ---------------------------------------------


def test_password_field_masks_input(login_page: LoginPage):
    expect(login_page.password).to_have_attribute("type", "password")


@pytest.mark.parametrize("payload", PAYLOADS)
def test_login_input_is_never_executed(login_page: LoginPage, dialogs, payload):
    login_page.login(payload, payload)
    expect(login_page.error).to_contain_text("do not match any user")
    expect(login_page.username).to_have_value(payload)
    assert_not_executed(login_page.page, dialogs)


@pytest.mark.parametrize("payload", PAYLOADS)
def test_checkout_input_is_never_executed(inventory: InventoryPage, dialogs, payload):
    inventory.add_to_cart(BACKPACK)
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    checkout = CheckoutPage(inventory.page)
    checkout.fill_info(payload, payload, payload)
    expect(checkout.finish_button).to_be_visible()
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    assert_not_executed(inventory.page, dialogs)


# --- Session cookie ----------------------------------------------------------


def test_session_cookie_expires_within_an_hour(inventory: InventoryPage):
    """SameSite is deliberately not asserted: the store sets none, and browsers then
    disagree (Chromium reports its Lax default, Firefox reports None)."""
    cookie = next(c for c in inventory.page.context.cookies() if c["name"] == SESSION_COOKIE)
    assert cookie["path"] == "/"
    remaining = cookie["expires"] - time.time()
    assert 0 < remaining <= 60 * 60, f"session should expire within an hour, not in {remaining:.0f}s"


@pytest.mark.parametrize("username", ["nobody", config.LOCKED_OUT_USER, "<b>admin</b>"])
def test_forged_cookie_for_invalid_user_is_rejected(page: Page, username):
    forge_session(page, username)
    inventory = InventoryPage(page).open()
    expect(page).to_have_url(config.UI_BASE_URL + "/")
    expect(inventory.items).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: login is checked only in the browser, so setting the session cookie "
    "to a valid username opens the store without a password",
    strict=True,
)
def test_forged_cookie_for_valid_user_needs_a_password(page: Page):
    forge_session(page, config.STANDARD_USER)
    InventoryPage(page).open()
    expect(page).to_have_url(config.UI_BASE_URL + "/")


@pytest.mark.xfail(
    reason="Known defect: the session cookie is set from JavaScript, so it is not HttpOnly and "
    "any injected script can read it",
    strict=True,
)
def test_session_cookie_is_hidden_from_scripts(inventory: InventoryPage):
    assert SESSION_COOKIE not in inventory.page.evaluate("() => document.cookie")


@pytest.mark.xfail(
    reason="Known defect: the session cookie lacks the Secure flag, so a browser would send it "
    "over plain HTTP",
    strict=True,
)
def test_session_cookie_is_secure(inventory: InventoryPage):
    cookie = next(c for c in inventory.page.context.cookies() if c["name"] == SESSION_COOKIE)
    assert cookie["secure"]


# --- Framing (clickjacking) --------------------------------------------------


@pytest.mark.xfail(
    reason="Known defect: no X-Frame-Options or CSP frame-ancestors, so any site can load the "
    "store in a hidden frame and trick shoppers into clicking it",
    strict=True,
)
def test_store_cannot_be_framed_by_another_site(page: Page):
    page.route(
        ATTACKER_URL,
        lambda route: route.fulfill(
            content_type="text/html",
            body=f'<iframe id="store" src="{config.UI_BASE_URL}/" width="800" height="600"></iframe>',
        ),
    )
    page.goto(ATTACKER_URL)  # waits for the load event, which includes the iframe
    framed = page.frame_locator("#store").locator('[data-test="login-button"]')
    assert framed.count() == 0, "the login form rendered inside another site's page"


# --- Stored cart -------------------------------------------------------------


def test_cart_is_rebuilt_from_stored_product_ids(inventory: InventoryPage):
    cart = store_cart(inventory, "[4, 0]")
    expect(cart.items).to_have_count(2)
    expect(cart.cart_badge).to_have_text("2")


@pytest.mark.xfail(
    reason="Known defect: a stored product id that is not in the catalog (e.g. a discontinued "
    "product) still counts in the cart badge but is not listed in the cart",
    strict=True,
)
def test_cart_badge_counts_only_listed_products(inventory: InventoryPage):
    cart = store_cart(inventory, "[4, 999]")
    expect(cart.items).to_have_count(1)
    expect(cart.cart_badge).to_have_text("1")


@pytest.mark.xfail(
    reason="Known defect: a stored cart that is not valid JSON throws while the page renders, "
    "leaving a blank page with no way back except clearing site data",
    strict=True,
)
def test_corrupt_stored_cart_does_not_break_the_store(inventory: InventoryPage):
    cart = store_cart(inventory, "not json")
    expect(cart.checkout_button).to_be_visible()
