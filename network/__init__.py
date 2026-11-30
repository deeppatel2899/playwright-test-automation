"""Network helpers for UI tests: record what the page requested, and decide
which requests belong to the app under test.

Sauce Demo's own code and assets come from its origin, while fonts and error
telemetry come from third parties. Tests treat the two differently: a failed
first-party request is a bug in the app, a failed third-party one is not, but
the app must keep working when third parties are unreachable."""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from playwright.sync_api import Page, Request, Response

import config

# How each engine reports a request the page itself abandoned, for example
# product images still loading when the user moves to the next screen. That is
# normal navigation, not a broken resource, so NetworkLog ignores it.
CANCELLATION_ERRORS = ("net::ERR_ABORTED", "NS_BINDING_ABORTED", "cancelled")


def is_cancellation(failure: str | None) -> bool:
    return (failure or "").strip() in CANCELLATION_ERRORS


def is_first_party(url: str, base_url: str = config.UI_BASE_URL) -> bool:
    """True when `url` is served from the same scheme, host and port as the app."""
    target, base = urlsplit(url), urlsplit(base_url)
    return (target.scheme, target.netloc) == (base.scheme, base.netloc)


@dataclass
class NetworkLog:
    """Collects first-party requests that failed: an HTTP 4xx/5xx response, or no
    response at all for a reason other than the page cancelling the request.

    Attach it before navigating, drive the page, then assert `failures` is empty.
    Each failure is a readable string, so the assertion message is the report."""

    base_url: str = config.UI_BASE_URL
    failures: list[str] = field(default_factory=list)

    def attach(self, page: Page) -> "NetworkLog":
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_request_failed)
        return self

    def _on_response(self, response: Response) -> None:
        if response.status >= 400 and is_first_party(response.url, self.base_url):
            self.failures.append(f"{response.status} {response.request.method} {response.url}")

    def _on_request_failed(self, request: Request) -> None:
        if is_first_party(request.url, self.base_url) and not is_cancellation(request.failure):
            self.failures.append(f"FAILED {request.method} {request.url}: {request.failure}")
