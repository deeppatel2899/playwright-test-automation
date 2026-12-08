"""Search filter tests: GET /booking narrowed by name and by stay dates.

The API documents four optional filters on the booking list: `firstname`,
`lastname`, and `checkin` / `checkout`, each of which should "return bookings
that have a checkin (checkout) date greater than or equal to the set date".

Restful Booker is a shared public API holding thousands of other people's
bookings, so every test searches inside a guest name unique to this module.
Two bookings are created once for the module, a few years ahead so nobody's
real data overlaps them:

    early: checkin 2031-03-01, checkout 2031-03-05
    late:  checkin 2031-03-10, checkout 2031-03-15

What the API gets right is asserted directly. Where the filters disagree with
their own documentation, a strict xfail asserts the documented behaviour and
the reason string records what the API does instead:

* `checkin` is exclusive: a booking that checks in ON the given date is missing.
* `checkout` is reversed: it returns checkouts on or BEFORE the date, not after.
* A date that is not CCYY-MM-DD crashes the server (500) instead of a 400."""

import uuid

import pytest

import config
from api import BookingClient

EARLY = {"checkin": "2031-03-01", "checkout": "2031-03-05"}
LATE = {"checkin": "2031-03-10", "checkout": "2031-03-15"}


@pytest.fixture(scope="module")
def guest() -> str:
    """A unique guest name, used to scope every search to this module's bookings."""
    return f"Search{uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="module")
def stays(api_request, guest: str):
    """Create the early and late bookings once, and delete them after the module."""
    client = BookingClient(api_request)
    client.login(config.API_USERNAME, config.API_PASSWORD)
    ids = {}
    for name, dates in (("early", EARLY), ("late", LATE)):
        payload = {
            "firstname": guest,
            "lastname": name.capitalize(),
            "totalprice": 300,
            "depositpaid": True,
            "bookingdates": dates,
        }
        response = client.create_booking(payload)
        assert response.ok, response.text()
        ids[name] = response.json()["bookingid"]
    yield ids
    for booking_id in ids.values():
        client.delete_booking(booking_id)


def search(client: BookingClient, guest: str, **filters) -> set[int]:
    response = client.list_bookings(firstname=guest, **filters)
    assert response.status == 200, f"got {response.status}: {response.text()[:100]}"
    return {b["bookingid"] for b in response.json()}


# --- name filters ------------------------------------------------------------


def test_firstname_finds_every_booking_for_the_guest(client: BookingClient, guest, stays):
    assert search(client, guest) == {stays["early"], stays["late"]}


def test_lastname_narrows_the_search(client: BookingClient, guest, stays):
    assert search(client, guest, lastname="Early") == {stays["early"]}
    assert search(client, guest, lastname="Late") == {stays["late"]}


def test_name_match_is_exact_and_case_sensitive(client: BookingClient, guest, stays):
    assert search(client, guest.lower()) == set()
    assert search(client, guest[:-1]) == set(), "a prefix must not match"


def test_no_match_returns_an_empty_list(client: BookingClient):
    response = client.list_bookings(firstname=f"Nobody{uuid.uuid4().hex}")

    assert response.status == 200
    assert response.json() == []


def test_unknown_filter_is_ignored(client: BookingClient, guest, stays):
    assert search(client, guest, colour="blue") == {stays["early"], stays["late"]}


def test_deleted_booking_disappears_from_search(client: BookingClient, booking_payload):
    marker = f"Gone{uuid.uuid4().hex[:10]}"
    booking_id = client.create_booking({**booking_payload, "firstname": marker}).json()["bookingid"]
    assert search(client, marker) == {booking_id}

    client.delete_booking(booking_id)

    assert search(client, marker) == set()


# --- date filters --------------------------------------------------------------


def test_checkin_before_every_stay_returns_both(client: BookingClient, guest, stays):
    assert search(client, guest, checkin="2031-02-28") == {stays["early"], stays["late"]}


def test_checkin_after_a_stay_starts_excludes_it(client: BookingClient, guest, stays):
    assert search(client, guest, checkin="2031-03-02") == {stays["late"]}


def test_checkin_after_every_stay_returns_nothing(client: BookingClient, guest, stays):
    assert search(client, guest, checkin="2031-04-01") == set()


@pytest.mark.xfail(
    reason="Known defect: checkin is exclusive; a booking checking in ON the date is left out",
    strict=True,
)
def test_checkin_includes_a_stay_starting_on_that_date(client: BookingClient, guest, stays):
    assert stays["late"] in search(client, guest, checkin=LATE["checkin"])


@pytest.mark.xfail(
    reason="Known defect: checkout returns checkouts on or BEFORE the date, the reverse of the docs",
    strict=True,
)
def test_checkout_returns_stays_ending_on_or_after_the_date(client: BookingClient, guest, stays):
    # Documented: checkout >= 2031-03-06 is only the late stay (ends 03-15).
    # Actual: only the early stay (ends 03-05) comes back.
    assert search(client, guest, checkout="2031-03-06") == {stays["late"]}


@pytest.mark.xfail(
    reason="Known defect: a checkin that is not CCYY-MM-DD crashes the server with 500",
    strict=True,
)
def test_malformed_date_filter_is_rejected_with_400(client: BookingClient, guest):
    response = client.list_bookings(firstname=guest, checkin="not-a-date")

    assert response.status == 400, f"got {response.status}: {response.text()[:100]}"
