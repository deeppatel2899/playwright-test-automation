"""Print tests: what a shopper gets on paper, or in a "Save as PDF" file, when
they print the order overview or the confirmation page as a receipt.

Printing is a separate rendering mode: the browser applies `@media print`
rules, drops background colours and lays the page out on fixed-size sheets.
A page can look right on screen and still print without its totals, cut off
at the paper's edge, or spread over extra sheets of buttons nobody can click.

* Every browser: with print media emulated, the order lines, payment and
  shipping details and the totals are still rendered, with the same amounts
  as on screen, and nothing runs past the printable width of an A4 sheet.
* Chromium only (the one engine Playwright can print to PDF): the PDF really
  contains the products and the total, on the first sheet.

The store has no print stylesheet at all, so buttons, the menu and the cart
icon are printed too and push the overview onto a second sheet. Both are
recorded as strict xfails, so the build turns red once the store fixes them."""

import io
import re

import pytest
from playwright.sync_api import Page, expect
from pypdf import PdfReader

from a11y.display import horizontal_overflow
from pages import CartPage, CheckoutPage, InventoryPage

PRODUCTS = ["Sauce Labs Onesie", "Sauce Labs Bike Light"]

# A4 at 96 CSS px per inch is 794 x 1123 px. Browsers print with roughly 1 cm
# margins by default, which leaves about 718 px of printable width.
A4_PRINTABLE_WIDTH = 718
A4_PRINTABLE_HEIGHT = 1047
PDF_OPTIONS = {"format": "A4", "margin": {"top": "1cm", "right": "1cm", "bottom": "1cm", "left": "1cm"}}


def print_to_pdf(page: Page) -> list[str]:
    """Print the page to an A4 PDF and return the extracted text of each sheet."""
    reader = PdfReader(io.BytesIO(page.pdf(**PDF_OPTIONS)))
    return [sheet.extract_text() for sheet in reader.pages]


def skip_unless_chromium(browser_name: str):
    if browser_name != "chromium":
        pytest.skip("Playwright can only print to PDF in Chromium")


@pytest.fixture
def overview(inventory: InventoryPage) -> CheckoutPage:
    """Two products in the cart, on the checkout overview (step two)."""
    for product in PRODUCTS:
        inventory.add_to_cart(product)
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    checkout = CheckoutPage(inventory.page)
    checkout.fill_info("Grace", "Hopper", "V6B 1A1")
    expect(checkout.total).to_be_visible()
    return checkout


def test_printed_overview_keeps_order_lines_and_totals(overview: CheckoutPage):
    on_screen = overview.amounts()

    overview.page.emulate_media(media="print")

    expect(overview.items).to_have_count(len(PRODUCTS))
    for product in PRODUCTS:
        expect(overview.items.filter(has_text=product)).to_be_visible()
    expect(overview.page.get_by_text("Payment Information")).to_be_visible()
    expect(overview.page.get_by_text("Shipping Information")).to_be_visible()
    for label in (overview.subtotal, overview.tax, overview.total):
        expect(label).to_be_visible()
    assert overview.amounts() == on_screen, "printed totals differ from the ones on screen"


def test_printed_overview_fits_a4_width(overview: CheckoutPage):
    page = overview.page
    page.set_viewport_size({"width": A4_PRINTABLE_WIDTH, "height": A4_PRINTABLE_HEIGHT})
    page.emulate_media(media="print")

    assert horizontal_overflow(page) == 0, "the printed overview is wider than an A4 sheet"
    for label in (overview.subtotal, overview.tax, overview.total):
        box = label.bounding_box()
        assert box and box["x"] + box["width"] <= A4_PRINTABLE_WIDTH, (
            f"{label} is cut off at the paper's edge"
        )


def test_pdf_receipt_has_products_and_total_on_first_sheet(overview: CheckoutPage, browser_name: str):
    skip_unless_chromium(browser_name)
    total = overview.total.inner_text()

    first_sheet = print_to_pdf(overview.page)[0]

    for product in PRODUCTS:
        assert product in first_sheet, f"{product} is missing from the printed receipt"
    assert total in first_sheet, f"'{total}' is missing from the first printed sheet"


def test_printed_confirmation_shows_thank_you(overview: CheckoutPage):
    overview.finish()
    expect(overview.page).to_have_url(re.compile(r"/checkout-complete\.html$"))

    overview.page.emulate_media(media="print")

    expect(overview.complete_header).to_have_text("Thank you for your order!")
    expect(overview.complete_header).to_be_visible()


@pytest.mark.xfail(
    reason="Known defect: no print stylesheet, so Finish/Cancel, the menu button and the cart "
    "icon are printed on the receipt",
    strict=True,
)
def test_interactive_controls_are_hidden_when_printed(overview: CheckoutPage):
    overview.page.emulate_media(media="print")

    for control in (
        overview.finish_button,
        overview.cancel_button,
        overview.page.locator("#react-burger-menu-btn"),
        overview.page.locator(".shopping_cart_link"),
    ):
        expect(control).to_be_hidden(timeout=1_000)


@pytest.mark.xfail(
    reason="Known defect: the printed controls and footer spill a two-item overview onto a second A4 sheet",
    strict=True,
)
def test_small_order_prints_on_one_sheet(overview: CheckoutPage, browser_name: str):
    skip_unless_chromium(browser_name)
    sheets = print_to_pdf(overview.page)
    assert len(sheets) == 1, f"a {len(PRODUCTS)}-item overview printed on {len(sheets)} sheets"
