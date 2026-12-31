"""Response budget tests: how fast the API answers and how much it sends.

The functional suites check *what* the API returns. Clients also depend on
*how* it returns it: a booking screen that waits two seconds per call, or a
list endpoint that grows without bound, is a bug even when every field is right.

* Each read endpoint (`/ping`, `/auth`, the booking list and one booking) must
  answer within a median latency budget over several samples, after one
  warm-up call so a sleeping dyno's cold start is not counted.
* A full write round trip (create, read, update, delete) must stay within a
  budget per step.
* Ten concurrent reads must all succeed, with no 429 or 5xx, and finish well
  under the time the same ten take one after another, so the server is shown
  not to serialize requests. The concurrent calls use the standard library in
  threads, because Playwright's sync API is bound to a single thread.
* The booking list must stay an index of ids, not full records, so its size
  per entry stays small however many bookings exist.

The budgets are generous on purpose (a shared demo API reached from shared CI
runners), so a slow network day stays green while a real regression, such as
a list that starts embedding records or a call that takes seconds, still fails.

What the API gets wrong is a strict xfail that asserts the correct behaviour:

* The booking list, tens of kilobytes of JSON, is sent uncompressed even when
  the client asks for gzip, deflate or brotli.

Every booking a test creates is deleted by the `booking` fixture or the test."""

import statistics
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from playwright.sync_api import APIRequestContext, APIResponse

import config
from api import BookingClient

SAMPLES = 5
READ_MEDIAN_BUDGET_MS = 1_000
SINGLE_CALL_BUDGET_MS = 3_000
WRITE_STEP_BUDGET_MS = 1_500
CONCURRENT_READS = 10
# Concurrent reads must take at most this share of the sequential time.
# Measured around 0.35; a server that queued every request would be near 1.0.
CONCURRENCY_SPEEDUP_RATIO = 0.75
LIST_BYTES_PER_ENTRY_BUDGET = 25  # `{"bookingid":12345},` is 20 bytes
COMPRESSIBLE_SIZE_BYTES = 1_024


def timed(call: Callable[[], APIResponse]) -> tuple[APIResponse, float]:
    """Run one request and return its response and wall-clock time in ms."""
    start = time.perf_counter()
    response = call()
    return response, (time.perf_counter() - start) * 1_000


def sample_latencies(call: Callable[[], APIResponse]) -> list[float]:
    """One warm-up call, then SAMPLES timed calls that must all succeed."""
    assert call().ok, "warm-up call failed"
    latencies = []
    for _ in range(SAMPLES):
        response, elapsed_ms = timed(call)
        assert response.ok, f"sampled call returned {response.status}: {response.text()[:200]}"
        latencies.append(elapsed_ms)
    return latencies


def describe(latencies: list[float]) -> str:
    return "samples (ms): " + ", ".join(f"{ms:.0f}" for ms in latencies)


READ_CALLS = {
    "ping": lambda api, client, booking_id: api.get("/ping"),
    "auth": lambda api, client, booking_id: client.create_token(config.API_USERNAME, config.API_PASSWORD),
    "booking list": lambda api, client, booking_id: client.list_bookings(),
    "single booking": lambda api, client, booking_id: client.get_booking(booking_id),
}


@pytest.mark.parametrize("endpoint", READ_CALLS)
def test_read_endpoint_meets_latency_budget(
    api_request: APIRequestContext, client: BookingClient, booking: int, endpoint: str
):
    call = READ_CALLS[endpoint]
    latencies = sample_latencies(lambda: call(api_request, client, booking))

    assert statistics.median(latencies) <= READ_MEDIAN_BUDGET_MS, describe(latencies)
    assert max(latencies) <= SINGLE_CALL_BUDGET_MS, describe(latencies)


def test_write_round_trip_meets_latency_budget(client: BookingClient, booking_payload: dict):
    created, create_ms = timed(lambda: client.create_booking(booking_payload))
    assert created.ok, created.text()
    booking_id = created.json()["bookingid"]
    try:
        steps = {"create": create_ms}
        read, steps["read"] = timed(lambda: client.get_booking(booking_id))
        assert read.ok
        updated, steps["update"] = timed(
            lambda: client.update_booking(booking_id, {**booking_payload, "totalprice": 500})
        )
        assert updated.ok
    finally:
        deleted, steps["delete"] = timed(lambda: client.delete_booking(booking_id))
    assert deleted.ok

    slow = {step: round(ms) for step, ms in steps.items() if ms > WRITE_STEP_BUDGET_MS}
    assert not slow, f"steps over {WRITE_STEP_BUDGET_MS} ms: {slow}"


def fetch_status(url: str) -> tuple[int, float]:
    """GET a URL in a worker thread; return its status and time in ms."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        status = error.code
    return status, (time.perf_counter() - start) * 1_000


def test_concurrent_reads_are_served_in_parallel(booking: int):
    url = f"{config.API_BASE_URL}/booking/{booking}"
    fetch_status(url)  # warm-up

    start = time.perf_counter()
    sequential = [fetch_status(url) for _ in range(CONCURRENT_READS)]
    sequential_ms = (time.perf_counter() - start) * 1_000

    with ThreadPoolExecutor(max_workers=CONCURRENT_READS) as pool:
        start = time.perf_counter()
        concurrent = list(pool.map(fetch_status, [url] * CONCURRENT_READS))
        concurrent_ms = (time.perf_counter() - start) * 1_000

    statuses = [status for status, _ in sequential + concurrent]
    assert statuses == [200] * len(statuses), f"not every read succeeded: {statuses}"
    assert concurrent_ms <= sequential_ms * CONCURRENCY_SPEEDUP_RATIO, (
        f"{CONCURRENT_READS} concurrent reads took {concurrent_ms:.0f} ms, "
        f"sequential took {sequential_ms:.0f} ms"
    )


def test_booking_list_stays_an_index_of_ids(client: BookingClient, booking: int):
    response = client.list_bookings()
    entries = response.json()

    assert entries, "the list should contain at least the booking this test created"
    assert all(set(entry) == {"bookingid"} for entry in entries), "list entries carry more than an id"
    bytes_per_entry = len(response.body()) / len(entries)
    assert bytes_per_entry <= LIST_BYTES_PER_ENTRY_BUDGET, (
        f"{bytes_per_entry:.1f} bytes per entry across {len(entries)} bookings"
    )


@pytest.mark.xfail(
    reason=(
        "Known defect: the booking list (tens of KB of JSON) is sent without "
        "Content-Encoding even when the client accepts gzip, deflate or br"
    ),
    strict=True,
)
def test_large_list_is_compressed_when_client_accepts_it(api_request: APIRequestContext, booking: int):
    response = api_request.get("/booking", headers={"Accept-Encoding": "gzip, deflate, br"})

    assert response.ok
    assert len(response.body()) > COMPRESSIBLE_SIZE_BYTES, "list too small to expect compression"
    assert response.headers.get("content-encoding") in ("gzip", "deflate", "br")
