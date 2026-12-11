"""Idempotency and concurrent-write tests: what happens when a request is
retried, or when two clients edit the same booking.

Networks drop responses, so clients retry. HTTP makes that safe only for
idempotent methods: sending the same PUT, PATCH or DELETE twice must leave the
server exactly as sending it once. POST makes no such promise, so a retried
create is a duplicate booking, and a client has to know that.

When two clients edit one booking, the outcome depends on the method:

* Partial updates (PATCH) to different fields must both survive.
* Full replacements (PUT) without a precondition are "last write wins": the
  second client silently overwrites the first one's change (a lost update).
* HTTP's fix for lost updates is `If-Match`: the client sends the ETag it
  read, and the server refuses with 412 Precondition Failed if the booking has
  changed since. The API ignores `If-Match` and applies the stale write, which
  is a strict xfail that asserts the correct behaviour.

The second "client" is a separate login with its own token, so the two writers
are as independent as two real users. Requests are interleaved in a fixed
order rather than raced, which keeps every test deterministic."""

import pytest
from playwright.sync_api import APIRequestContext

import config
from api import BookingClient


@pytest.fixture
def other_client(api_request: APIRequestContext) -> BookingClient:
    """A second, independently logged-in client editing the same bookings."""
    other = BookingClient(api_request)
    other.login(config.API_USERNAME, config.API_PASSWORD)
    return other


def etag_of(client: BookingClient, booking_id: int) -> str:
    return client.get_booking(booking_id).headers["etag"]


# --- retries ---------------------------------------------------------------


def test_repeated_put_leaves_the_same_state(client: BookingClient, booking, booking_payload):
    replacement = {**booking_payload, "firstname": "Retried", "totalprice": 512}

    first = client.update_booking(booking, replacement)
    second = client.update_booking(booking, replacement)

    assert first.status == second.status == 200
    assert first.json() == second.json() == replacement
    # Same representation, same ETag: a cache cannot tell the retry happened.
    assert first.headers["etag"] == second.headers["etag"] == etag_of(client, booking)


def test_repeated_patch_leaves_the_same_state(client: BookingClient, booking, booking_payload):
    change = {"totalprice": 99, "additionalneeds": "Late checkout"}

    first = client.partial_update_booking(booking, change)
    second = client.partial_update_booking(booking, change)

    assert first.status == second.status == 200
    assert first.json() == second.json() == {**booking_payload, **change}


def test_repeated_delete_removes_only_its_own_booking(client: BookingClient, booking, booking_payload):
    """The status of the second DELETE is tracked in test_authorization.py;
    here the end state matters: still gone, and nothing else touched."""
    doomed = client.create_booking(booking_payload).json()["bookingid"]

    assert client.delete_booking(doomed).ok
    client.delete_booking(doomed)

    assert client.get_booking(doomed).status == 404
    assert client.get_booking(booking).json() == booking_payload


def test_retried_create_makes_a_duplicate(client: BookingClient, booking_payload):
    """POST is not idempotent: a client that retries a create after a lost
    response gets two bookings, and must clean up or de-duplicate itself."""
    ids = [client.create_booking(booking_payload).json()["bookingid"] for _ in range(2)]
    try:
        assert ids[0] != ids[1]
        for booking_id in ids:
            assert client.get_booking(booking_id).json() == booking_payload
    finally:
        for booking_id in ids:
            client.delete_booking(booking_id)


# --- two clients, one booking ----------------------------------------------


def test_patches_to_different_fields_both_survive(
    client: BookingClient, other_client: BookingClient, booking, booking_payload
):
    assert client.partial_update_booking(booking, {"firstname": "Alice"}).ok
    assert other_client.partial_update_booking(booking, {"totalprice": 777}).ok

    assert client.get_booking(booking).json() == {
        **booking_payload,
        "firstname": "Alice",
        "totalprice": 777,
    }


def test_put_without_precondition_is_last_write_wins(
    client: BookingClient, other_client: BookingClient, booking, booking_payload
):
    """Both clients start from the same copy. Without If-Match, the second
    full update replaces the first one completely, including fields the
    second client never meant to change."""
    first_copy = client.get_booking(booking).json()
    second_copy = other_client.get_booking(booking).json()

    assert client.update_booking(booking, {**first_copy, "firstname": "Alice"}).ok
    assert other_client.update_booking(booking, {**second_copy, "totalprice": 777}).ok

    stored = client.get_booking(booking).json()
    assert stored == {**booking_payload, "totalprice": 777}
    assert stored["firstname"] != "Alice"  # the first client's change is lost


@pytest.mark.parametrize("method", ["PUT", "PATCH"])
def test_write_with_current_etag_succeeds(client: BookingClient, booking, booking_payload, method):
    """A client that does send If-Match with an up-to-date ETag must never be
    refused; whatever the server does with stale ones, fresh ones work."""
    etag = etag_of(client, booking)
    change = {"firstname": "Fresh"}

    if method == "PUT":
        response = client.update_booking(booking, {**booking_payload, **change}, if_match=etag)
    else:
        response = client.partial_update_booking(booking, change, if_match=etag)

    assert response.status == 200
    assert client.get_booking(booking).json() == {**booking_payload, **change}


@pytest.mark.xfail(
    reason="Known defect: If-Match is ignored, so a write based on a stale copy "
    "is applied (200) instead of refused with 412 Precondition Failed",
    strict=True,
)
@pytest.mark.parametrize("method", ["PUT", "PATCH"])
def test_write_with_stale_etag_is_refused_with_412(
    client: BookingClient, other_client: BookingClient, booking, booking_payload, method
):
    stale_etag = etag_of(client, booking)
    assert other_client.partial_update_booking(booking, {"firstname": "Bob"}).ok
    after_other_write = client.get_booking(booking).json()

    if method == "PUT":
        response = client.update_booking(booking, {**booking_payload, "totalprice": 1}, if_match=stale_etag)
    else:
        response = client.partial_update_booking(booking, {"totalprice": 1}, if_match=stale_etag)

    assert response.status == 412
    assert client.get_booking(booking).json() == after_other_write
