"""Form input tests: how the login and checkout forms cope with the ways real
people fill them in, not just with Playwright typing one key at a time.

* Autofill. Browsers and password managers set a field's value in one go and
  fire `input`/`change`, with no key presses. React-style controlled inputs
  that only update state on key events silently drop those values.
* Paste. Blocking paste on password fields stops password managers and breaks
  WCAG 2.2 SC 3.3.8 (Accessible Authentication).
* Input purpose. `autocomplete` tokens let browsers fill the right data and are
  required by WCAG 2.1 SC 1.3.5 (Identify Input Purpose).
* Validation. After a rejected submit the shopper's input stays put, and a
  required field cannot be satisfied with spaces alone.

The checks that fail today are recorded as strict xfails, so the build turns
red when the store fixes them and the marker can be removed."""

import re

import pytest
from playwright.sync_api import Locator, Page, expect

import config
from pages import CartPage, CheckoutPage, InventoryPage, LoginPage

# Mimics how a browser autofills: the native value setter (which bypasses any
# framework wrapper around `value`), then the events autofill dispatches.
AUTOFILL_JS = """(el, value) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
}"""

# Returns false if any handler called preventDefault(), i.e. the paste was blocked.
PASTE_ALLOWED_JS = """el => el.dispatchEvent(
    new ClipboardEvent("paste", { bubbles: true, cancelable: true })
)"""


def autofill(field: Locator, value: str):
    field.evaluate(AUTOFILL_JS, value)


@pytest.fixture
def checkout(inventory: InventoryPage) -> CheckoutPage:
    """One product in the cart, on step one of checkout."""
    inventory.add_to_cart("Sauce Labs Onesie")
    inventory.go_to_cart()
    CartPage(inventory.page).checkout()
    return CheckoutPage(inventory.page)


def test_autofilled_credentials_log_in(login_page: LoginPage):
    autofill(login_page.username, config.STANDARD_USER)
    autofill(login_page.password, config.UI_PASSWORD)
    login_page.login_button.click()

    expect(login_page.page).to_have_url(re.compile(r"/inventory\.html$"))


def test_autofilled_address_completes_checkout(checkout: CheckoutPage):
    autofill(checkout.first_name, "Grace")
    autofill(checkout.last_name, "Hopper")
    autofill(checkout.postal_code, "V6B 1A1")
    checkout.continue_button.click()

    expect(checkout.page).to_have_url(re.compile(r"/checkout-step-two\.html$"))
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")


@pytest.mark.parametrize("field", ["username", "password"])
def test_login_fields_allow_paste(login_page: LoginPage, field: str):
    assert getattr(login_page, field).evaluate(PASTE_ALLOWED_JS), f"pasting into {field} is blocked"


def test_password_is_masked(login_page: LoginPage):
    expect(login_page.password).to_have_attribute("type", "password")


def test_checkout_keeps_entered_values_after_a_validation_error(checkout: CheckoutPage):
    checkout.fill_info("Grace", "Hopper", "")

    expect(checkout.error).to_contain_text("Postal Code is required")
    expect(checkout.first_name).to_have_value("Grace")
    expect(checkout.last_name).to_have_value("Hopper")


def test_failed_login_keeps_the_username(login_page: LoginPage):
    login_page.login(config.STANDARD_USER, "not-the-password")

    expect(login_page.error).to_contain_text("do not match")
    expect(login_page.username).to_have_value(config.STANDARD_USER)


@pytest.mark.xfail(
    reason="Known defect: login and checkout inputs have no autocomplete tokens "
    "(WCAG 1.3.5 Identify Input Purpose), so browsers cannot reliably autofill them",
    strict=True,
)
@pytest.mark.parametrize(
    "form, field, token",
    [
        ("login", "username", "username"),
        ("login", "password", "current-password"),
        ("checkout", "first_name", "given-name"),
        ("checkout", "last_name", "family-name"),
        ("checkout", "postal_code", "postal-code"),
    ],
)
def test_inputs_declare_their_purpose(request, page: Page, form: str, field: str, token: str):
    page_object = request.getfixturevalue("login_page" if form == "login" else "checkout")
    expect(getattr(page_object, field)).to_have_attribute("autocomplete", token)


@pytest.mark.xfail(
    reason="Known defect: a required checkout field filled with only spaces passes validation",
    strict=True,
)
@pytest.mark.parametrize("blank", ["first", "last", "postal"])
def test_whitespace_only_fields_are_rejected(checkout: CheckoutPage, blank: str):
    values = {"first": "Grace", "last": "Hopper", "postal": "V6B 1A1"}
    values[blank] = "   "
    checkout.fill_info(values["first"], values["last"], values["postal"])

    expect(checkout.page).to_have_url(re.compile(r"/checkout-step-one\.html$"))
    expect(checkout.error).to_be_visible()


@pytest.mark.xfail(
    reason="Known defect: a username with a trailing space, common when pasting or autofilling, "
    "is rejected instead of being trimmed",
    strict=True,
)
def test_username_with_surrounding_whitespace_is_trimmed(login_page: LoginPage, page: Page):
    login_page.login(f" {config.STANDARD_USER} ", config.UI_PASSWORD)

    expect(page).to_have_url(re.compile(r"/inventory\.html$"))
