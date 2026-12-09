"""HTTP semantics tests: what the API promises at the protocol level, not the payload.

Clients, proxies and caches rely on HTTP rules the API never documents
explicitly: HEAD mirrors GET without a body, OPTIONS advertises the methods a
resource supports, and an ETag lets a client revalidate instead of downloading
the same booking again. These tests check that those promises hold together:

* HEAD returns GET's status and headers, and no body.
* OPTIONS lists the methods each route really serves; every advertised method
  is routed (it may still need auth, but it must not be "not found").
* A conditional GET with the current ETag is answered with 304 and no body,
  and an update changes the ETag so a stale copy is never served as fresh.

What the API gets wrong is a strict xfail that asserts the correct behaviour:

* A method the resource does not support returns 404 Not Found instead of
  405 Method Not Allowed, so a client cannot tell "wrong verb" from "wrong URL".
* The `X-Powered-By: Express` header advertises the server framework, which
  hands attackers a free fingerprint.

Every booking a test creates is deleted by the `booking` fixture."""

import pytest
from playwright.sync_api import APIRequestContext

from api import BookingClient

# Route -> methods the API advertises in its OPTIONS `Allow` header.
ADVERTISED_METHODS = {
    "/ping": {"GET", "HEAD"},
    "/auth": {"POST"},
    "/booking": {"GET", "HEAD", "POST"},
    "/booking/{id}": {"DELETE", "GET", "HEAD", "PATCH", "PUT"},
}

# Methods a route does not support, as (route, method) pairs.
UNSUPPORTED = [
    ("/booking/{id}", "POST"),
    ("/booking", "PUT"),
    ("/booking", "DELETE"),
    ("/auth", "GET"),
]


def allowed_methods(api_request: APIRequestContext, path: str) -> set[str]:
    response = api_request.fetch(path, method="OPTIONS")
    assert response.ok, f"OPTIONS {path} returned {response.status}"
    return {m.strip() for m in response.headers.get("allow", "").split(",") if m.strip()}


def resolve(route: str, booking_id: int) -> str:
    return route.replace("{id}", str(booking_id))


def test_head_matches_get_without_body(api_request: APIRequestContext, booking: int):
    path = f"/booking/{booking}"
    get = api_request.get(path)
    head = api_request.head(path)

    assert head.status == get.status == 200
    assert head.body() == b""
    for header in ("content-type", "content-length", "etag"):
        assert head.headers.get(header) == get.headers.get(header), header


@pytest.mark.parametrize("route", sorted(ADVERTISED_METHODS))
def test_options_advertises_expected_methods(api_request: APIRequestContext, booking: int, route: str):
    assert allowed_methods(api_request, resolve(route, booking)) == ADVERTISED_METHODS[route]


@pytest.mark.parametrize("route", sorted(ADVERTISED_METHODS))
def test_every_advertised_method_is_routed(api_request: APIRequestContext, booking: int, route: str):
    """Sent without credentials or a body, a write may be refused (403, 400, 500),
    but a method the API advertises must never come back as 404 or 405."""
    path = resolve(route, booking)
    for method in ADVERTISED_METHODS[route] - {"DELETE"}:  # never risk deleting
        status = api_request.fetch(path, method=method).status
        assert status not in (404, 405), f"{method} {path} advertised but returned {status}"


@pytest.mark.xfail(
    reason="Known defect: unsupported methods return 404 Not Found instead of 405 Method Not Allowed",
    strict=True,
)
@pytest.mark.parametrize(("route", "method"), UNSUPPORTED)
def test_unsupported_method_returns_405(
    api_request: APIRequestContext, booking: int, route: str, method: str
):
    path = resolve(route, booking)
    assert method not in allowed_methods(api_request, path)

    response = api_request.fetch(path, method=method)

    assert response.status == 405
    assert method not in response.headers.get("allow", "")


def test_conditional_get_with_current_etag_returns_304(api_request: APIRequestContext, booking: int):
    path = f"/booking/{booking}"
    etag = api_request.get(path).headers["etag"]

    revalidated = api_request.get(path, headers={"If-None-Match": etag})

    assert revalidated.status == 304
    assert revalidated.body() == b""


def test_update_changes_etag_and_stale_copy_is_refreshed(
    client: BookingClient, api_request: APIRequestContext, booking: int
):
    path = f"/booking/{booking}"
    stale_etag = api_request.get(path).headers["etag"]

    assert client.partial_update_booking(booking, {"firstname": "Revalidated"}).ok

    refreshed = api_request.get(path, headers={"If-None-Match": stale_etag})
    assert refreshed.status == 200
    assert refreshed.headers["etag"] != stale_etag
    assert refreshed.json()["firstname"] == "Revalidated"


@pytest.mark.xfail(
    reason="Known defect: responses carry X-Powered-By: Express, fingerprinting the server framework",
    strict=True,
)
def test_responses_do_not_disclose_server_framework(api_request: APIRequestContext):
    assert "x-powered-by" not in api_request.get("/ping").headers
