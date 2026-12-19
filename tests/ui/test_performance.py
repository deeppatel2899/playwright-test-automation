"""Web performance budgets, read from the browser's own Performance APIs.

Instead of timing clicks from the test runner (which mostly measures the
runner), these tests ask the page what it recorded: Navigation Timing for the
document, Resource Timing for every asset, and PerformanceObserver for Core Web
Vitals (Largest Contentful Paint and Cumulative Layout Shift).

Budgets are deliberately looser than the numbers measured on a fast machine
(login page DOMContentLoaded ~0.5 s, LCP ~0.6 s, CLS ~0.002, ~177 KB of
compressed JavaScript) so shared CI runners stay green, while a real regression
such as an uncompressed bundle, a doubled payload or a layout jump still fails.
"""

import pytest
from playwright.sync_api import Page, expect

import config
from network import is_first_party
from pages import InventoryPage, LoginPage

# Collects Web Vitals from the first paint on. Buffered observers also replay
# entries recorded before the script ran. Layout-shift entries are Chromium-only.
VITALS_OBSERVER = """
window.__vitals = { cls: null, lcp: null };
try {
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      if (!entry.hadRecentInput) window.__vitals.cls = (window.__vitals.cls || 0) + entry.value;
    }
  }).observe({ type: 'layout-shift', buffered: true });
  window.__vitals.cls = window.__vitals.cls || 0;
} catch (e) { /* not supported in this browser */ }
try {
  new PerformanceObserver((list) => {
    const entries = list.getEntries();
    window.__vitals.lcp = entries[entries.length - 1].startTime;
  }).observe({ type: 'largest-contentful-paint', buffered: true });
} catch (e) { /* not supported in this browser */ }
"""

NAVIGATION_BUDGET_MS = {"responseStart": 1_500, "domContentLoadedEventEnd": 3_000, "loadEventEnd": 5_000}
LCP_BUDGET_MS = 2_500  # web.dev's threshold for a "good" LCP
CLS_BUDGET = 0.1  # web.dev's threshold for "good" layout stability
FIRST_PARTY_JS_BUDGET_BYTES = 300_000  # compressed, over the wire


def resources(page: Page) -> list[dict]:
    return page.evaluate(
        """() => performance.getEntriesByType('resource').map((r) => ({
            name: r.name, type: r.initiatorType, transfer: r.transferSize,
            encoded: r.encodedBodySize, decoded: r.decodedBodySize }))"""
    )


def first_party(entries: list[dict], *types: str) -> list[dict]:
    return [r for r in entries if r["name"].startswith(config.UI_BASE_URL) and r["type"] in types]


@pytest.fixture
def observed_login(page: Page) -> LoginPage:
    """The login page, opened with the Web Vitals observer installed before any script runs."""
    page.add_init_script(VITALS_OBSERVER)
    return LoginPage(page).open()


@pytest.fixture
def observed_inventory(observed_login: LoginPage) -> InventoryPage:
    """Logged in through the observed page, with every product image finished loading."""
    observed_login.login(config.STANDARD_USER, config.UI_PASSWORD)
    inventory = InventoryPage(observed_login.page)
    expect(inventory.items).to_have_count(6)
    inventory.page.wait_for_function(
        "() => [...document.querySelectorAll('img.inventory_item_img')].every((i) => i.complete)"
    )
    return inventory


def test_login_page_navigation_within_budget(observed_login):
    timing = observed_login.page.evaluate("() => performance.getEntriesByType('navigation')[0].toJSON()")
    over = {
        milestone: round(timing[milestone])
        for milestone, budget in NAVIGATION_BUDGET_MS.items()
        if timing[milestone] > budget
    }
    assert not over, f"navigation milestones over budget {NAVIGATION_BUDGET_MS}: {over}"


def test_login_page_largest_contentful_paint_within_budget(observed_login):
    page = observed_login.page
    # LCP is only final once the page has painted; it stops updating at the first input.
    page.wait_for_function("() => window.__vitals.lcp !== null", timeout=10_000)
    lcp = page.evaluate("window.__vitals.lcp")
    assert lcp <= LCP_BUDGET_MS, f"LCP {lcp:.0f} ms exceeds the {LCP_BUDGET_MS} ms budget"


def test_products_page_layout_is_stable(observed_inventory, browser_name):
    if browser_name != "chromium":
        pytest.skip("the Layout Instability API is only implemented in Chromium")
    cls = observed_inventory.page.evaluate("window.__vitals.cls")
    assert cls <= CLS_BUDGET, f"cumulative layout shift {cls:.3f} exceeds {CLS_BUDGET}"


def test_first_party_javascript_within_weight_budget(observed_inventory):
    scripts = first_party(resources(observed_inventory.page), "script")
    assert scripts, "expected the app bundle to show up in Resource Timing"
    total = sum(r["transfer"] for r in scripts)
    assert total <= FIRST_PARTY_JS_BUDGET_BYTES, (
        f"{total:,} bytes of JavaScript over the wire, budget {FIRST_PARTY_JS_BUDGET_BYTES:,}: "
        + ", ".join(f"{r['name']} ({r['transfer']:,})" for r in scripts)
    )


def test_text_assets_are_served_compressed(observed_inventory):
    """Scripts and stylesheets should arrive gzip/brotli encoded: at least 2x smaller than decoded."""
    text_assets = first_party(resources(observed_inventory.page), "script", "link", "css")
    assert text_assets, "expected first-party scripts and stylesheets in Resource Timing"
    uncompressed = [r["name"] for r in text_assets if r["encoded"] * 2 > r["decoded"]]
    assert not uncompressed, f"served without effective compression: {uncompressed}"


@pytest.fixture
def completed_downloads(page: Page) -> list[str]:
    """URLs of first-party scripts, stylesheets and images whose download finished.

    Counted from network events rather than Resource Timing: when React
    re-renders the product list, Firefox cancels the first request for some
    images and records it in Resource Timing with a non-zero transfer size, next
    to the real download. Playwright reports that cancelled request as failed,
    so only downloads that actually completed reach this list.

    Under load Firefox can also re-issue an image it already has in memory: it
    finishes with status 200 but `requestStart` of -1, because nothing was sent
    over the network. Those requests are skipped, since they are not a second
    download."""
    urls: list[str] = []

    def record(request):
        if not is_first_party(request.url) or request.resource_type not in {"script", "stylesheet", "image"}:
            return
        if request.timing["requestStart"] < 0:
            return
        urls.append(request.url)

    page.on("requestfinished", record)
    return urls


# completed_downloads is listed first so it is listening before the login page opens.
def test_no_asset_is_downloaded_twice(completed_downloads, observed_inventory):
    assert completed_downloads, "expected first-party assets to be downloaded"
    duplicates = sorted({url for url in completed_downloads if completed_downloads.count(url) > 1})
    assert not duplicates, f"fetched more than once during login: {duplicates}"


@pytest.mark.xfail(
    strict=True,
    reason="Known defect: product thumbnails are 640px-wide files shown at ~160px, "
    "over 4x the pixels needed even on a 2x (retina) screen",
)
def test_product_images_are_not_oversized(observed_inventory):
    images = observed_inventory.page.evaluate(
        """() => [...document.querySelectorAll('img.inventory_item_img')].map((i) => ({
            src: i.currentSrc.split('/').pop(), natural: i.naturalWidth, shown: i.clientWidth }))"""
    )
    assert images, "expected product thumbnails on the products page"
    # Allow 2x the displayed width so the images still look sharp on retina screens.
    oversized = [
        f"{i['src']} ({i['natural']}px file, {i['shown']}px shown)"
        for i in images
        if i["natural"] > 2 * i["shown"]
    ]
    assert not oversized, f"images larger than any screen needs: {oversized}"
