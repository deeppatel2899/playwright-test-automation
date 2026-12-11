"""Thin client for the Restful Booker API, built on Playwright's APIRequestContext.

Tests talk to this class instead of raw URLs, so an endpoint change is a
one-line fix here rather than a hunt through every test."""

import base64

from playwright.sync_api import APIRequestContext, APIResponse


class BookingClient:
    def __init__(self, request: APIRequestContext):
        self.request = request
        self._token: str | None = None

    # --- auth -------------------------------------------------------------
    def create_token(self, username: str, password: str) -> APIResponse:
        return self.request.post("/auth", data={"username": username, "password": password})

    def login(self, username: str, password: str) -> str:
        response = self.create_token(username, password)
        token = response.json().get("token")
        if not token:
            raise RuntimeError(f"Auth failed: {response.text()}")
        self._token = token
        return token

    @staticmethod
    def basic_auth(username: str, password: str) -> dict:
        """The API's documented alternative to the token cookie."""
        encoded = base64.b64encode(f"{username}:{password}".encode()).decode()
        return {"Authorization": f"Basic {encoded}"}

    def _auth_headers(self, auth: dict | None = None, if_match: str | None = None) -> dict:
        """Headers for a write call: the logged-in token cookie by default, or
        `auth` exactly as given, so tests can send no or forged credentials.
        `if_match` adds an HTTP precondition: only write if the booking's
        current ETag is still this one."""
        if auth is not None:
            headers = dict(auth)
        elif not self._token:
            raise RuntimeError("Call login() before using endpoints that need auth")
        else:
            headers = {"Cookie": f"token={self._token}"}
        if if_match is not None:
            headers["If-Match"] = if_match
        return headers

    # --- bookings ---------------------------------------------------------
    def ping(self) -> APIResponse:
        return self.request.get("/ping")

    def list_bookings(self, **filters) -> APIResponse:
        return self.request.get("/booking", params=filters or None)

    def get_booking(self, booking_id: int, accept: str | None = None) -> APIResponse:
        headers = {"Accept": accept} if accept else None
        return self.request.get(f"/booking/{booking_id}", headers=headers)

    def create_booking(self, booking: dict, accept: str | None = None) -> APIResponse:
        headers = {"Accept": accept} if accept else None
        return self.request.post("/booking", data=booking, headers=headers)

    def create_booking_raw(
        self, body: str, content_type: str, accept: str = "application/json"
    ) -> APIResponse:
        """POST a pre-encoded body (XML, plain text, ...) with explicit media types."""
        return self.request.post(
            "/booking", data=body, headers={"Content-Type": content_type, "Accept": accept}
        )

    def create_booking_form(self, fields: dict) -> APIResponse:
        """POST as application/x-www-form-urlencoded; nested keys use `a[b]` notation."""
        return self.request.post("/booking", form=fields)

    def update_booking(
        self, booking_id: int, booking: dict, auth: dict | None = None, if_match: str | None = None
    ) -> APIResponse:
        headers = self._auth_headers(auth, if_match)
        return self.request.put(f"/booking/{booking_id}", data=booking, headers=headers)

    def partial_update_booking(
        self, booking_id: int, fields: dict, auth: dict | None = None, if_match: str | None = None
    ) -> APIResponse:
        headers = self._auth_headers(auth, if_match)
        return self.request.patch(f"/booking/{booking_id}", data=fields, headers=headers)

    def partial_update_booking_form(self, booking_id: int, fields: dict) -> APIResponse:
        return self.request.patch(f"/booking/{booking_id}", form=fields, headers=self._auth_headers())

    def delete_booking(self, booking_id: int, auth: dict | None = None) -> APIResponse:
        return self.request.delete(f"/booking/{booking_id}", headers=self._auth_headers(auth))
