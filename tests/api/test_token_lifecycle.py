"""Token lifecycle tests: how `/auth` issues tokens and how strictly write
endpoints check them.

`test_authorization.py` asks "is a write without credentials refused?". This
module looks at the credentials themselves:

* Logging in must match the username and password exactly. Near misses (case,
  stray whitespace, missing fields) and injection payloads that bypass naive
  login code, such as MongoDB `$ne` operators, must never return a token.
* Every login issues a fresh token, and earlier tokens keep working, so two
  sessions of the same user can run side by side.
* A token is accepted only in the `token` cookie and only byte-for-byte: a
  truncated, extended or altered token, or the right token in the wrong place
  (another cookie, a query string, a custom header, a Bearer header), is
  refused, and the refused write must leave the booking unchanged.

What the API gets wrong is a strict xfail that asserts the correct behaviour:

* Bad credentials are answered with 200 OK and a `reason` field instead of
  401 Unauthorized, so a client checking status codes thinks it logged in.
* The token response has no `Cache-Control: no-store`, so a shared cache may
  keep a copy of a live credential (RFC 6749 section 5.1 requires no-store).
* Tokens are 15 hex characters, which can carry at most 60 bits of
  randomness; OWASP asks for at least 64 bits in a session identifier.
* The Basic auth scheme name is matched case-sensitively, so `basic ...` is
  refused although RFC 9110 says scheme names are case-insensitive.

Every booking a test creates is deleted by the `booking` fixture."""

import math
import re

import pytest
from playwright.sync_api import APIRequestContext

import config
from api import BookingClient

# Login bodies that must not produce a token. Each one is a near miss on the
# real credentials or a payload that fools login code which trusts JSON types.
REJECTED_LOGINS = {
    "username in another case": {"username": config.API_USERNAME.title(), "password": config.API_PASSWORD},
    "password in another case": {"username": config.API_USERNAME, "password": config.API_PASSWORD.upper()},
    "trailing space in username": {"username": f"{config.API_USERNAME} ", "password": config.API_PASSWORD},
    "leading space in password": {"username": config.API_USERNAME, "password": f" {config.API_PASSWORD}"},
    "missing password": {"username": config.API_USERNAME},
    "empty body": {},
    "credentials wrapped in arrays": {"username": [config.API_USERNAME], "password": [config.API_PASSWORD]},
    "NoSQL $ne operator": {"username": {"$ne": None}, "password": {"$ne": None}},
    "SQL comment in username": {"username": f"{config.API_USERNAME}' --", "password": ""},
}


def login_token(api_request: APIRequestContext) -> str:
    """Log in with a fresh client and return the token it was issued."""
    return BookingClient(api_request).login(config.API_USERNAME, config.API_PASSWORD)


def altered(token: str) -> str:
    """The same token with its last character swapped for a different one."""
    replacement = "0" if token[-1] != "0" else "1"
    return token[:-1] + replacement


# Ways of presenting a token that must be refused: (description, how to send it).
# Each callable gets the real token and returns (headers, query params).
MISPRESENTED_TOKENS = {
    "truncated token": lambda t: ({"Cookie": f"token={t[:-1]}"}, None),
    "token with an extra character": lambda t: ({"Cookie": f"token={t}0"}, None),
    "altered last character": lambda t: ({"Cookie": f"token={altered(t)}"}, None),
    "empty token cookie": lambda t: ({"Cookie": "token="}, None),
    "right token, wrong cookie name": lambda t: ({"Cookie": f"auth={t}"}, None),
    "token as a query parameter": lambda t: ({}, {"token": t}),
    "token in a custom header": lambda t: ({"token": t}, None),
    "token as a Bearer credential": lambda t: ({"Authorization": f"Bearer {t}"}, None),
}


# --- issuing tokens ----------------------------------------------------------


@pytest.mark.parametrize("case", REJECTED_LOGINS)
def test_inexact_or_injected_login_gets_no_token(api_request: APIRequestContext, case):
    response = api_request.post("/auth", data=REJECTED_LOGINS[case])

    body = response.json()
    assert "token" not in body, f"{case} was issued a token"
    assert body.get("reason") == "Bad credentials"


def test_each_login_issues_a_distinct_token(api_request: APIRequestContext):
    tokens = [login_token(api_request) for _ in range(5)]

    assert len(set(tokens)) == len(tokens), f"Tokens were reused: {tokens}"


def test_earlier_tokens_stay_valid_after_a_new_login(
    api_request: APIRequestContext, client: BookingClient, booking, booking_payload
):
    """Two sessions of one user must not log each other out."""
    first, second = login_token(api_request), login_token(api_request)

    for price, token in [(301, first), (302, second), (303, first)]:
        response = client.partial_update_booking(
            booking, {"totalprice": price}, auth={"Cookie": f"token={token}"}
        )
        assert response.status == 200, f"Token {token} stopped working"

    assert client.get_booking(booking).json() == {**booking_payload, "totalprice": 303}


# --- presenting tokens -------------------------------------------------------


@pytest.mark.parametrize("case", MISPRESENTED_TOKENS)
def test_token_must_be_exact_and_in_the_token_cookie(
    api_request: APIRequestContext, client: BookingClient, booking, booking_payload, case
):
    headers, params = MISPRESENTED_TOKENS[case](login_token(api_request))

    response = api_request.patch(
        f"/booking/{booking}", data={"totalprice": 1}, headers=headers, params=params
    )

    assert response.status == 403, f"{case} returned {response.status}"
    assert client.get_booking(booking).json() == booking_payload, f"{case} changed the booking"


def test_token_cookie_is_found_among_other_cookies(
    api_request: APIRequestContext, client: BookingClient, booking, booking_payload
):
    """Browsers send every cookie for the site in one header; the token must
    still be picked out of it."""
    cookie = f"theme=dark; token={login_token(api_request)}; lang=en"

    response = client.partial_update_booking(booking, {"totalprice": 77}, auth={"Cookie": cookie})

    assert response.status == 200
    assert client.get_booking(booking).json()["totalprice"] == 77


# --- tracked defects ---------------------------------------------------------


@pytest.mark.xfail(reason="Known defect: bad credentials return 200 OK instead of 401", strict=True)
def test_bad_credentials_return_401(api_request: APIRequestContext):
    response = BookingClient(api_request).create_token(config.API_USERNAME, "not-the-password")

    assert response.status == 401


@pytest.mark.xfail(
    reason="Known defect: token responses can be cached (no Cache-Control: no-store)", strict=True
)
def test_token_response_is_not_cacheable(api_request: APIRequestContext):
    response = BookingClient(api_request).create_token(config.API_USERNAME, config.API_PASSWORD)

    assert "no-store" in response.headers.get("cache-control", "")


@pytest.mark.xfail(reason="Known defect: 15 hex-character tokens carry at most 60 bits", strict=True)
def test_token_can_carry_at_least_64_bits(api_request: APIRequestContext):
    """A lower bound we can check from outside: the token's length and
    alphabet cap how much randomness it can hold, however it was generated."""
    token = login_token(api_request)
    alphabet = 16 if re.fullmatch(r"[0-9a-f]+", token) else 64

    assert len(token) * math.log2(alphabet) >= 64, f"{token!r} can hold at most {len(token) * 4} bits"


@pytest.mark.xfail(reason="Known defect: the Basic auth scheme name is case-sensitive", strict=True)
def test_basic_scheme_name_is_case_insensitive(client: BookingClient, booking):
    credentials = BookingClient.basic_auth(config.API_USERNAME, config.API_PASSWORD)["Authorization"]
    lowercase = {"Authorization": credentials.replace("Basic ", "basic ", 1)}

    assert client.partial_update_booking(booking, {"totalprice": 88}, auth=lowercase).status == 200
