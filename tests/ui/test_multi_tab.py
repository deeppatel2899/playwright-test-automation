"""Several tabs, several browsers and the history buttons.

Real shoppers open products in new tabs, leave old tabs lying around and
press Back. Every tab of one browser shares the same `session-username`
cookie and the same localStorage cart, so the property under test is that
no tab can show or write a cart that contradicts the others:

* a tab opened later sees the cart as it is now;
* a tab opened earlier catches up as soon as it navigates;
* a write from a stale tab merges with the stored cart instead of
  overwriting what another tab did (no lost update);
* logging out in one tab ends the session in all of them;
* a separate browser context shares nothing.

Assertions check the stored cart as well as the UI, so a failure says
whether the state or only its display is wrong."""

import json
import re

import pytest
from playwright.sync_api import Browser, Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

BACKPACK = "Sauce Labs Backpack"  # product id 4
BIKE_LIGHT = "Sauce Labs Bike Light"  # product id 0
PRODUCT_IDS = {BACKPACK: 4, BIKE_LIGHT: 0}


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


def open_tab(page: Page, page_object):
    """Open `page_object`'s page in a new tab of the same browser context."""
    return page_object(page.context.new_page()).open()


@pytest.fixture
def second_tab(inventory: InventoryPage) -> InventoryPage:
    """A second products tab, opened while the first one is still logged in."""
    tab = open_tab(inventory.page, InventoryPage)
    expect(tab.title).to_have_text("Products")
    return tab


def test_new_tab_shows_the_current_cart(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")

    cart = open_tab(inventory.page, CartPage)

    expect(cart.items).to_have_count(1)
    assert cart.names() == [BACKPACK]
    expect(cart.cart_badge).to_have_text("1")


def test_stale_tab_catches_up_when_it_navigates(inventory: InventoryPage, second_tab: InventoryPage):
    inventory.add_to_cart(BACKPACK)

    second_tab.go_to_cart()  # client-side navigation, no reload

    cart = CartPage(second_tab.page)
    expect(cart.items).to_have_count(1)
    assert cart.names() == [BACKPACK]


def test_stale_tab_add_merges_instead_of_overwriting(inventory: InventoryPage, second_tab: InventoryPage):
    """Tab two still believes the cart is empty when it adds an item. A naive
    write of its own state would silently drop the backpack added in tab one."""
    inventory.add_to_cart(BACKPACK)
    second_tab.add_to_cart(BIKE_LIGHT)

    assert sorted(stored_cart(second_tab.page)) == sorted(PRODUCT_IDS.values())
    expect(second_tab.cart_badge).to_have_text("2")

    inventory.page.reload()
    expect(inventory.cart_badge).to_have_text("2")
    inventory.go_to_cart()
    assert sorted(CartPage(inventory.page).names()) == sorted([BACKPACK, BIKE_LIGHT])


def test_stale_tab_does_not_undo_a_removal(inventory: InventoryPage, second_tab: InventoryPage):
    """Tab one removes the backpack; tab two, which still shows it in the cart,
    then adds something else. The removed backpack must stay removed."""
    second_tab.add_to_cart(BACKPACK)
    inventory.page.reload()
    inventory.go_to_cart()
    CartPage(inventory.page).remove(BACKPACK)
    assert stored_cart(inventory.page) == []

    second_tab.add_to_cart(BIKE_LIGHT)

    assert stored_cart(second_tab.page) == [PRODUCT_IDS[BIKE_LIGHT]]
    expect(second_tab.cart_badge).to_have_text("1")


@pytest.mark.xfail(
    reason="Known gap: an idle tab does not listen for storage events, so its cart badge stays stale "
    "until it is reloaded or navigates",
    strict=True,
)
def test_idle_tab_badge_updates_live(inventory: InventoryPage, second_tab: InventoryPage):
    inventory.add_to_cart(BACKPACK)

    expect(second_tab.cart_badge).to_have_text("1", timeout=3_000)


def test_logout_in_one_tab_ends_the_session_in_all(inventory: InventoryPage, second_tab: InventoryPage):
    inventory.menu.logout()
    expect(LoginPage(inventory.page).login_button).to_be_visible()

    second_tab.go_to_cart()

    expect(second_tab.page).to_have_url(config.UI_BASE_URL + "/")
    expect(LoginPage(second_tab.page).error).to_contain_text("when you are logged in")


def test_separate_browser_contexts_share_nothing(inventory: InventoryPage, browser: Browser):
    """A second browser profile (another person on another machine) must neither
    inherit the session nor see the first shopper's cart."""
    inventory.add_to_cart(BACKPACK)

    other = browser.new_context()
    try:
        stranger = other.new_page()
        InventoryPage(stranger).open()
        expect(stranger).to_have_url(config.UI_BASE_URL + "/")

        LoginPage(stranger).login(config.STANDARD_USER, config.UI_PASSWORD)
        other_inventory = InventoryPage(stranger)
        expect(other_inventory.title).to_have_text("Products")
        expect(other_inventory.cart_badge).to_have_count(0)
        assert stored_cart(stranger) == []
    finally:
        other.close()

    expect(inventory.cart_badge).to_have_text("1")


@pytest.fixture
def completed_order(inventory: InventoryPage) -> CheckoutPage:
    """The backpack bought, sitting on the order-complete page."""
    inventory.add_to_cart(BACKPACK)
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    checkout = CheckoutPage(inventory.page)
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    return checkout


def test_back_after_an_order_does_not_restore_the_cart(completed_order: CheckoutPage):
    completed_order.page.go_back()

    expect(completed_order.page).to_have_url(re.compile(r"/checkout-step-two\.html$"))
    expect(completed_order.items).to_have_count(0)
    assert stored_cart(completed_order.page) == []


@pytest.mark.xfail(
    reason="Known defect: Back after an order reopens the overview with an active Finish button "
    "for a $0.00 order",
    strict=True,
)
def test_back_after_an_order_cannot_place_it_again(completed_order: CheckoutPage):
    completed_order.page.go_back()
    expect(completed_order.page).to_have_url(re.compile(r"/checkout-step-two\.html$"))

    expect(completed_order.finish_button).to_have_count(0, timeout=2_000)
