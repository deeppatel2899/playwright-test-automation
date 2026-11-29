"""Authorization tests: every write endpoint must refuse a caller without valid
credentials, and a refused call must leave the booking exactly as it was.

Checking the status code alone is not enough. An API that answers 403 but
still applies the change is a real (and common) security bug, so each
negative case reads the booking back afterwards."""

import pytest

import config
from api import BookingClient

INVALID_CREDENTIALS = {
    "no credentials": {},
    "forged token cookie": {"Cookie": "token=not-a-real-token"},
    "wrong basic password": BookingClient.basic_auth(config.API_USERNAME, "wrong-password"),
    "unsupported bearer scheme": {"Authorization": "Bearer not-a-real-token"},
}

WRITE_CALLS = {
    "PUT": lambda client, booking_id, payload, auth: client.update_booking(
        booking_id, {**payload, "firstname": "Intruder"}, auth=auth
    ),
    "PATCH": lambda client, booking_id, payload, auth: client.partial_update_booking(
        booking_id, {"totalprice": 1}, auth=auth
    ),
    "DELETE": lambda client, booking_id, payload, auth: client.delete_booking(booking_id, auth=auth),
}


@pytest.mark.parametrize("method", WRITE_CALLS)
@pytest.mark.parametrize("credentials", INVALID_CREDENTIALS)
def test_write_without_valid_credentials_is_rejected(
    client: BookingClient, booking, booking_payload, method, credentials
):
    response = WRITE_CALLS[method](client, booking, booking_payload, INVALID_CREDENTIALS[credentials])

    assert response.status == 403, f"{method} with {credentials} returned {response.status}"
    stored = client.get_booking(booking)
    assert stored.status == 200, f"{method} with {credentials} deleted the booking"
    assert stored.json() == booking_payload, f"{method} with {credentials} changed the booking"


def test_valid_basic_auth_can_update(client: BookingClient, booking, booking_payload):
    """Basic auth is the documented alternative to the token cookie."""
    basic = BookingClient.basic_auth(config.API_USERNAME, config.API_PASSWORD)
    updated = {**booking_payload, "additionalneeds": "Airport pickup"}

    assert client.update_booking(booking, updated, auth=basic).status == 200
    assert client.get_booking(booking).json() == updated


def test_valid_basic_auth_can_delete(client: BookingClient, booking_payload):
    booking_id = client.create_booking(booking_payload).json()["bookingid"]
    basic = BookingClient.basic_auth(config.API_USERNAME, config.API_PASSWORD)

    assert client.delete_booking(booking_id, auth=basic).status == 201
    assert client.get_booking(booking_id).status == 404


def test_token_is_reusable_across_writes(client: BookingClient, booking, booking_payload):
    """One token from /auth must authorize a sequence of calls, not just the first."""
    assert client.partial_update_booking(booking, {"totalprice": 300}).status == 200
    assert client.partial_update_booking(booking, {"totalprice": 310}).status == 200
    assert client.get_booking(booking).json() == {**booking_payload, "totalprice": 310}


@pytest.mark.xfail(
    reason="Known defect: writes to a deleted booking return 405 instead of 404",
    strict=True,
)
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_write_to_deleted_booking_returns_404(client: BookingClient, booking_payload, method):
    booking_id = client.create_booking(booking_payload).json()["bookingid"]
    client.delete_booking(booking_id)

    response = WRITE_CALLS[method](client, booking_id, booking_payload, None)

    assert response.status == 404
