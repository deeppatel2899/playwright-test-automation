"""Direct navigation and URL tampering: what a logged-in user reaches by editing
the address bar instead of clicking through the store.

The UI only ever links to valid product ids and to each checkout step in
order, so none of these paths are exercised by click-through tests. Sauce Demo
renders every page client-side and decides what to show from the URL and
localStorage alone, which makes it easy to land somewhere the flow never meant
to allow. Behaviour that holds is asserted directly; places where the URL lets
a user skip a rule or see an inconsistent state are recorded as strict xfails,
so a fix shows up as an unexpected pass."""

import json
import re

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, ProductPage

BACKPACK = "Sauce Labs Backpack"
BACKPACK_ID = 4
NOT_FOUND = "ITEM NOT FOUND"


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


@pytest.mark.parametrize(
    "raw_id",
    [
        pytest.param("04", id="leading-zero"),
        pytest.param("%204", id="leading-space"),
        pytest.param("4.5", id="decimal"),
        pytest.param(f"{BACKPACK_ID}&id=0", id="repeated-param"),
    ],
)
def test_loosely_formatted_ids_never_open_a_different_product(inventory: InventoryPage, raw_id):
    """The page parses the id leniently. That is acceptable as long as an id
    which reads as 4 always opens product 4, and never some other product
    (for example the second `id` in a repeated parameter)."""
    details = ProductPage(inventory.page).open_id(raw_id)

    expect(details.name).to_have_text(BACKPACK)
    expect(details.price).to_have_text("$29.99")


@pytest.mark.parametrize(
    "raw_id",
    [
        pytest.param("abc", id="text"),
        pytest.param("-1", id="negative"),
        pytest.param("", id="empty"),
        pytest.param(None, id="missing"),
    ],
)
def test_malformed_ids_show_not_found_instead_of_a_real_product(inventory: InventoryPage, raw_id):
    details = ProductPage(inventory.page)
    if raw_id is None:
        details.open()
    else:
        details.open_id(raw_id)

    expect(details.name).to_have_text(NOT_FOUND)
    expect(details.back_button).to_be_visible()


@pytest.mark.xfail(
    reason="Known defect: a not-found item can be added; the badge counts it, the cart lists nothing",
    strict=True,
)
def test_not_found_item_cannot_inflate_the_cart_count(inventory: InventoryPage):
    details = ProductPage(inventory.page).open_id(999)
    expect(details.name).to_have_text(NOT_FOUND)

    if details.add_button.is_visible():
        details.add_to_cart()

    # Whatever the page offers, the badge must agree with what the cart lists.
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    listed = cart.items.count()
    assert stored_cart(inventory.page) == [], (
        "a product that does not exist should never be stored in the cart"
    )
    if listed == 0:
        expect(cart.cart_badge).to_have_count(0, timeout=2_000)
    else:
        expect(cart.cart_badge).to_have_text(str(listed), timeout=2_000)


@pytest.mark.xfail(
    reason="Known defect: the overview opens by URL without customer details, so step one can be skipped",
    strict=True,
)
def test_overview_cannot_be_reached_without_customer_details(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    checkout = CheckoutPage(inventory.page)

    inventory.page.goto(config.UI_BASE_URL + "/checkout-step-two.html")

    # Either bounce back to step one or refuse to offer Finish.
    expect(checkout.finish_button).to_have_count(0, timeout=2_000)


@pytest.mark.xfail(
    reason="Known defect: the confirmation page opens by URL and thanks the user for an order never placed",
    strict=True,
)
def test_confirmation_page_does_not_confirm_an_order_that_was_never_placed(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    checkout = CheckoutPage(inventory.page)

    inventory.page.goto(config.UI_BASE_URL + "/checkout-complete.html")

    # The cart was not checked out, so it must not be thanked for.
    assert stored_cart(inventory.page) == [BACKPACK_ID], "visiting the page must not change the cart"
    expect(checkout.complete_header).to_have_count(0, timeout=2_000)


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/no-such-page.html", id="unknown-page"),
        pytest.param("/inventory.html/extra", id="extra-segment"),
        pytest.param("/INVENTORY.html", id="wrong-case"),
    ],
)
def test_unknown_paths_return_a_real_404(inventory: InventoryPage, path):
    """Mistyped URLs should get a real 404 status, not a 200 soft-404 that
    search engines and uptime monitors would treat as a working page.

    The status is read with the context's request client rather than from
    page.goto: the 404 body is the app shell, and on a repeat visit the
    browser may serve the navigation without a fresh network response."""
    response = inventory.page.context.request.get(config.UI_BASE_URL + path)

    assert response.status == 404, f"{path} answered {response.status}"


def test_unrecognised_query_and_fragment_are_ignored(inventory: InventoryPage):
    """Extra query parameters (such as a guessed `sort=hilo`) and a fragment
    must neither break the catalog nor change its default order."""
    default_names = inventory.names()

    inventory.page.goto(config.UI_BASE_URL + "/inventory.html?sort=hilo&utm_source=mail#top")

    expect(inventory.page).to_have_url(re.compile(r"/inventory\.html\?"))
    expect(inventory.items).to_have_count(len(default_names))
    assert inventory.names() == default_names
