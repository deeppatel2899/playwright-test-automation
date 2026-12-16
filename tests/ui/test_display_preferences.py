"""Display preference tests: the store for low-vision and motion-sensitive users.

People adapt how pages look rather than how they are operated: they zoom in,
override text spacing with a browser extension, switch Windows to a
high-contrast theme, or ask the OS for less motion. Each one is a WCAG
requirement that axe-core cannot check, because it depends on how the page
reacts to the change:

* Reflow (SC 1.4.10): at 320 CSS px wide, which is a 1280px window zoomed to
  400%, no page may scroll sideways or cut text off;
* Text spacing (SC 1.4.12): wider line, letter, word and paragraph spacing
  must not clip any text;
* High contrast (SC 1.4.11): with forced colours on, the header's menu and
  cart icons must keep 3:1 contrast against the background, measured from
  pixels since both are images;
* Reduced motion (SC 2.3.3): with `prefers-reduced-motion: reduce`, the menu
  must still work and should open without its slide animation.

Three gaps are strict `xfail`s: both header icons almost vanish in a dark
high-contrast theme, Firefox removes the cart icon in any high-contrast theme
because it is a CSS background image, and the side menu still slides in for
half a second when the user has asked for reduced motion.

Forced-colours tests skip in a browser that cannot emulate them."""

import re

import pytest
from playwright.sync_api import Page, expect

import config
from a11y.display import (
    apply_text_spacing,
    clipped_text,
    horizontal_overflow,
    icon_contrast,
    transition_seconds,
)
from pages import InventoryPage, LoginPage

BACKPACK = "Sauce Labs Backpack"

# 1280 CSS px at 400% zoom. The height matters less for vertical-scrolling
# pages; 256 is the same 400% zoom of a 1024px-high window.
ZOOMED_VIEWPORT = {"width": 320, "height": 256}

# SC 1.4.11 (Non-text Contrast, AA): UI icons need 3:1 against their background.
MIN_ICON_CONTRAST = 3.0

LOGGED_IN_PATHS = [
    "/inventory.html",
    "/inventory-item.html?id=4",
    "/cart.html",
    "/checkout-step-one.html",
    "/checkout-step-two.html",
]

HEADER_ICONS = {"menu": '[data-test="open-menu"]', "cart": ".shopping_cart_link"}


@pytest.fixture
def shopper(inventory: InventoryPage) -> InventoryPage:
    """A logged-in standard user with one item in the cart, so the cart and
    checkout pages have content to lay out."""
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")
    return inventory


def open_path(page: Page, path: str):
    page.goto(config.UI_BASE_URL + path)
    expect(page).to_have_url(re.compile(re.escape(path) + "$"))
    expect(page.locator(".app_logo")).to_be_visible()


def test_login_page_reflows_at_400_percent_zoom(page: Page):
    page.set_viewport_size(ZOOMED_VIEWPORT)
    login_page = LoginPage(page).open()

    assert horizontal_overflow(page) == 0
    assert clipped_text(page) == []
    # Still usable, not just narrow: the form works at this size.
    login_page.login(config.STANDARD_USER, config.UI_PASSWORD)
    expect(InventoryPage(page).title).to_have_text("Products")


@pytest.mark.parametrize("path", LOGGED_IN_PATHS)
def test_logged_in_pages_reflow_at_400_percent_zoom(shopper: InventoryPage, path):
    page = shopper.page
    page.set_viewport_size(ZOOMED_VIEWPORT)
    open_path(page, path)

    assert horizontal_overflow(page) == 0, f"{path} scrolls sideways at 320px"
    assert clipped_text(page) == [], f"{path} cuts text off at 320px"


@pytest.mark.parametrize("path", LOGGED_IN_PATHS)
def test_text_spacing_override_does_not_clip_text(shopper: InventoryPage, path):
    page = shopper.page
    open_path(page, path)
    apply_text_spacing(page)

    assert clipped_text(page) == [], f"{path} cuts text off with WCAG 1.4.12 text spacing"


def test_clipped_text_check_catches_truncated_names(inventory: InventoryPage):
    """Proves the check above can fail: squeeze product names into 40px with
    an ellipsis, which is how a real truncation bug looks."""
    inventory.page.add_style_tag(
        content=".inventory_item_name { width: 40px; overflow: hidden; white-space: nowrap; "
        "text-overflow: ellipsis; }"
    )

    clipped = clipped_text(inventory.page)

    assert len(clipped) == inventory.items.count()
    assert any(BACKPACK in entry for entry in clipped)


def emulate_forced_colors(page: Page, color_scheme: str):
    page.emulate_media(forced_colors="active", color_scheme=color_scheme)
    if not page.evaluate("() => matchMedia('(forced-colors: active)').matches"):
        pytest.skip("this browser cannot emulate forced colours")


@pytest.mark.parametrize("icon", HEADER_ICONS)
def test_header_icons_are_visible_without_forced_colors(inventory: InventoryPage, icon):
    """The baseline the high-contrast checks are compared with."""
    assert icon_contrast(inventory.page.locator(HEADER_ICONS[icon])) >= MIN_ICON_CONTRAST


@pytest.mark.parametrize("icon", HEADER_ICONS)
def test_header_icons_are_visible_in_light_high_contrast(
    inventory: InventoryPage, icon, browser_name, request
):
    if icon == "cart" and browser_name == "firefox":
        request.applymarker(
            pytest.mark.xfail(
                reason="Known defect: the cart icon is a CSS background image, which Firefox "
                "removes in forced-colours mode, so the cart link shows nothing at all",
                strict=True,
            )
        )
    emulate_forced_colors(inventory.page, "light")

    assert icon_contrast(inventory.page.locator(HEADER_ICONS[icon])) >= MIN_ICON_CONTRAST


@pytest.mark.parametrize("icon", HEADER_ICONS)
@pytest.mark.xfail(
    reason="Known defect: the menu and cart icons are dark images that keep their colours "
    "when a dark high-contrast theme turns the header black, leaving about 1.3:1 contrast",
    strict=True,
)
def test_header_icons_are_visible_in_dark_high_contrast(inventory: InventoryPage, icon):
    emulate_forced_colors(inventory.page, "dark")
    # The theme really is dark, so a low ratio below is the icon's fault.
    assert inventory.page.evaluate("() => getComputedStyle(document.body).backgroundColor") == "rgb(0, 0, 0)"

    assert icon_contrast(inventory.page.locator(HEADER_ICONS[icon])) >= MIN_ICON_CONTRAST


def test_menu_works_with_reduced_motion(inventory: InventoryPage):
    page = inventory.page
    page.emulate_media(reduced_motion="reduce")
    assert page.evaluate("() => matchMedia('(prefers-reduced-motion: reduce)').matches")

    inventory.menu.open_button.click()
    expect(inventory.menu.logout_link).to_be_visible()
    page.locator("#react-burger-cross-btn").click()
    expect(inventory.menu.logout_link).to_be_hidden()

    inventory.menu.logout()
    expect(page.locator('[data-test="login-button"]')).to_be_visible()


def test_menu_slides_in_by_default(inventory: InventoryPage):
    """Without a motion preference the slide animation is expected; this pins
    down which element animates, for the reduced-motion check below."""
    assert transition_seconds(inventory.page.locator(".bm-menu-wrap")) > 0


@pytest.mark.xfail(
    reason="Known defect: the side menu keeps its 0.5s slide transition when the user "
    "asks for reduced motion, because the store has no prefers-reduced-motion styles",
    strict=True,
)
def test_menu_does_not_animate_with_reduced_motion(inventory: InventoryPage):
    inventory.page.emulate_media(reduced_motion="reduce")

    assert transition_seconds(inventory.page.locator(".bm-menu-wrap")) == 0
