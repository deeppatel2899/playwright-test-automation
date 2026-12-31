"""Locale and time zone tests: the store for shoppers outside the US.

The store sells in US dollars and has no translations, so a shopper's browser
language and time zone should change nothing about what they are charged or
how the catalog is ordered. That is easy to break without noticing: a price
formatted with `toLocaleString()` turns `$29.99` into `29,99 $` for a German
browser, a sort that uses `localeCompare` or `toLocaleLowerCase` reorders
names under Turkish casing rules, and a date taken in UTC instead of local
time shows the wrong year to anyone across the date line.

Each test opens a fresh browser context with a different `locale` and
`timezone_id`, which sets `navigator.language`, the `Accept-Language` header
and the `Intl` defaults exactly as a real visitor's browser would:

* prices, sort orders and checkout totals must match an en-US shopper's,
  byte for byte, in German, Turkish, Arabic, Hindi and Japanese browsers;
* checkout must accept customer details written in other scripts, and
  postal codes that are not five US digits;
* the footer's copyright year is rendered from the visitor's clock, so with
  the clock pinned to the last hours of the year it must show the year the
  shopper is actually in, on both sides of the date line."""

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

BASELINE = ("en-US", "America/Vancouver")

# Chosen for what tends to break: decimal commas (de-DE), dotted/dotless i
# casing (tr-TR), right-to-left text and Arabic-Indic digits (ar-EG), lakh
# digit grouping (hi-IN), and a non-Latin script with full-width forms (ja-JP).
LOCALES = [
    ("de-DE", "Europe/Berlin"),
    ("tr-TR", "Europe/Istanbul"),
    ("ar-EG", "Africa/Cairo"),
    ("hi-IN", "Asia/Kolkata"),
    ("ja-JP", "Asia/Tokyo"),
]

BASKET = ["Sauce Labs Backpack", "Sauce Labs Onesie", "Sauce Labs Fleece Jacket"]

INTERNATIONAL_CUSTOMERS = {
    "accented-latin": ("Zoë", "Nguyễn-Müller", "75008"),
    "uk-postcode": ("Siân", "O'Brien", "SW1A 1AA"),
    "canadian-postcode": ("François", "Bélanger", "H2X 1Y4"),
    "japanese": ("さくら", "大塚", "〒100-0001"),
    "arabic": ("ليلى", "حداد", "11511"),
}


def upcoming_new_years_eve() -> dt.datetime:
    """11:00 UTC on the next 31 December, which is already 01:00 on 1 January in
    Kiritimati (UTC+14) and still 00:00 on 31 December in Pago Pago (UTC-11).

    The pinned instant must lie in the future: the store's session cookie
    expires a few minutes after the page's clock, and the browser drops a
    cookie whose expiry is already past in real time, so a fixed date stops
    every login once that date has gone by."""
    now = dt.datetime.now(dt.UTC)
    eve = dt.datetime(now.year, 12, 31, 11, 0, tzinfo=dt.UTC)
    return eve if eve > now else eve.replace(year=now.year + 1)


NEW_YEARS_EVE_UTC = upcoming_new_years_eve()

# Any fixed instant works for checking the zone took effect; midsummer keeps
# the offsets of zones with daylight saving distinct from their winter ones.
PROBE_INSTANT_MS = int(dt.datetime(2026, 7, 1, tzinfo=dt.UTC).timestamp() * 1000)
_EVE_YEAR = NEW_YEARS_EVE_UTC.year
DATE_LINE = [("Pacific/Kiritimati", _EVE_YEAR + 1), ("UTC", _EVE_YEAR), ("Pacific/Pago_Pago", _EVE_YEAR)]


def log_in(page: Page) -> InventoryPage:
    LoginPage(page).open().login(config.STANDARD_USER, config.UI_PASSWORD)
    inventory = InventoryPage(page)
    expect(inventory.title).to_have_text("Products")
    return inventory


def open_shopper(new_context, locale: str, timezone_id: str) -> InventoryPage:
    page = new_context(locale=locale, timezone_id=timezone_id).new_page()
    inventory = log_in(page)
    # Guard against a silently ignored option: the test would pass for the
    # wrong reason if the browser were still in its default locale. The zone
    # is compared by UTC offset, since browsers may report an alias such as
    # Asia/Calcutta for Asia/Kolkata.
    assert page.evaluate("navigator.language") == locale
    assert page.evaluate(f"new Date({PROBE_INSTANT_MS}).getTimezoneOffset()") == utc_offset_minutes(
        timezone_id
    )
    return inventory


def utc_offset_minutes(timezone_id: str) -> int:
    """The zone's offset as JavaScript's getTimezoneOffset() reports it:
    minutes behind UTC, so UTC+1 is -60."""
    probe = dt.datetime.fromtimestamp(PROBE_INSTANT_MS / 1000, ZoneInfo(timezone_id))
    return -int(probe.utcoffset().total_seconds() // 60)


def catalog_snapshot(inventory: InventoryPage) -> dict:
    """Price texts as displayed, plus the order each sort option produces."""
    snapshot = {"prices": inventory.item_prices.all_inner_texts()}
    for option in (
        InventoryPage.SORT_A_TO_Z,
        InventoryPage.SORT_Z_TO_A,
        InventoryPage.SORT_PRICE_LOW_HIGH,
        InventoryPage.SORT_PRICE_HIGH_LOW,
    ):
        inventory.sort_by(option)
        snapshot[option] = inventory.names()
    return snapshot


def checkout_summary(inventory: InventoryPage, first: str, last: str, postal: str) -> list[str]:
    for product in BASKET:
        inventory.add_to_cart(product)
    expect(inventory.cart_badge).to_have_text(str(len(BASKET)))
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    checkout = CheckoutPage(inventory.page)
    checkout.fill_info(first, last, postal)
    expect(inventory.page).to_have_url(re.compile(r"checkout-step-two\.html$"))
    return [checkout.subtotal.inner_text(), checkout.tax.inner_text(), checkout.total.inner_text()]


@pytest.fixture
def baseline_catalog(new_context) -> dict:
    return catalog_snapshot(open_shopper(new_context, *BASELINE))


@pytest.mark.parametrize(("locale", "timezone_id"), LOCALES, ids=[loc for loc, _ in LOCALES])
def test_catalog_prices_and_sorting_ignore_browser_locale(new_context, baseline_catalog, locale, timezone_id):
    snapshot = catalog_snapshot(open_shopper(new_context, locale, timezone_id))

    assert snapshot == baseline_catalog
    # Not just equal to en-US but in the store's own format: dollar sign
    # first, ASCII digits, a decimal point, no grouping or spaces.
    assert all(re.fullmatch(r"\$\d+\.\d{2}", price) for price in snapshot["prices"])


@pytest.mark.parametrize(("locale", "timezone_id"), LOCALES, ids=[loc for loc, _ in LOCALES])
def test_checkout_totals_ignore_browser_locale(new_context, locale, timezone_id):
    expected = checkout_summary(open_shopper(new_context, *BASELINE), "Ada", "Lovelace", "10001")
    actual = checkout_summary(open_shopper(new_context, locale, timezone_id), "Ada", "Lovelace", "10001")

    assert actual == expected
    subtotal, tax, total = (InventoryPage.parse_price(line) for line in actual)
    assert round(subtotal + tax, 2) == total


@pytest.mark.parametrize(
    ("first", "last", "postal"),
    INTERNATIONAL_CUSTOMERS.values(),
    ids=INTERNATIONAL_CUSTOMERS.keys(),
)
def test_checkout_accepts_international_customer_details(inventory: InventoryPage, first, last, postal):
    checkout_summary(inventory, first, last, postal)
    checkout = CheckoutPage(inventory.page)
    expect(checkout.error).to_have_count(0)

    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")


@pytest.mark.parametrize(("timezone_id", "year"), DATE_LINE, ids=[tz for tz, _ in DATE_LINE])
def test_footer_year_is_the_shoppers_local_year(new_context, timezone_id, year):
    page = new_context(timezone_id=timezone_id).new_page()
    page.clock.set_fixed_time(NEW_YEARS_EVE_UTC)
    log_in(page)

    expect(page.locator(".footer_copy")).to_contain_text(f"© {year} Sauce Labs")
