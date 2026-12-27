"""Restricted browser storage tests.

Not every shopper's browser lets a site store data. Blocking all cookies is a
setting in every major browser, strict privacy modes and enterprise policies
make `localStorage` throw a `SecurityError`, and a nearly full disk makes
writes fail with `QuotaExceededError`. Sauce Demo keeps the session in a
cookie and the cart in `localStorage`, so each restriction hits a different
part of the store.

Each restriction is simulated with `add_init_script`, which runs before any of
the store's own scripts, by replacing the matching browser API with one that
behaves like the restricted original. This works the same way in Chromium and
Firefox, so both CI legs see identical conditions:

* with cookies blocked, login must fail closed (no way into the store);
* `sessionStorage` and IndexedDB being unavailable must not matter, because the
  store never uses them: a full purchase still completes;
* with storage full, the cart saved earlier must still be shown, and a failed
  Add to cart must not leave the badge and the stored cart disagreeing.

Three ways the store handles these conditions badly are strict `xfail`s: the
cookie-blocked login error blames the shopper for not being logged in instead
of naming cookies, an unavailable `localStorage` leaves a blank page, and a
full storage drops Add to cart clicks without telling the shopper."""

import json

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

BACKPACK = "Sauce Labs Backpack"  # product id 4
BIKE_LIGHT = "Sauce Labs Bike Light"  # product id 0

# `document.cookie` with cookies blocked: reads are empty, writes are ignored.
BLOCK_COOKIES = """
Object.defineProperty(Document.prototype, 'cookie', {
  configurable: true, get() { return ''; }, set(value) {},
});
"""

# What strict privacy settings do: touching the storage object itself throws.
BLOCK_LOCAL_STORAGE = """
Object.defineProperty(window, 'localStorage', {
  configurable: true,
  get() { throw new DOMException('The operation is insecure.', 'SecurityError'); },
});
"""

BLOCK_SESSION_STORAGE_AND_INDEXED_DB = """
for (const name of ['sessionStorage', 'indexedDB']) {
  Object.defineProperty(window, name, {
    configurable: true,
    get() { throw new DOMException('The operation is insecure.', 'SecurityError'); },
  });
}
"""

# A full disk: existing data can still be read, but every write fails.
FULL_STORAGE = """
Storage.prototype.setItem = function () {
  throw new DOMException('The quota has been exceeded.', 'QuotaExceededError');
};
"""


def login(page: Page) -> LoginPage:
    login_page = LoginPage(page).open()
    login_page.login(config.STANDARD_USER, config.UI_PASSWORD)
    return login_page


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return sorted(json.loads(raw)) if raw else []


def test_login_with_cookies_blocked_fails_closed(page: Page):
    page.add_init_script(BLOCK_COOKIES)
    login_page = login(page)

    expect(login_page.error).to_be_visible()
    expect(page).to_have_url(config.UI_BASE_URL + "/")
    assert page.context.cookies() == [], "a blocked cookie must not reach the browser's jar"


@pytest.mark.xfail(
    reason='Known defect: with cookies blocked, login reports "You can only access '
    "'/inventory.html' when you are logged in\" right after a correct login, and never "
    "says that cookies are required",
    raises=AssertionError,
    strict=True,
)
def test_login_error_with_cookies_blocked_names_cookies(page: Page):
    page.add_init_script(BLOCK_COOKIES)
    login_page = login(page)

    expect(login_page.error).to_contain_text("cookie", ignore_case=True, timeout=5000)


def test_purchase_does_not_need_session_storage_or_indexed_db(page: Page):
    page.add_init_script(BLOCK_SESSION_STORAGE_AND_INDEXED_DB)
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    login(page)

    inventory = InventoryPage(page)
    expect(inventory.title).to_have_text("Products")
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")
    inventory.go_to_cart()
    CartPage(page).checkout()

    checkout = CheckoutPage(page)
    checkout.fill_info("Ada", "Lovelace", "V5K 0A1")
    expect(checkout.items).to_have_count(1)
    checkout.finish()

    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    assert errors == [], f"the store touched blocked storage: {errors}"


@pytest.mark.xfail(
    reason="Known defect: when localStorage is unavailable, the SecurityError it throws "
    "is not caught, so the store renders nothing and the login form never appears",
    raises=AssertionError,
    strict=True,
)
def test_store_renders_without_local_storage(page: Page):
    page.add_init_script(BLOCK_LOCAL_STORAGE)
    login_page = LoginPage(page).open()

    expect(login_page.login_button).to_be_visible(timeout=5000)


def test_full_storage_still_shows_the_saved_cart(inventory: InventoryPage):
    page = inventory.page
    inventory.add_to_cart(BIKE_LIGHT)
    expect(inventory.cart_badge).to_have_text("1")

    page.add_init_script(FULL_STORAGE)
    page.reload()

    expect(inventory.title).to_have_text("Products")
    expect(inventory.cart_badge).to_have_text("1")
    inventory.go_to_cart()
    assert CartPage(page).names() == [BIKE_LIGHT]


def test_failed_add_to_cart_leaves_badge_and_stored_cart_in_agreement(inventory: InventoryPage):
    """A write that fails must fail completely: a badge counting an item that
    was never saved would lose it on the next reload."""
    page = inventory.page
    page.add_init_script(FULL_STORAGE)
    page.reload()
    errors = []
    page.on("pageerror", lambda error: errors.append(error))

    inventory.add_to_cart(BACKPACK)

    expect(inventory.add_button(BACKPACK)).to_be_visible()
    expect(inventory.cart_badge).to_have_count(0)
    assert stored_cart(page) == []
    assert any("quota" in str(e).lower() for e in errors), "the failed write should surface as an error"

    inventory.go_to_cart()
    expect(CartPage(page).items).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: when storage is full, Add to cart throws QuotaExceededError "
    "and does nothing, with no message, so the shopper cannot tell why the cart stays empty",
    raises=AssertionError,
    strict=True,
)
def test_add_to_cart_with_full_storage_reaches_the_cart(inventory: InventoryPage):
    page = inventory.page
    page.add_init_script(FULL_STORAGE)
    page.reload()

    inventory.add_to_cart(BACKPACK)

    expect(inventory.cart_badge).to_have_text("1", timeout=5000)
