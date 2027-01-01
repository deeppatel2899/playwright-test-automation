"""Links that leave the store: the footer's social links and the menu's About.

Outbound links are easy to forget in a test plan because they point at
someone else's site, yet they are where a shopper is most likely to lose
their place. The properties under test:

* every logged-in page carries the same footer links, all over HTTPS;
* social links open in a new tab, so the store tab keeps its page, its cart
  and anything typed into a half-finished checkout form;
* that new tab gets no handle back to the store (`window.opener` is null,
  so the third-party page cannot redirect the store tab, a.k.a. reverse
  tabnabbing) and is not told which store page the shopper came from;
* the links say so themselves (`rel="noreferrer"`). Current Chromium and
  Firefox already treat `target="_blank"` as `noopener`, so stripping the
  attribute leaves `window.opener` null there; the attribute check covers
  older browsers, and the empty `document.referrer` is what fails today if
  the attribute goes missing (checked by removing it in a scratch run);
* About leaves in the same tab, and Back brings the shopper to a working
  store with the session and cart intact.

The third-party sites are never contacted: every request to them is answered
by a local stub, so the tests do not depend on X, Facebook or LinkedIn being
up, and cannot be blocked by their login walls or bot checks."""

import re

import pytest
from playwright.sync_api import BrowserContext, Page, Route, expect

import config
from pages import CartPage, CheckoutPage, Footer, InventoryPage, ProductPage

BACKPACK = "Sauce Labs Backpack"  # product id 4

SOCIAL_URLS = {
    "x": "https://x.com/saucelabs",
    "facebook": "https://www.facebook.com/saucelabs",
    "linkedin": "https://www.linkedin.com/company/sauce-labs/",
}
ABOUT_URL = "https://saucelabs.com/"
EXTERNAL = re.compile(r"^https://(www\.)?(x|facebook|linkedin|saucelabs)\.com/")
STUB_HTML = "<!doctype html><title>stub</title><h1>Stubbed third-party page</h1>"


@pytest.fixture(autouse=True)
def stub_external_sites(context: BrowserContext) -> list[str]:
    """Answer every request to the linked sites locally; returns the URLs asked for."""
    requested: list[str] = []

    def handle(route: Route):
        requested.append(route.request.url)
        if route.request.resource_type == "document":
            route.fulfill(status=200, content_type="text/html", body=STUB_HTML)
        else:
            route.abort()

    context.route(EXTERNAL, handle)
    return requested


def checkout_overview(page: Page) -> None:
    CheckoutPage(page).open().fill_info("Ada", "Lovelace", "10115")
    expect(page).to_have_url(re.compile(r"checkout-step-two\.html"))


PAGES = {
    "inventory": lambda page: InventoryPage(page).open(),
    "product": lambda page: ProductPage(page).open_id(4),
    "cart": lambda page: CartPage(page).open(),
    "checkout-info": lambda page: CheckoutPage(page).open(),
    "checkout-overview": checkout_overview,
}


@pytest.mark.parametrize("name", PAGES)
def test_every_logged_in_page_has_the_same_social_links(inventory: InventoryPage, name: str):
    page = inventory.page
    PAGES[name](page)
    footer = Footer(page)

    links = footer.links.evaluate_all(
        "els => els.map(a => ({href: a.href, target: a.target, rel: a.relList.value}))"
    )

    assert [link["href"] for link in links] == list(SOCIAL_URLS.values())
    for link in links:
        assert link["href"].startswith("https://"), link
        assert link["target"] == "_blank", link
        # Either token stops the new tab from getting window.opener.
        assert {"noopener", "noreferrer"} & set(link["rel"].split()), link


@pytest.mark.parametrize("network", Footer.SOCIAL)
def test_social_link_opens_a_tab_that_cannot_reach_back_into_the_store(
    inventory: InventoryPage, stub_external_sites: list[str], network: str
):
    page = inventory.page
    inventory.add_to_cart(BACKPACK)
    store_url = page.url

    with page.expect_popup() as popup_info:
        Footer(page).social_link(network).click()
    popup = popup_info.value
    popup.wait_for_load_state()

    assert popup.url == SOCIAL_URLS[network]
    assert stub_external_sites == [SOCIAL_URLS[network]]
    assert popup.evaluate("() => window.opener") is None
    assert popup.evaluate("() => document.referrer") == ""

    # The store tab did not move and still holds the cart.
    assert page.url == store_url
    expect(inventory.title).to_have_text("Products")
    expect(inventory.cart_badge).to_have_text("1")


def test_social_link_mid_checkout_keeps_the_typed_details(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    checkout = CheckoutPage(inventory.page).open()
    checkout.first_name.fill("Ada")
    checkout.last_name.fill("Lovelace")
    checkout.postal_code.fill("10115")

    with inventory.page.expect_popup() as popup_info:
        Footer(inventory.page).social_link("linkedin").click()
    popup_info.value.close()

    expect(checkout.first_name).to_have_value("Ada")
    expect(checkout.last_name).to_have_value("Lovelace")
    expect(checkout.postal_code).to_have_value("10115")
    checkout.continue_button.click()
    expect(checkout.items).to_have_count(1)
    expect(checkout.finish_button).to_be_visible()


def test_about_leaves_in_the_same_tab_and_back_restores_the_store(
    inventory: InventoryPage, stub_external_sites: list[str]
):
    page = inventory.page
    inventory.add_to_cart(BACKPACK)

    inventory.menu.about()

    expect(page).to_have_url(ABOUT_URL)
    assert stub_external_sites == [ABOUT_URL]
    assert page.context.pages == [page], "About should not open a new tab"

    page.go_back()

    expect(page).to_have_url(config.UI_BASE_URL + InventoryPage.path)
    expect(inventory.title).to_have_text("Products")
    expect(inventory.cart_badge).to_have_text("1")
    expect(inventory.remove_button(BACKPACK)).to_be_visible()
