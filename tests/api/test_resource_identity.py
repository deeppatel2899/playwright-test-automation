"""Resource identity tests: how booking ids are handed out and how quickly the
booking list reflects writes.

Clients cache ids, put them in URLs and use them to deduplicate, so the
server has to keep a few promises about them:

- every new booking gets an id no other booking has had, even one deleted a
  moment ago (a reused id would let a stale client read or overwrite a
  stranger's booking);
- the list endpoint shows a new booking at once and drops a deleted one at
  once, with no duplicates, so a client that creates and then lists sees
  its own write.

Restful Booker is a shared public API: other people create bookings between
our calls, so ids are checked for order, never for exact values. Its data is
also reset on a timer. If a reset lands mid-test, ids start again from the
bottom, which would look like a reused id; `_skip_if_data_was_reset` tells
the two apart instead of failing on someone else's maintenance job.

One gap is tracked as a defect: booking details, including guest names, can
be read with no credentials at all, and because ids are sequential anyone can
walk through every booking by counting."""

import pytest
from playwright.sync_api import APIRequestContext

from api import BookingClient


def _listed_ids(client: BookingClient) -> list[int]:
    response = client.list_bookings()
    assert response.status == 200, response.text()
    return [entry["bookingid"] for entry in response.json()]


def _skip_if_data_was_reset(client: BookingClient, earlier_id: int, later_id: int) -> None:
    """A later id lower than an earlier one is either an id bug or the
    scheduled data reset. After a reset the earlier booking is gone."""
    if later_id < earlier_id and client.get_booking(earlier_id).status == 404:
        pytest.skip(f"API data was reset between creates ({earlier_id} -> {later_id})")


def test_new_ids_are_unique_and_increasing(create, client: BookingClient, booking_payload):
    ids = []
    for _ in range(3):
        response = create(booking_payload)
        assert response.status == 200, response.text()
        ids.append(response.json()["bookingid"])

    for earlier, later in zip(ids, ids[1:], strict=False):
        _skip_if_data_was_reset(client, earlier, later)
    assert len(set(ids)) == len(ids), f"duplicate ids handed out: {ids}"
    assert ids == sorted(ids), f"ids went backwards: {ids}"


def test_deleted_id_is_not_reused(create, client: BookingClient, booking_payload):
    """Deleting the newest booking must not free its id for the next create,
    the classic bug of allocating ids as max(existing) + 1."""
    deleted = create(booking_payload).json()["bookingid"]
    assert client.delete_booking(deleted).status == 201

    replacement = create(booking_payload).json()["bookingid"]

    _skip_if_data_was_reset(client, deleted, replacement)
    assert replacement > deleted, f"id {deleted} was handed out again"


def test_new_booking_is_listed_immediately(create, client: BookingClient, booking_payload):
    booking_id = create(booking_payload).json()["bookingid"]

    assert booking_id in _listed_ids(client)


def test_deleted_booking_leaves_the_list_immediately(client: BookingClient, booking_payload):
    booking_id = client.create_booking(booking_payload).json()["bookingid"]
    assert booking_id in _listed_ids(client)

    assert client.delete_booking(booking_id).status == 201

    assert booking_id not in _listed_ids(client)
    assert client.get_booking(booking_id).status == 404


def test_list_never_repeats_an_id(client: BookingClient, booking):
    ids = _listed_ids(client)

    assert all(isinstance(booking_id, int) for booking_id in ids)
    assert len(ids) == len(set(ids)), "the booking list contains duplicate ids"


def test_filtered_list_matches_the_full_list(client: BookingClient, booking, booking_payload):
    """A filter narrows the list but must not invent ids the full list lacks."""
    filtered = client.list_bookings(
        firstname=booking_payload["firstname"], lastname=booking_payload["lastname"]
    )
    filtered_ids = {entry["bookingid"] for entry in filtered.json()}

    assert booking in filtered_ids
    assert filtered_ids <= set(_listed_ids(client))


@pytest.mark.xfail(
    reason=(
        "Known defect: GET /booking/{id} returns guest names to anyone, with no "
        "credentials, and sequential ids make every booking reachable by counting"
    ),
    strict=True,
)
def test_booking_details_require_credentials(api_request: APIRequestContext, booking: int):
    """`api_request` sends no token cookie or Authorization header of its own."""
    response = api_request.get(f"/booking/{booking}")

    assert response.status in (401, 403), f"anonymous read returned {response.status}"
