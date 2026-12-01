"""Product detail pages must agree with the catalog, and the cart must behave
the same whichever page a shopper adds from.

The detail page is a separate render of the same product data, so a pricing or
copy change that only reaches one of them is a realistic regression. The
checkout test closes the loop: what the catalog advertises is what gets
charged, with tax at Sauce Demo's 8% rate."""

import re

import pytest
from playwright.sync_api import expect

from pages import CartPage, CheckoutPage, InventoryPage, ProductPage

PRODUCTS = [
    "Sauce Labs Backpack",
    "Sauce Labs Bike Light",
    "Sauce Labs Bolt T-Shirt",
    "Sauce Labs Fleece Jacket",
    "Sauce Labs Onesie",
    "Test.allTheThings() T-Shirt (Red)",
]
TAX_RATE = 0.08


@pytest.mark.parametrize("product", PRODUCTS)
def test_detail_page_matches_catalog(inventory: InventoryPage, product):
    listed = inventory.listing(product)

    inventory.open_product(product)

    details = ProductPage(inventory.page)
    expect(details.page).to_have_url(re.compile(r"/inventory-item\.html\?id=\d+$"))
    assert details.details() == listed
    expect(details.image).to_have_attribute("alt", product)


def test_cart_state_is_shared_between_detail_page_and_catalog(inventory: InventoryPage):
    product = "Sauce Labs Fleece Jacket"
    inventory.open_product(product)
    details = ProductPage(inventory.page)

    details.add_to_cart()
    expect(details.cart_badge).to_have_text("1")
    expect(details.remove_button).to_be_visible()

    details.back_to_products()
    expect(inventory.page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(inventory.remove_button(product)).to_be_visible()

    inventory.open_product(product)
    details.remove_from_cart()
    expect(details.cart_badge).to_have_count(0)
    expect(details.add_button).to_be_visible()


def test_unknown_product_id_shows_not_found(inventory: InventoryPage):
    details = ProductPage(inventory.page).open_id(999)

    expect(details.name).to_have_text("ITEM NOT FOUND")


def test_checkout_charges_catalog_prices_plus_tax(inventory: InventoryPage):
    """Buy the whole catalog and check the overview against the listed prices."""
    listed_total = round(sum(inventory.prices()), 2)
    for product in PRODUCTS:
        inventory.add_to_cart(product)
    expect(inventory.cart_badge).to_have_text(str(len(PRODUCTS)))

    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    checkout = CheckoutPage(inventory.page)
    checkout.fill_info("Deep", "Patel", "V2N 4Z9")

    subtotal, tax, total = checkout.amounts()
    assert subtotal == pytest.approx(listed_total)
    assert tax == pytest.approx(round(listed_total * TAX_RATE, 2))
    assert total == pytest.approx(round(subtotal + tax, 2))
