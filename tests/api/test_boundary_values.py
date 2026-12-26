"""Boundary value and type coercion tests: what happens at the edges of each field.

Equivalence-class tests pick one value per class; boundary tests probe where a
class ends, because that is where off-by-one checks, number parsing and type
coercion go wrong. Each field is pushed to its edges:

* totalprice: zero, fractions, the largest integers JavaScript holds exactly,
  and the point where a number's text form switches to exponent notation.
* depositpaid: booleans sent as strings, numbers and null.
* bookingdates: a zero-night stay, a real leap day, the last day of year 9999.
* text fields: a long name, a body over the server's size limit, wrong JSON types.

Values the API stores faithfully are normal tests. Values it silently changes,
or answers with a 500 crash, are strict xfails that assert the correct
behaviour: store exactly what was sent, or refuse it with 400. The reason string
records what the API does today. Every accepted booking is deleted afterwards
by the `create` fixture."""

import pytest

from api import BookingClient


def stored(create, client: BookingClient, payload: dict) -> dict:
    """Create a booking, require a 200, and return what the API saved."""
    response = create(payload)
    assert response.status == 200, f"got {response.status}: {response.text()[:200]}"
    return client.get_booking(response.json()["bookingid"]).json()


def with_dates(payload: dict, checkin: str, checkout: str) -> dict:
    return {**payload, "bookingdates": {"checkin": checkin, "checkout": checkout}}


def stored_as_sent_or_rejected(create, client: BookingClient, payload: dict, field: str):
    """The only two acceptable outcomes for a doubtful value: kept exactly, or a 400."""
    response = create(payload)
    if response.status == 400:
        return
    assert response.status == 200, f"got {response.status} instead of 200 or 400"
    saved = client.get_booking(response.json()["bookingid"]).json()
    assert saved[field] == payload[field], f"sent {payload[field]!r}, stored {saved[field]!r}"


# --- edges the API handles correctly --------------------------------------


@pytest.mark.parametrize(
    "price",
    [0, 1, 2**53 - 1, 10**20],
    ids=["zero", "one", "max-safe-integer", "1e20-last-plain-notation"],
)
def test_whole_number_prices_round_trip_exactly(create, client, booking_payload, price):
    """2**53 - 1 is the largest integer a JavaScript number holds exactly, and
    10**20 is the largest power of ten whose text form has no exponent."""
    assert stored(create, client, {**booking_payload, "totalprice": price})["totalprice"] == price


@pytest.mark.parametrize(
    ("checkin", "checkout"),
    [("2027-01-10", "2027-01-10"), ("2028-02-29", "2028-03-01"), ("9999-12-31", "9999-12-31")],
    ids=["zero-night-stay", "leap-day", "last-four-digit-date"],
)
def test_edge_dates_are_stored_as_given(create, client, booking_payload, checkin, checkout):
    saved = stored(create, client, with_dates(booking_payload, checkin, checkout))

    assert saved["bookingdates"] == {"checkin": checkin, "checkout": checkout}


@pytest.mark.parametrize(("sent", "expected"), [(True, True), (False, False)])
def test_json_booleans_are_stored_as_booleans(create, client, booking_payload, sent, expected):
    assert stored(create, client, {**booking_payload, "depositpaid": sent})["depositpaid"] is expected


def test_long_name_round_trips_in_full(create, client, booking_payload):
    name = "A" * 5000

    assert stored(create, client, {**booking_payload, "firstname": name})["firstname"] == name


def test_body_over_the_size_limit_is_refused_with_413(create, booking_payload):
    """Express parses JSON bodies up to 100 KB by default; a larger one must be
    refused up front, not half-read or crash the server."""
    response = create({**booking_payload, "firstname": "A" * 120_000})

    assert response.status == 413


# --- edges the API gets wrong (known defects) ------------------------------

SILENTLY_CHANGED = {
    "fractional price": (
        "totalprice",
        420.99,
        "truncated to 420: the cents are dropped",
    ),
    "price written in exponent notation": (
        "totalprice",
        10**21,
        "stored as 1: 1e+21 is parsed as an integer up to the 'e'",
    ),
    "string 'false' for depositpaid": (
        "depositpaid",
        "false",
        "stored as true: any non-empty string counts as paid",
    ),
}


@pytest.mark.parametrize("case", SILENTLY_CHANGED)
def test_doubtful_value_is_stored_as_sent_or_rejected(request, create, client, booking_payload, case):
    field, value, actual_behaviour = SILENTLY_CHANGED[case]
    request.applymarker(pytest.mark.xfail(reason=f"Known defect: {case} is {actual_behaviour}", strict=True))

    stored_as_sent_or_rejected(create, client, {**booking_payload, field: value}, field)


@pytest.mark.xfail(
    reason="Known defect: an object for additionalneeds is accepted and stored as an object, "
    "breaking the string-typed contract",
    strict=True,
)
def test_object_for_a_text_field_is_rejected_with_400(create, booking_payload):
    response = create({**booking_payload, "additionalneeds": {"note": "late arrival"}})

    assert response.status == 400, f"got {response.status}: {response.text()[:200]}"


WRONG_TYPES = {
    "number for firstname": ("firstname", 123),
    "null for firstname": ("firstname", None),
    "null for depositpaid": ("depositpaid", None),
}


@pytest.mark.parametrize("case", WRONG_TYPES)
def test_wrong_json_type_is_rejected_with_400(request, create, booking_payload, case):
    field, value = WRONG_TYPES[case]
    request.applymarker(
        pytest.mark.xfail(
            reason=f"Known defect: {case} crashes the API with 500 instead of returning 400",
            strict=True,
        )
    )

    response = create({**booking_payload, field: value})

    assert response.status == 400, f"{case}: got {response.status}"
