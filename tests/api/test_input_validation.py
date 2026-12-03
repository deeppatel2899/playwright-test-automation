"""Input validation tests: what the booking API does with data it should not trust.

Two groups live here:

* Data handling the API gets right today: text round-trips unchanged, optional
  fields stay optional, unknown fields are dropped instead of stored (a
  mass-assignment guard), and malformed JSON is refused with 400.
* Business rules the API does not enforce. A booking that checks out before it
  checks in, a negative price or an unparseable date is accepted with 200 and
  stored, sometimes in a silently altered form. Each is a strict xfail that
  asserts the correct behaviour (400), so the suite flags the day the API starts
  validating, and the reason string documents what it does instead.

Every booking a test creates is deleted afterwards, even when it was accepted
by mistake, so the shared public API is not left full of junk records."""

import pytest
from playwright.sync_api import APIRequestContext

from api import BookingClient


@pytest.fixture
def create(client: BookingClient):
    """Create bookings through the client and delete whatever was accepted."""
    created: list[int] = []

    def _create(payload: dict):
        response = client.create_booking(payload)
        if response.ok:
            created.append(response.json()["bookingid"])
        return response

    yield _create
    for booking_id in created:
        client.delete_booking(booking_id)


def with_dates(payload: dict, checkin: str, checkout: str) -> dict:
    return {**payload, "bookingdates": {"checkin": checkin, "checkout": checkout}}


# --- data the API handles correctly ---------------------------------------


@pytest.mark.parametrize(
    "firstname",
    ["Dëep", "李明", "O'Connor", "Anne-Marie", "<b>Deep</b>"],
    ids=["accented", "cjk", "apostrophe", "hyphen", "html-like"],
)
def test_name_text_round_trips_unchanged(create, client: BookingClient, booking_payload, firstname):
    payload = {**booking_payload, "firstname": firstname}

    response = create(payload)

    assert response.status == 200
    stored = client.get_booking(response.json()["bookingid"]).json()
    assert stored["firstname"] == firstname, "the API altered or escaped the stored text"


def test_additional_needs_is_optional(create, client: BookingClient, booking_payload):
    payload = {k: v for k, v in booking_payload.items() if k != "additionalneeds"}

    response = create(payload)

    assert response.status == 200
    assert client.get_booking(response.json()["bookingid"]).json() == payload


def test_unknown_fields_are_not_stored(create, client: BookingClient, booking_payload):
    """A client must not be able to smuggle extra properties into a record."""
    response = create({**booking_payload, "isAdmin": True, "bookingid": 1})

    assert response.status == 200
    booking_id = response.json()["bookingid"]
    assert booking_id != 1, "the client chose its own booking id"
    assert client.get_booking(booking_id).json() == booking_payload


def test_malformed_json_is_rejected(api_request: APIRequestContext):
    response = api_request.post(
        "/booking",
        data='{"firstname": "Deep", ',
        headers={"Content-Type": "application/json"},
    )

    assert response.status == 400


# --- business rules the API does not enforce (known defects) ---------------

INVALID_BOOKINGS = {
    "checkout before checkin": (
        lambda p: with_dates(p, "2027-01-14", "2027-01-10"),
        "accepted and stored as given",
    ),
    "negative total price": (
        lambda p: {**p, "totalprice": -5},
        "accepted and stored as -5",
    ),
    "non-numeric total price": (
        lambda p: {**p, "totalprice": "abc"},
        "accepted and stored as null",
    ),
    "unparseable checkin date": (
        lambda p: with_dates(p, "not-a-date", "2027-01-14"),
        "accepted and stored as '0NaN-aN-aN'",
    ),
    "impossible calendar date": (
        lambda p: with_dates(p, "2027-02-30", "2027-03-05"),
        "accepted and silently rolled over to 2027-03-02",
    ),
}


@pytest.mark.parametrize("case", INVALID_BOOKINGS)
def test_invalid_booking_is_rejected(request, create, booking_payload, case):
    build, actual_behaviour = INVALID_BOOKINGS[case]
    request.applymarker(
        pytest.mark.xfail(
            reason=f"Known defect: {case} is {actual_behaviour} instead of returning 400",
            strict=True,
        )
    )

    response = create(build(booking_payload))

    assert response.status == 400, f"{case}: got {response.status}, body {response.text()[:200]}"
