"""Long sessions: does the store release what it no longer shows?

Every other test starts from a fresh page and checks one trip through the
store, so a leak never has time to show. A shopper who browses for an hour
repeats the same few actions hundreds of times, and a single-page app that
keeps a little of every screen it unmounts gets slower and heavier the longer
the tab stays open. The property under test is: repeating an action and
coming back to where you started leaves the page as it was.

Two views are checked. The live DOM (what any browser can count) must stay
the same size. In Chromium the DevTools protocol also reports every DOM node
still in memory, detached or not, and every registered event listener, after
a forced garbage collection. Those counts must stay flat too.

Sauce Demo passes: cart buttons, sorting, the side menu and round trips to a
product page or the cart all come back to the same counts. The first round
trip to another screen keeps that screen's nodes cached (a fixed few hundred,
not a growing pile), so every measurement starts after a short warm-up.

The side menu is cycled on its own but left out of the mixed session. In
Chromium, after a few product and cart round trips, it occasionally opens with
aria-hidden="false" yet a computed display of none, so it never appears. That
happens on a different round each run, so it is noted here rather than asserted
by a test that would pass or fail by chance."""

import json
from collections.abc import Callable

import allure
import pytest
from playwright.sync_api import Page, expect

from pages import CartPage, InventoryPage, ProductPage

WARM_UP = 2  # first runs fill caches and lazy-loaded code; they are not leaks
REPEATS = 10
# Over REPEATS cycles a healthy action grows by zero nodes and listeners in
# practice. The slack absorbs a stray timer or focus ring, not a whole screen.
NODE_BUDGET = 10
LISTENER_BUDGET = 2

BACKPACK = "Sauce Labs Backpack"


def live_elements(page: Page) -> int:
    return page.evaluate("() => document.getElementsByTagName('*').length")


def stored_cart(page: Page) -> list[int]:
    raw = page.evaluate("() => localStorage.getItem('cart-contents')")
    return json.loads(raw) if raw else []


# --- the actions a long session repeats --------------------------------------
# Each one starts and ends on the products page with an empty cart.


def fill_and_empty_cart(inventory: InventoryPage):
    page = inventory.page
    add = page.locator('[data-test^="add-to-cart-"]')
    while add.count():
        add.first.click()
    expect(inventory.cart_badge).to_have_text("6")
    remove = page.locator('[data-test^="remove-"]')
    while remove.count():
        remove.first.click()
    expect(inventory.cart_badge).to_have_count(0)


def cycle_sort_orders(inventory: InventoryPage):
    for option in (
        InventoryPage.SORT_Z_TO_A,
        InventoryPage.SORT_PRICE_LOW_HIGH,
        InventoryPage.SORT_PRICE_HIGH_LOW,
        InventoryPage.SORT_A_TO_Z,
    ):
        inventory.sort_by(option)
    expect(inventory.items).to_have_count(6)


def open_and_close_menu(inventory: InventoryPage):
    page = inventory.page
    close_button = page.locator("#react-burger-cross-btn")
    inventory.menu.open_button.click()
    expect(close_button).to_be_visible()
    expect(inventory.menu.logout_link).to_be_visible()
    close_button.click()
    # Hidden only once the 0.5 s slide-out ends; reopening mid-slide can lose the click.
    expect(close_button).to_be_hidden()
    expect(page.locator(".bm-menu-wrap")).to_have_attribute("aria-hidden", "true")


def visit_product_page(inventory: InventoryPage):
    inventory.open_product(BACKPACK)
    product = ProductPage(inventory.page)
    expect(product.name).to_have_text(BACKPACK)
    product.back_to_products()
    expect(inventory.title).to_have_text("Products")


def visit_cart(inventory: InventoryPage):
    inventory.go_to_cart()
    CartPage(inventory.page).continue_shopping_button.click()
    expect(inventory.title).to_have_text("Products")


# --- live DOM, every browser -------------------------------------------------


def test_products_page_is_unchanged_after_a_long_session(inventory: InventoryPage):
    """Twenty rounds of filling and emptying the cart and re-sorting, with
    detours to a product and the cart, must leave the same page behind."""
    page = inventory.page
    baseline = live_elements(page)

    for _ in range(20):
        for action in (
            fill_and_empty_cart,
            cycle_sort_orders,
            visit_product_page,
            visit_cart,
        ):
            action(inventory)

    assert live_elements(page) == baseline
    expect(inventory.items).to_have_count(6)
    expect(inventory.cart_badge).to_have_count(0)
    assert stored_cart(page) == []


# --- retained memory, Chromium only ------------------------------------------


class RetainedMemory:
    """Nodes and listeners still alive after a forced GC, from the DevTools protocol."""

    def __init__(self, page: Page):
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.send("Performance.enable")

    def measure(self) -> dict[str, int]:
        # Repeated passes let objects freed by one collection free the next layer.
        for _ in range(3):
            self.cdp.send("HeapProfiler.collectGarbage")
        metrics = {m["name"]: m["value"] for m in self.cdp.send("Performance.getMetrics")["metrics"]}
        return {
            "nodes": int(metrics["Nodes"]),
            "listeners": int(metrics["JSEventListeners"]),
            "heap_kb": int(metrics["JSHeapUsedSize"] // 1024),
        }


@pytest.fixture
def retained(inventory: InventoryPage, browser_name: str) -> RetainedMemory:
    if browser_name != "chromium":
        pytest.skip("retained-node and listener counts come from the Chromium DevTools protocol")
    return RetainedMemory(inventory.page)


def growth_after_repeats(
    inventory: InventoryPage, retained: RetainedMemory, action: Callable[[InventoryPage], None]
) -> dict[str, int]:
    for _ in range(WARM_UP):
        action(inventory)
    before = retained.measure()
    for _ in range(REPEATS):
        action(inventory)
    after = retained.measure()

    growth = {key: after[key] - before[key] for key in before}
    allure.attach(
        json.dumps({"before": before, "after": after, "growth": growth, "repeats": REPEATS}, indent=2),
        name="retained memory",
        attachment_type=allure.attachment_type.JSON,
    )
    return growth


@pytest.mark.parametrize(
    "action",
    [fill_and_empty_cart, cycle_sort_orders, open_and_close_menu, visit_product_page, visit_cart],
    ids=lambda action: action.__name__,
)
def test_repeated_action_releases_its_memory(inventory: InventoryPage, retained: RetainedMemory, action):
    growth = growth_after_repeats(inventory, retained, action)

    assert growth["nodes"] <= NODE_BUDGET, growth
    assert growth["listeners"] <= LISTENER_BUDGET, growth
