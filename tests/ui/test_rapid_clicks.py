"""Impatient users: double-clicks and rapid repeated clicks.

Click-through tests press every button exactly once and wait for the page to
settle, but real shoppers double-click buttons out of habit and hammer them
when the page feels slow. Each click a user aims at one control can land on a
different one if the page re-renders under the pointer, so the property under
test is: one intended action gives one result.

Navigation buttons and fast single clicks hold up, so those are asserted
directly: rapid clicks add every product, and double-clicking through checkout
still stops on every step and places one order. Sauce Demo's cart buttons
toggle in place, though, and the cart list moves up after a removal, so a
double-click is read as two different actions. Those are strict xfails that
assert what the user meant, so a fix shows up as an unexpected pass."""

import json
import re

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage, ProductPage

BACKPACK = "Sauce Labs Backpack"
BACKPACK_ID = 4
BIKE_LIGHT = "Sauce Labs Bike Light"
ONESIE = "Sauce Labs Onesie"


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


# --- behaviour that holds ---------------------------------------------------


def test_rapid_clicks_add_every_product(inventory: InventoryPage):
    """Clicking down the whole catalog with no pause between clicks must not
    drop or duplicate an item while the page re-renders after each one."""
    buttons = inventory.page.locator('[data-test^="add-to-cart-"]')
    ids = [buttons.nth(i).get_attribute("data-test") for i in range(buttons.count())]
    assert len(ids) == 6

    for data_test in ids:
        inventory.page.locator(f'[data-test="{data_test}"]').click(delay=0, no_wait_after=True)

    expect(inventory.cart_badge).to_have_text("6")
    assert sorted(stored_cart(inventory.page)) == list(range(6))
    inventory.go_to_cart()
    expect(CartPage(inventory.page).items).to_have_count(6)


def test_double_clicks_through_checkout_stop_at_every_step(inventory: InventoryPage):
    """A double-click on Checkout, Continue or Finish must move one step, not
    two: skipping the overview would place an order the user never reviewed."""
    page = inventory.page
    inventory.add_to_cart(BACKPACK)
    inventory.go_to_cart()

    CartPage(page).checkout_button.dblclick()
    expect(page).to_have_url(re.compile(r"/checkout-step-one\.html$"))

    checkout = CheckoutPage(page)
    checkout.first_name.fill("Deep")
    checkout.last_name.fill("Patel")
    checkout.postal_code.fill("V2N 4Z9")
    checkout.continue_button.dblclick()
    expect(page).to_have_url(re.compile(r"/checkout-step-two\.html$"))
    expect(checkout.items).to_have_count(1)

    checkout.finish_button.dblclick()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")
    expect(inventory.cart_badge).to_have_count(0)
    assert stored_cart(page) == []

    checkout.back_home_button.dblclick()
    expect(page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(inventory.cart_badge).to_have_count(0)


def test_double_click_login_signs_in_once(login_page: LoginPage):
    page = login_page.page
    login_page.username.fill(config.STANDARD_USER)
    login_page.password.fill(config.UI_PASSWORD)

    login_page.login_button.dblclick()

    expect(page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(InventoryPage(page).title).to_have_text("Products")
    expect(login_page.error).to_have_count(0)


# --- cart toggles that read a double-click as two actions (known defects) ---


@pytest.mark.xfail(
    reason="Known defect: Add to cart turns into Remove under the pointer, "
    "so a double-click adds the item and immediately removes it",
    strict=True,
)
def test_double_click_add_on_products_page_keeps_the_item(inventory: InventoryPage):
    inventory.add_button(BACKPACK).dblclick()

    expect(inventory.cart_badge).to_have_text("1")
    assert stored_cart(inventory.page) == [BACKPACK_ID]


@pytest.mark.xfail(
    reason="Known defect: the product page's Add to cart toggles the same way, "
    "so a double-click leaves the cart empty",
    strict=True,
)
def test_double_click_add_on_product_page_keeps_the_item(inventory: InventoryPage):
    details = ProductPage(inventory.page).open_id(BACKPACK_ID)
    expect(details.name).to_have_text(BACKPACK)

    details.add_button.dblclick()

    expect(details.cart_badge).to_have_text("1")
    assert stored_cart(inventory.page) == [BACKPACK_ID]


@pytest.mark.xfail(
    reason="Known defect: Remove on the products page turns back into Add to cart, "
    "so a double-click puts the item straight back in the cart",
    strict=True,
)
def test_double_click_remove_on_products_page_removes_the_item(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")

    inventory.remove_button(BACKPACK).dblclick()

    expect(inventory.cart_badge).to_have_count(0)
    assert stored_cart(inventory.page) == []


@pytest.mark.xfail(
    reason="Known defect: after a cart row is removed the next row moves up, "
    "so the second click of a double-click removes a different item too",
    strict=True,
)
def test_double_click_remove_in_cart_removes_only_that_item(inventory: InventoryPage):
    for product in (BACKPACK, BIKE_LIGHT, ONESIE):
        inventory.add_to_cart(product)
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    expect(cart.items).to_have_count(3)

    inventory.page.locator('[data-test="remove-sauce-labs-backpack"]').dblclick()

    expect(cart.item_names).to_have_text([BIKE_LIGHT, ONESIE])
    expect(cart.cart_badge).to_have_text("2")
