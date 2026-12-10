"""JavaScript error tests: a healthy shopping trip must not throw, and when a
feature does throw, the failure must be contained and reported.

Sauce Demo ships an `error_user` whose clicks fail with uncaught exceptions and
no message on screen. That makes it a good check on the monitor itself: the same
JsErrorLog that must stay empty for standard_user has to catch these."""

import re

import pytest
from playwright.sync_api import Page, Route, expect

import config
from js_errors import JsErrorLog
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage, ProductPage

WORKING_PRODUCT = "Sauce Labs Backpack"
# error_user cannot add these three; the other three work.
BROKEN_PRODUCTS = ["Sauce Labs Bolt T-Shirt", "Sauce Labs Fleece Jacket", "Test.allTheThings() T-Shirt (Red)"]


@pytest.fixture
def crash_reports(page: Page) -> list[str]:
    """Answers the store's crash reports locally and records each one, so tests
    can assert on them without sending made-up crashes to the real service."""
    reports: list[str] = []

    def capture(route: Route):
        reports.append(route.request.method)
        route.fulfill(status=200, json={"response": "ok"}, headers={"Access-Control-Allow-Origin": "*"})

    page.route(re.compile(r"^https://submit\.backtrace\.io/"), capture)
    return reports


@pytest.fixture
def js_errors(page: Page) -> JsErrorLog:
    return JsErrorLog().attach(page)


@pytest.fixture
def error_inventory(page: Page, crash_reports, js_errors) -> InventoryPage:
    """error_user on the products page, with the monitor attached before login."""
    LoginPage(page).open().login(config.ERROR_USER, config.UI_PASSWORD)
    inventory = InventoryPage(page)
    expect(inventory.items).to_have_count(6)
    return inventory


def start_checkout(inventory: InventoryPage) -> CheckoutPage:
    inventory.add_to_cart(WORKING_PRODUCT)
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    return CheckoutPage(inventory.page)


def test_full_shopping_trip_raises_no_js_errors(page: Page, crash_reports, js_errors):
    """Uses every control that breaks for error_user, as a user for whom they work."""
    LoginPage(page).open().login(config.STANDARD_USER, config.UI_PASSWORD)
    inventory = InventoryPage(page)
    expect(inventory.items).to_have_count(6)

    for option in (inventory.SORT_Z_TO_A, inventory.SORT_PRICE_LOW_HIGH, inventory.SORT_PRICE_HIGH_LOW):
        inventory.sort_by(option)
        expect(inventory.sort_select).to_have_value(option)
    for product in [WORKING_PRODUCT, *BROKEN_PRODUCTS]:
        inventory.add_to_cart(product)
    expect(inventory.cart_badge).to_have_text("4")
    inventory.remove_from_cart(BROKEN_PRODUCTS[0])
    expect(inventory.cart_badge).to_have_text("3")

    inventory.open_product(BROKEN_PRODUCTS[1])
    product_page = ProductPage(page)
    product_page.remove_from_cart()
    expect(product_page.cart_badge).to_have_text("2")
    product_page.back_to_products()

    inventory.go_to_cart()
    CartPage(page).checkout()
    checkout = CheckoutPage(page)
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")

    assert js_errors.errors == [], "uncaught exceptions:\n" + "\n".join(js_errors.errors)
    assert js_errors.dialogs == []
    assert crash_reports == [], "the store reported a crash during a healthy purchase"


@pytest.mark.parametrize("product", BROKEN_PRODUCTS)
def test_failed_add_to_cart_throws_and_leaves_cart_unchanged(
    error_inventory: InventoryPage, js_errors, product
):
    """Nothing on screen says the click failed, so only the log can. The cart must
    not end up half-updated: button, badge and stored cart still agree."""
    error_inventory.add_to_cart(WORKING_PRODUCT)
    expect(error_inventory.cart_badge).to_have_text("1")
    assert js_errors.errors == [], "adding a working product should not throw"
    stored_cart = "() => localStorage.getItem('cart-contents')"
    before = error_inventory.page.evaluate(stored_cart)

    with error_inventory.page.expect_event("pageerror"):
        error_inventory.add_to_cart(product)

    assert js_errors.errors == ["Error: Failed to add item to the cart."]
    expect(error_inventory.add_button(product)).to_be_visible()
    expect(error_inventory.cart_badge).to_have_text("1")
    assert error_inventory.page.evaluate(stored_cart) == before


def test_uncaught_error_sends_one_crash_report(error_inventory: InventoryPage, crash_reports):
    """Silent failures are only fixable if the team hears about them."""
    assert crash_reports == [], "logging in should not report a crash"

    with error_inventory.page.expect_response(re.compile(r"^https://submit\.backtrace\.io/")):
        error_inventory.add_to_cart(BROKEN_PRODUCTS[0])

    assert crash_reports == ["POST"]


def test_broken_sort_alerts_and_keeps_the_order(error_inventory: InventoryPage, js_errors):
    """Sorting is the one fault error_user is told about, through an alert()."""
    names = error_inventory.names()

    error_inventory.sort_by(InventoryPage.SORT_Z_TO_A)

    # The dropdown must not claim an order the list does not have.
    expect(error_inventory.sort_select).to_have_value(InventoryPage.SORT_A_TO_Z)
    assert error_inventory.names() == names
    assert len(js_errors.dialogs) == 1
    assert "Sorting is broken" in js_errors.dialogs[0]


@pytest.mark.xfail(reason="Known defect: error_user cannot remove a product from the catalog", strict=True)
def test_error_user_can_remove_from_catalog(error_inventory: InventoryPage):
    error_inventory.add_to_cart(WORKING_PRODUCT)
    error_inventory.remove_from_cart(WORKING_PRODUCT)

    expect(error_inventory.add_button(WORKING_PRODUCT)).to_be_visible(timeout=3000)


@pytest.mark.xfail(
    reason="Known defect: for error_user the last name field stays empty, yet checkout accepts the form, "
    "skipping the required-field check",
    strict=True,
)
def test_checkout_without_last_name_is_refused_for_error_user(error_inventory: InventoryPage):
    checkout = start_checkout(error_inventory)
    checkout.fill_info("Deep", "", "V2N 4Z9")

    expect(checkout.error).to_contain_text("Last Name is required", timeout=3000)


@pytest.mark.xfail(
    reason="Known defect: Finish throws for error_user, so the order can never be placed", strict=True
)
def test_error_user_can_finish_an_order(error_inventory: InventoryPage):
    checkout = start_checkout(error_inventory)
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")
    checkout.finish()

    expect(checkout.complete_header).to_be_visible(timeout=3000)
