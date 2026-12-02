"""Leaving and re-entering the purchase flow.

The happy-path purchase is covered in test_checkout.py. These tests cover the
exits: removing items from the cart page, "Continue Shopping", and Cancel at
each checkout step. The property under test is the same every time: the
cart only changes when the user changes it, and no exit silently places or
drops an order."""

import re

import pytest
from playwright.sync_api import expect

from pages import CartPage, CheckoutPage, InventoryPage

BACKPACK = "Sauce Labs Backpack"
ONESIE = "Sauce Labs Onesie"


@pytest.fixture
def cart(inventory: InventoryPage) -> CartPage:
    """Backpack and onesie in the cart, sitting on the cart page."""
    inventory.add_to_cart(BACKPACK)
    inventory.add_to_cart(ONESIE)
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    expect(cart.items).to_have_count(2)
    return cart


def fill_customer_info(checkout: CheckoutPage):
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")
    expect(checkout.page).to_have_url(re.compile(r"/checkout-step-two\.html$"))


def test_removing_from_cart_page_updates_cart_and_catalog(cart: CartPage):
    cart.remove(BACKPACK)

    expect(cart.items).to_have_count(1)
    assert cart.names() == [ONESIE]
    expect(cart.cart_badge).to_have_text("1")

    cart.continue_shopping()
    inventory = InventoryPage(cart.page)
    expect(inventory.add_button(BACKPACK)).to_be_visible()
    expect(inventory.remove_button(ONESIE)).to_be_visible()


def test_continue_shopping_keeps_cart_and_allows_adding_more(cart: CartPage):
    cart.continue_shopping()

    inventory = InventoryPage(cart.page)
    expect(inventory.page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(inventory.cart_badge).to_have_text("2")

    inventory.add_to_cart("Sauce Labs Bike Light")
    inventory.go_to_cart()
    assert sorted(cart.names()) == sorted([BACKPACK, ONESIE, "Sauce Labs Bike Light"])


def test_cancel_on_customer_info_returns_to_cart(cart: CartPage):
    cart.checkout()
    checkout = CheckoutPage(cart.page)

    checkout.cancel()

    expect(cart.page).to_have_url(re.compile(r"/cart\.html$"))
    expect(cart.items).to_have_count(2)


def test_cancel_on_overview_returns_to_catalog_without_ordering(cart: CartPage):
    cart.checkout()
    checkout = CheckoutPage(cart.page)
    fill_customer_info(checkout)
    expect(checkout.items).to_have_count(2)

    checkout.cancel()

    inventory = InventoryPage(cart.page)
    expect(inventory.page).to_have_url(re.compile(r"/inventory\.html$"))
    # Cancelling must not place the order: the cart is still full
    expect(inventory.cart_badge).to_have_text("2")


def test_completed_order_empties_the_cart(cart: CartPage):
    cart.checkout()
    checkout = CheckoutPage(cart.page)
    fill_customer_info(checkout)
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    expect(cart.cart_badge).to_have_count(0)

    checkout.back_home()

    inventory = InventoryPage(cart.page)
    expect(inventory.page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(inventory.add_button(BACKPACK)).to_be_visible()
    inventory.go_to_cart()
    expect(cart.items).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: Checkout works with an empty cart, and the order then completes for $0.00",
    strict=True,
)
def test_empty_cart_cannot_be_checked_out(inventory: InventoryPage):
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    expect(cart.items).to_have_count(0)

    cart.checkout()

    expect(cart.page).to_have_url(re.compile(r"/cart\.html$"), timeout=2_000)
