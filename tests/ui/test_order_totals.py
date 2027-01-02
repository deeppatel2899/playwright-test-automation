"""Order totals for every possible cart: all 63 non-empty combinations of the
six products, checked to the cent on the checkout overview.

Click-through checkout tests can only afford a few carts, and they usually
compare amounts as floats with a tolerance, which hides money bugs that only
show up for particular sums. Here each combination is written straight into
`cart-contents` in localStorage (the same list of product ids the Add buttons
write, which the first test confirms) and the overview is opened directly, so
the whole space takes seconds instead of hours of clicking.

Expected amounts are worked out in integer cents from the prices the catalog
shows, with tax at 8% rounded half up, and compared with the page as exact
text. Tax and total are right for every cart. The item total is not: for some
carts the page prints the raw floating-point sum, such as
`Item total: $59.980000000000004` for the Bike Light and the Fleece Jacket.
That defect is tracked as a strict xfail, so a fix shows up as an unexpected
pass."""

import itertools
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CheckoutPage, InventoryPage

TAX_RATE = Decimal("0.08")


class Product(NamedTuple):
    name: str
    cents: int


class Overview(NamedTuple):
    subtotal: str
    tax: str
    total: str


def dollars(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"


def expected_overview(cents: list[int]) -> Overview:
    subtotal = sum(cents)
    tax = int((subtotal * TAX_RATE).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return Overview(
        f"Item total: {dollars(subtotal)}", f"Tax: {dollars(tax)}", f"Total: {dollars(subtotal + tax)}"
    )


@pytest.fixture
def catalog(inventory: InventoryPage) -> dict[int, Product]:
    """Product id -> name and price in cents, read from the products page itself,
    so a price change on the site moves the expectations with it."""
    products = {}
    for card in inventory.items.all():
        link_id = card.locator("a[id$='_title_link']").get_attribute("id")
        product_id = int(re.fullmatch(r"item_(\d+)_title_link", link_id).group(1))
        price = card.locator(".inventory_item_price").inner_text()
        products[product_id] = Product(
            card.locator(".inventory_item_name").inner_text(), int(Decimal(price.lstrip("$")) * 100)
        )
    assert len(products) == 6
    return products


def all_carts(catalog: dict[int, Product]) -> list[tuple[int, ...]]:
    ids = sorted(catalog)
    return [combo for size in range(1, len(ids) + 1) for combo in itertools.combinations(ids, size)]


def open_overview_with(page: Page, cart: tuple[int, ...]) -> CheckoutPage:
    page.evaluate("ids => localStorage.setItem('cart-contents', JSON.stringify(ids))", list(cart))
    page.goto(config.UI_BASE_URL + "/checkout-step-two.html")
    overview = CheckoutPage(page)
    expect(overview.total).to_be_visible()
    return overview


def read_overview(overview: CheckoutPage) -> Overview:
    return Overview(overview.subtotal.inner_text(), overview.tax.inner_text(), overview.total.inner_text())


def describe(cart: tuple[int, ...], catalog: dict[int, Product]) -> str:
    return " + ".join(catalog[i].name for i in cart)


def test_seeded_cart_is_the_same_data_the_add_buttons_write(inventory: InventoryPage, catalog):
    """The shortcut is only valid if it stores what a real shopper's clicks store."""
    for product in catalog.values():
        inventory.add_to_cart(product.name)

    stored = json.loads(inventory.page.evaluate("() => localStorage.getItem('cart-contents')"))

    assert sorted(stored) == sorted(catalog)


def test_every_cart_lists_its_items_and_charges_exact_tax_and_total(inventory: InventoryPage, catalog):
    carts = all_carts(catalog)
    assert len(carts) == 63
    problems = []
    for cart in carts:
        overview = open_overview_with(inventory.page, cart)
        names = overview.items.locator(".inventory_item_name").all_inner_texts()
        quantities = overview.items.locator(".cart_quantity").all_inner_texts()
        actual = read_overview(overview)
        expected = expected_overview([catalog[i].cents for i in cart])

        if names != [catalog[i].name for i in cart] or quantities != ["1"] * len(cart):
            problems.append(f"{describe(cart, catalog)}: listed {names} x {quantities}")
        if (actual.tax, actual.total) != (expected.tax, expected.total):
            problems.append(f"{describe(cart, catalog)}: {actual.tax}, {actual.total}; expected {expected}")

    assert not problems, "\n".join(problems)


def test_item_total_has_the_right_value_for_every_cart(inventory: InventoryPage, catalog):
    """Whatever the formatting, the number shown must round to the true sum.
    This separates a display bug from a wrong charge."""
    wrong = []
    for cart in all_carts(catalog):
        shown = read_overview(open_overview_with(inventory.page, cart)).subtotal
        value = Decimal(shown.split("$")[-1]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if value * 100 != sum(catalog[i].cents for i in cart):
            wrong.append(f"{describe(cart, catalog)}: {shown}")

    assert not wrong, "\n".join(wrong)


@pytest.mark.xfail(
    reason="Known defect: the item total is the raw floating-point sum, so some carts show "
    "amounts like 'Item total: $59.980000000000004' instead of two decimal places",
    strict=True,
)
def test_item_total_is_printed_in_whole_cents_for_every_cart(inventory: InventoryPage, catalog):
    misprinted = []
    for cart in all_carts(catalog):
        actual = read_overview(open_overview_with(inventory.page, cart)).subtotal
        expected = expected_overview([catalog[i].cents for i in cart]).subtotal
        if actual != expected:
            misprinted.append(f"{describe(cart, catalog)}: {actual!r}, expected {expected!r}")

    assert not misprinted, f"{len(misprinted)} of 63 carts misprinted:\n" + "\n".join(misprinted)
