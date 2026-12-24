"""Page metadata tests: the parts of each page that live in `<head>` and in the
files next to it, rather than in what a shopper sees.

Browsers, screen readers, search engines and the "Install app" prompt all read
this metadata, and nothing in a click-through test would notice if it broke: a
missing `lang` makes screen readers guess the pronunciation, a missing viewport
tag gives phones a zoomed-out desktop layout, and a manifest icon that 404s
silently blocks installation.

* What holds: every page declares its language, UTF-8 and a mobile viewport;
  the favicon and touch icon are real images; the web app manifest parses, its
  start URL opens the store and every icon matches the size it declares; and
  the demo store asks search engines not to index it without hiding that
  request from them in robots.txt.
* Known defects, recorded as strict xfails so a fix turns the build red: every
  page has the same `<title>` (WCAG 2.4.2 asks for titles that describe the
  page), the `theme-color` in the HTML disagrees with the manifest's, and
  valid deep links such as `/cart.html` answer HTTP 404 before a script
  redirects to the app (the GitHub Pages single-page-app workaround), so
  uptime monitors and link checkers see every page except the login as broken.

The site's own files are fetched with the browser context's request client, so
they are checked exactly as the browser would load them, cookies included."""

import io
import json
from urllib.parse import urljoin, urlparse

import pytest
from PIL import Image
from playwright.sync_api import Page

import config
from pages import InventoryPage

# Every route a logged-in shopper can open directly, with an empty cart.
ROUTES = {
    "inventory": "/inventory.html",
    "product": "/inventory-item.html?id=4",
    "cart": "/cart.html",
    "checkout-info": "/checkout-step-one.html",
}

HEAD_METADATA = """() => ({
    lang: document.documentElement.lang,
    charset: document.characterSet,
    viewport: document.querySelector('meta[name="viewport"]')?.content ?? null,
    description: document.querySelector('meta[name="description"]')?.content ?? null,
    robots: document.querySelector('meta[name="robots"]')?.content ?? null,
    themeColor: document.querySelector('meta[name="theme-color"]')?.content ?? null,
    icon: document.querySelector('link[rel="icon"]')?.href ?? null,
    touchIcon: document.querySelector('link[rel="apple-touch-icon"]')?.href ?? null,
    manifest: document.querySelector('link[rel="manifest"]')?.href ?? null,
})"""


def head_metadata(page: Page) -> dict:
    return page.evaluate(HEAD_METADATA)


def fetch_image(page: Page, url: str) -> Image.Image:
    """Download an image the page links to and decode it, failing on anything
    that is not a real image (an HTML error page served with status 200, say)."""
    response = page.context.request.get(url)
    assert response.status == 200, f"{url} answered {response.status}"
    content_type = response.headers.get("content-type", "")
    assert content_type.startswith("image/"), f"{url} is served as {content_type!r}"
    image = Image.open(io.BytesIO(response.body()))
    image.load()
    return image


@pytest.fixture
def manifest(inventory: InventoryPage) -> tuple[str, dict]:
    """The manifest the page links to: its absolute URL and parsed contents."""
    url = head_metadata(inventory.page)["manifest"]
    assert url, "the page links no web app manifest"
    response = inventory.page.context.request.get(url)
    assert response.status == 200, f"{url} answered {response.status}"
    return url, json.loads(response.text())


# --- metadata the store gets right -----------------------------------------


@pytest.mark.parametrize("path", ROUTES.values(), ids=ROUTES.keys())
def test_every_page_declares_language_charset_and_viewport(inventory: InventoryPage, path):
    inventory.page.goto(config.UI_BASE_URL + path)

    meta = head_metadata(inventory.page)

    assert meta["lang"] == "en", "screen readers need the page language to pick a voice"
    assert meta["charset"] == "UTF-8"
    assert meta["viewport"] and "width=device-width" in meta["viewport"], meta["viewport"]
    assert meta["description"], "the page has no meta description"


def test_favicon_and_touch_icon_are_real_images(inventory: InventoryPage):
    meta = head_metadata(inventory.page)
    assert meta["icon"] and meta["touchIcon"], meta

    fetch_image(inventory.page, meta["icon"])
    touch_icon = fetch_image(inventory.page, meta["touchIcon"])

    # iOS scales the touch icon to 180 px; a smaller one shows up blurry.
    width, height = touch_icon.size
    assert width == height >= 180, f"touch icon is {width}x{height}"


def test_manifest_has_the_fields_an_install_prompt_needs(inventory: InventoryPage, manifest):
    url, data = manifest
    origin = urlparse(config.UI_BASE_URL).netloc

    assert data.get("name") and data.get("short_name"), data
    # Home screens truncate longer names under the icon.
    assert len(data["short_name"]) <= 12, data["short_name"]

    start_url = urljoin(url, data["start_url"])
    scope = urljoin(url, data.get("scope", "/"))
    assert urlparse(start_url).netloc == origin, f"start_url leaves the site: {start_url}"
    assert start_url.startswith(scope), f"start_url {start_url} is outside the scope {scope}"
    response = inventory.page.context.request.get(start_url)
    assert response.status == 200, f"start_url {start_url} answered {response.status}"


def test_every_manifest_icon_matches_its_declared_size_and_type(inventory: InventoryPage, manifest):
    url, data = manifest
    icons = data.get("icons", [])
    declared = set()

    for icon in icons:
        image = fetch_image(inventory.page, urljoin(url, icon["src"]))
        width, height = (int(n) for n in icon["sizes"].split("x"))
        assert image.size == (width, height), f"{icon['src']} is {image.size}, declared {icon['sizes']}"
        assert Image.MIME[image.format] == icon["type"], f"{icon['src']} is {image.format}"
        declared.add(width)

    # Chromium's install criteria ask for at least a 192 px and a 512 px icon.
    assert {192, 512} <= declared, f"declared icon sizes: {sorted(declared)}"


def test_store_asks_not_to_be_indexed_and_lets_crawlers_see_that(inventory: InventoryPage):
    """A demo store should stay out of search results. `noindex` only works if
    crawlers may fetch the page: a robots.txt `Disallow: /` would stop them
    from ever reading it, and the URL could still be listed from links."""
    assert "noindex" in (head_metadata(inventory.page)["robots"] or "")

    robots = inventory.page.context.request.get(config.UI_BASE_URL + "/robots.txt")
    assert robots.status == 200
    rules = [line.split("#")[0].strip().lower() for line in robots.text().splitlines()]
    assert "disallow: /" not in rules, "robots.txt hides the noindex directive from crawlers"


# --- known defects -----------------------------------------------------------


@pytest.mark.xfail(
    reason="Known defect: every page is titled 'Swag Labs', so tabs, history and screen "
    "readers cannot tell the catalog, a product, the cart and checkout apart (WCAG 2.4.2)",
    strict=True,
)
def test_each_page_has_its_own_title(inventory: InventoryPage):
    page = inventory.page
    titles = {"login": None}
    for name, path in ROUTES.items():
        page.goto(config.UI_BASE_URL + path)
        titles[name] = page.title()
    page.context.clear_cookies()
    page.goto(config.UI_BASE_URL + "/")
    titles["login"] = page.title()

    assert all(titles.values()), titles
    assert len(set(titles.values())) == len(titles), f"titles repeat: {titles}"


@pytest.mark.xfail(
    reason="Known defect: the HTML sets theme-color #ffffff but the manifest sets #eefcf6, "
    "so the browser toolbar changes colour once the store is installed",
    strict=True,
)
def test_theme_color_matches_the_manifest(inventory: InventoryPage, manifest):
    _, data = manifest

    page_color = head_metadata(inventory.page)["themeColor"]

    assert (page_color or "").lower() == data.get("theme_color", "").lower()


@pytest.mark.xfail(
    reason="Known defect: deep links answer HTTP 404 with a redirect script (the GitHub Pages "
    "single-page-app workaround), so monitors and link checkers report working pages as broken",
    strict=True,
)
@pytest.mark.parametrize("path", ROUTES.values(), ids=ROUTES.keys())
def test_valid_deep_links_answer_200(inventory: InventoryPage, path):
    """The counterpart of test_url_tampering's real-404 check for mistyped
    paths: a page the store does have must not report itself as missing."""
    response = inventory.page.context.request.get(config.UI_BASE_URL + path)

    assert response.status == 200, f"{path} answered {response.status}"
