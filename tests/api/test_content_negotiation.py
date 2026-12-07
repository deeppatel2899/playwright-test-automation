"""Content negotiation tests: the same booking sent and read in different media types.

Restful Booker documents three request formats (JSON, XML and form-urlencoded)
and two response formats (JSON and XML, chosen with the Accept header). Clients
in the wild use all of them, so each format must produce the same stored record.

What the API gets right is asserted directly. What it gets wrong is recorded as
a strict xfail that asserts the correct HTTP behaviour, with the reason string
stating what the API does instead:

* XML responses are labelled `text/html`, so a client that trusts the header
  cannot parse them.
* An unsupported Accept header is answered with 418, but the write it refuses
  has already happened: the booking is created anyway.
* An unsupported Content-Type crashes the server (500) instead of returning 415.
* In XML, `<depositpaid>false</depositpaid>` is stored as `true`, because the
  text "false" is a non-empty, truthy string.

Every booking a test creates is deleted afterwards."""

import uuid
import xml.etree.ElementTree as ET

import pytest

from api import BookingClient


@pytest.fixture
def created(client: BookingClient):
    """Collect booking ids during a test and delete them all afterwards."""
    ids: list[int] = []
    yield ids
    for booking_id in ids:
        client.delete_booking(booking_id)


def to_xml(booking: dict) -> str:
    dates = booking["bookingdates"]
    fields = "".join(
        f"<{key}>{str(value).lower() if isinstance(value, bool) else value}</{key}>"
        for key, value in booking.items()
        if key != "bookingdates"
    )
    return (
        f"<booking>{fields}<bookingdates><checkin>{dates['checkin']}</checkin>"
        f"<checkout>{dates['checkout']}</checkout></bookingdates></booking>"
    )


def to_form(booking: dict) -> dict:
    form = {
        k: str(v).lower() if isinstance(v, bool) else str(v)
        for k, v in booking.items()
        if k != "bookingdates"
    }
    dates = booking["bookingdates"]
    form["bookingdates[checkin]"] = dates["checkin"]
    form["bookingdates[checkout]"] = dates["checkout"]
    return form


def xml_to_dict(element: ET.Element) -> dict | str:
    """Element tree to nested dict of strings; leaf text stays untyped on purpose."""
    if len(element) == 0:
        return element.text or ""
    return {child.tag: xml_to_dict(child) for child in element}


def as_text(booking: dict) -> dict:
    """The booking with every leaf as the string XML would carry."""
    return {
        k: as_text(v) if isinstance(v, dict) else (str(v).lower() if isinstance(v, bool) else str(v))
        for k, v in booking.items()
    }


# --- request formats ------------------------------------------------------


def test_xml_request_body_is_stored_like_json(client: BookingClient, booking_payload, created):
    response = client.create_booking_raw(to_xml(booking_payload), content_type="text/xml")

    assert response.status == 200, response.text()
    created.append(response.json()["bookingid"])
    assert client.get_booking(created[0]).json() == booking_payload


def test_form_request_body_is_stored_like_json(client: BookingClient, booking_payload, created):
    response = client.create_booking_form(to_form(booking_payload))

    assert response.status == 200, response.text()
    created.append(response.json()["bookingid"])
    assert client.get_booking(created[0]).json() == booking_payload, "form values were not typed"


def test_form_partial_update_changes_only_given_fields(client: BookingClient, booking, booking_payload):
    response = client.partial_update_booking_form(booking, {"firstname": "Form", "totalprice": "7"})

    assert response.status == 200, response.text()
    expected = {**booking_payload, "firstname": "Form", "totalprice": 7}
    assert client.get_booking(booking).json() == expected


# --- response formats -----------------------------------------------------


def test_xml_response_describes_the_same_booking(client: BookingClient, booking, booking_payload):
    response = client.get_booking(booking, accept="application/xml")

    assert response.status == 200
    root = ET.fromstring(response.text())
    assert root.tag == "booking"
    assert xml_to_dict(root) == as_text(booking_payload)


def test_wildcard_accept_defaults_to_json(client: BookingClient, booking, booking_payload):
    response = client.get_booking(booking, accept="*/*")

    assert response.status == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == booking_payload


def test_unsupported_accept_is_refused(client: BookingClient, booking):
    """The API documents 418 (not the usual 406) for media types it cannot produce."""
    response = client.get_booking(booking, accept="text/plain")

    assert response.status == 418


# --- known defects ----------------------------------------------------------


@pytest.mark.xfail(
    reason="Known defect: XML bodies are served with Content-Type text/html",
    strict=True,
)
def test_xml_response_is_labelled_as_xml(client: BookingClient, booking):
    response = client.get_booking(booking, accept="application/xml")

    assert response.headers["content-type"].split(";")[0] in ("application/xml", "text/xml")


@pytest.mark.xfail(
    reason="Known defect: a create refused with 418 for its Accept header is still stored",
    strict=True,
)
def test_refused_create_stores_nothing(client: BookingClient, booking_payload, created):
    marker = f"Teapot{uuid.uuid4().hex[:10]}"

    response = client.create_booking({**booking_payload, "firstname": marker}, accept="text/plain")
    created.extend(b["bookingid"] for b in client.list_bookings(firstname=marker).json())

    assert response.status == 418
    assert created == [], f"refused request still created booking(s) {created}"


@pytest.mark.xfail(
    reason="Known defect: an unsupported Content-Type crashes the server with 500 instead of 415",
    strict=True,
)
def test_unsupported_content_type_returns_415(client: BookingClient):
    response = client.create_booking_raw("firstname=Deep", content_type="text/plain")

    assert response.status == 415, f"got {response.status}: {response.text()[:100]}"


@pytest.mark.xfail(
    reason='Known defect: XML <depositpaid>false</depositpaid> is stored as true ("false" is truthy)',
    strict=True,
)
def test_xml_false_boolean_is_stored_as_false(client: BookingClient, booking_payload, created):
    payload = {**booking_payload, "depositpaid": False}

    response = client.create_booking_raw(to_xml(payload), content_type="text/xml")
    assert response.status == 200, response.text()
    created.append(response.json()["bookingid"])

    assert client.get_booking(created[0]).json()["depositpaid"] is False
