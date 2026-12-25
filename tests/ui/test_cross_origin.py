"""Cross-origin tests: what a web page on another site can do with the booking API.

Restful Booker sends no CORS headers at all. That is a safe default: a browser
only lets a page read a cross-origin response, or send a non-simple request
(PUT, DELETE, JSON bodies, an Authorization header), when the server opts in.
A later change that reflects `Origin` or answers `*` would quietly open the
API to every site a logged-in admin visits, so these tests pin the current
behaviour down at two levels:

* HTTP: neither a plain request nor a CORS preflight from a foreign origin is
  answered with any `Access-Control-Allow-*` header.
* Browser: a page served from a foreign origin, in a real Chromium or Firefox,
  cannot read a booking, and cannot change or delete one even when it holds
  valid credentials, because the browser stops the request at the preflight.
  The booking is then read back through the API to prove nothing changed.

CORS is not a write lock, though. A "simple" request (a form-encoded POST) is
sent without a preflight; only its response is hidden. The last test shows a
foreign page creating a booking that way. Creating bookings needs no login, so
this is not a defect here, but it is why protected writes must rely on auth,
never on CORS alone.

The foreign page is served by a throwaway HTTP server on 127.0.0.1, so no
third-party site is involved. It deliberately does not use `page.route`: with
request interception switched on, Playwright answers CORS preflights itself in
Chromium, and the PUT and DELETE below would reach the API. Every booking a
test creates is deleted."""

import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import Page, Playwright

import config
from api import BookingClient


class _PartnerPage(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><title>Partner</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def foreign_origin():
    """Origin of a local site that is not the API, e.g. http://127.0.0.1:53817."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _PartnerPage)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def api(playwright: Playwright):
    context = playwright.request.new_context(
        base_url=config.API_BASE_URL, extra_http_headers={"Accept": "application/json"}
    )
    client = BookingClient(context)
    client.login(config.API_USERNAME, config.API_PASSWORD)
    yield client
    context.dispose()


@pytest.fixture
def booking(api: BookingClient):
    response = api.create_booking(
        {
            "firstname": "Cors",
            "lastname": "Target",
            "totalprice": 150,
            "depositpaid": True,
            "bookingdates": {"checkin": "2027-03-01", "checkout": "2027-03-03"},
            "additionalneeds": "Late checkout",
        }
    )
    assert response.ok, response.text()
    booking_id = response.json()["bookingid"]
    yield booking_id
    api.delete_booking(booking_id)


@pytest.fixture
def foreign_page(page: Page, foreign_origin: str) -> Page:
    """A blank page on the foreign origin, not the API's."""
    page.goto(f"{foreign_origin}/")
    return page


def browser_fetch(page: Page, path: str, init: dict | None = None) -> dict:
    """Run fetch() inside the page. Returns {"blocked": True} when the browser
    refuses the request (fetch rejects with a TypeError), else what the page
    could see of the response."""
    return page.evaluate(
        """async ([url, init]) => {
            try {
                const response = await fetch(url, init);
                let body = null;
                try { body = await response.text(); } catch (e) {}
                return { blocked: false, type: response.type, status: response.status, body };
            } catch (error) {
                return { blocked: true, error: error.name };
            }
        }""",
        [f"{config.API_BASE_URL}{path}", init or {}],
    )


# --- HTTP level -------------------------------------------------------------


def cors_headers(headers: dict) -> dict:
    return {name: value for name, value in headers.items() if name.startswith("access-control-")}


@pytest.mark.parametrize("path", ["/booking", "/booking/{id}", "/auth"])
def test_preflight_from_foreign_origin_is_not_granted(
    api: BookingClient, booking: int, foreign_origin: str, path: str
):
    method = "POST" if path != "/booking/{id}" else "PUT"
    response = api.request.fetch(
        path.replace("{id}", str(booking)),
        method="OPTIONS",
        headers={
            "Origin": foreign_origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "content-type, authorization",
        },
    )
    assert cors_headers(response.headers) == {}


def test_response_to_foreign_origin_has_no_cors_headers(
    api: BookingClient, booking: int, foreign_origin: str
):
    response = api.request.get(f"/booking/{booking}", headers={"Origin": foreign_origin})
    assert response.ok
    assert cors_headers(response.headers) == {}


# --- in a real browser ------------------------------------------------------


def test_foreign_page_cannot_read_a_booking(foreign_page: Page, booking: int):
    result = browser_fetch(foreign_page, f"/booking/{booking}")
    assert result == {"blocked": True, "error": "TypeError"}


def test_foreign_page_cannot_update_a_booking_with_valid_credentials(
    foreign_page: Page, api: BookingClient, booking: int
):
    before = api.get_booking(booking).json()
    auth = BookingClient.basic_auth(config.API_USERNAME, config.API_PASSWORD)
    result = browser_fetch(
        foreign_page,
        f"/booking/{booking}",
        {
            "method": "PUT",
            "headers": {**auth, "Content-Type": "application/json", "Accept": "application/json"},
            "body": '{"firstname": "Hijacked", "lastname": "Booking", "totalprice": 1,'
            ' "depositpaid": false, "bookingdates": {"checkin": "2027-03-01",'
            ' "checkout": "2027-03-03"}}',
        },
    )
    assert result["blocked"], f"browser let the update through: {result}"
    assert api.get_booking(booking).json() == before


def test_foreign_page_cannot_delete_a_booking_with_valid_credentials(
    foreign_page: Page, api: BookingClient, booking: int
):
    auth = BookingClient.basic_auth(config.API_USERNAME, config.API_PASSWORD)
    result = browser_fetch(foreign_page, f"/booking/{booking}", {"method": "DELETE", "headers": auth})
    assert result["blocked"], f"browser let the delete through: {result}"
    assert api.get_booking(booking).status == 200


def test_simple_form_post_from_foreign_page_is_sent_but_unreadable(foreign_page: Page, api: BookingClient):
    """A form-encoded POST needs no preflight: the browser sends it and hides the
    answer ("opaque"). The booking exists anyway, found here by its unique name."""
    marker = f"Cors{uuid.uuid4().hex[:10]}"
    form = (
        f"firstname={marker}&lastname=Form&totalprice=99&depositpaid=true"
        "&bookingdates%5Bcheckin%5D=2027-04-01&bookingdates%5Bcheckout%5D=2027-04-02"
    )
    result = browser_fetch(
        foreign_page,
        "/booking",
        {
            "method": "POST",
            "mode": "no-cors",
            "headers": {"Content-Type": "application/x-www-form-urlencoded"},
            "body": form,
        },
    )
    assert result["type"] == "opaque" and result["status"] == 0 and result["body"] == ""

    created = api.list_bookings(firstname=marker).json()
    try:
        assert len(created) == 1, f"expected the form POST to create one booking, found {created}"
        assert api.get_booking(created[0]["bookingid"]).json()["lastname"] == "Form"
    finally:
        for entry in created:
            api.delete_booking(entry["bookingid"])
