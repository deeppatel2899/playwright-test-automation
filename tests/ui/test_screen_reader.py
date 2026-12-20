"""Screen reader view: what assistive technology is told about the store.

A screen reader does not see the page, it reads the browser's accessibility
tree: roles, accessible names and states. axe-core (test_accessibility.py)
checks markup against rules, but it cannot say whether that tree tells a
coherent story. These tests compare parts of the tree against ARIA snapshots
(`to_match_aria_snapshot`) written from a user's point of view:

* forms are announced with their name and labelled fields,
* validation errors are live alerts that can be dismissed,
* the cart button speaks the number of items, and keeps it up to date,
* the side menu is out of the tree while closed, and fully there when open,
* the sort control is a named combobox whose selected option follows the choice.

Snapshots match partially: children not listed in a template are allowed, so
unrelated copy changes in the store do not break the tests. `expect` retries
until the tree matches, which also covers the store's client-side routing,
where the old page lingers for a moment after a click.

Gaps a screen reader user would hit are recorded as strict xfails, so the
build turns red once the store fixes them."""

import pytest
from playwright.sync_api import Page, expect

from pages import CartPage, InventoryPage, LoginPage

BACKPACK = "Sauce Labs Backpack"
ONESIE = "Sauce Labs Onesie"


def cart_button(page: Page):
    return page.get_by_role("banner").get_by_role("button", name="Cart", exact=False)


def test_login_form_is_named_and_labelled(login_page: LoginPage):
    expect(login_page.page.get_by_role("main")).to_match_aria_snapshot("""
        - form "Login":
          - textbox "Username"
          - textbox "Password"
          - button "Login"
    """)


def test_login_error_is_announced_as_dismissable_alert(login_page: LoginPage):
    """The error is inside the form, as an alert, so screen readers speak it
    without the user having to go looking for it."""
    page = login_page.page
    login_page.login_button.click()
    expect(page.get_by_role("form", name="Login")).to_match_aria_snapshot("""
        - form "Login":
          - textbox "Username"
          - textbox "Password"
          - alert:
            - button "Dismiss error"
            - text: "Epic sadface: Username is required"
          - button "Login"
    """)

    page.get_by_role("button", name="Dismiss error").click()
    expect(page.get_by_role("alert")).to_have_count(0)


def test_checkout_form_is_named_and_errors_are_alerts(inventory: InventoryPage):
    page = inventory.page
    inventory.add_to_cart(BACKPACK)
    inventory.go_to_cart()
    CartPage(page).checkout()

    form = page.get_by_role("form", name="Checkout information")
    expect(form).to_match_aria_snapshot("""
        - form "Checkout information":
          - textbox "First Name"
          - textbox "Last Name"
          - textbox "Zip/Postal Code"
          - button "Cancel"
          - button "Continue"
    """)

    page.get_by_role("button", name="Continue").click()
    expect(form.get_by_role("alert")).to_contain_text("Error: First Name is required")


def test_cart_button_speaks_the_item_count(inventory: InventoryPage):
    """Sighted users see a badge; screen reader users hear it in the button's
    name. The name has to change with every add and remove, not just on reload."""
    page = inventory.page
    expect(cart_button(page)).to_have_accessible_name("Cart, empty")

    inventory.add_to_cart(BACKPACK)
    inventory.add_to_cart(ONESIE)
    expect(cart_button(page)).to_have_accessible_name("Cart, 2 items")

    inventory.remove_from_cart(BACKPACK)
    inventory.remove_from_cart(ONESIE)
    expect(cart_button(page)).to_have_accessible_name("Cart, empty")


def test_side_menu_is_only_in_the_tree_while_open(inventory: InventoryPage):
    """A visually hidden menu that stays in the tree makes screen readers read
    out links nobody can see. This one must vanish when closed."""
    page = inventory.page
    navigation = page.get_by_role("navigation")
    expect(navigation).to_have_count(0)

    page.get_by_role("button", name="Open Menu").click()
    expect(navigation).to_match_aria_snapshot("""
        - navigation:
          - button "All Items"
          - link "About"
          - button "Logout"
          - button "Reset App State"
    """)

    page.get_by_role("button", name="Close Menu").click()
    expect(navigation).to_have_count(0)


def test_sort_control_exposes_options_and_selection(inventory: InventoryPage):
    page = inventory.page
    sort = page.get_by_role("combobox", name="Sort products")
    expect(sort).to_match_aria_snapshot("""
        - combobox "Sort products":
          - option "Name (A to Z)" [selected]
          - option "Name (Z to A)"
          - option "Price (low to high)"
          - option "Price (high to low)"
    """)

    inventory.sort_by(InventoryPage.SORT_PRICE_LOW_HIGH)
    expect(sort).to_match_aria_snapshot("""
        - combobox "Sort products":
          - option "Name (A to Z)" [selected=false]
          - option "Price (low to high)" [selected]
    """)


@pytest.mark.xfail(
    reason="Known defect: after a failed login the fields only turn red; they are not marked "
    "aria-invalid, so a screen reader does not say which field is wrong",
    strict=True,
)
def test_invalid_login_fields_are_flagged(login_page: LoginPage):
    login_page.login_button.click()
    expect(login_page.page.get_by_role("alert")).to_be_visible()
    expect(login_page.page.get_by_role("textbox", name="Username")).to_have_attribute("aria-invalid", "true")


@pytest.mark.xfail(
    reason="Known defect: each product's image and title are two separate controls with the same "
    "name, so a screen reader announces every product twice",
    strict=True,
)
def test_each_product_is_announced_once(inventory: InventoryPage):
    card = inventory.card(BACKPACK)
    expect(card.get_by_role("button", name=f"View details for {BACKPACK}")).to_have_count(1)


@pytest.mark.xfail(
    reason="Known defect: the menu button's icon is exposed as an image named 'Open Menu', "
    "so the control is read out twice instead of being marked decorative",
    strict=True,
)
def test_menu_icon_is_decorative(inventory: InventoryPage):
    expect(inventory.page.get_by_role("banner").get_by_role("img", name="Open Menu")).to_have_count(0)


@pytest.mark.xfail(
    reason="Known defect: the cart shows QTY / Description column headers but has no list or "
    "table semantics, so a screen reader cannot tell how many items there are or move between them",
    strict=True,
)
def test_cart_items_are_a_list_or_table(inventory: InventoryPage):
    inventory.add_to_cart(BACKPACK)
    inventory.add_to_cart(ONESIE)
    inventory.go_to_cart()
    cart = CartPage(inventory.page)
    expect(cart.items).to_have_count(2)
    main = inventory.page.get_by_role("main")
    expect(main.get_by_role("list").or_(main.get_by_role("table"))).to_have_count(1)
