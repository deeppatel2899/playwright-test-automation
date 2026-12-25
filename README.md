# Playwright Test Automation

[![tests](https://github.com/deeppatel2899/playwright-test-automation/actions/workflows/tests.yml/badge.svg)](https://github.com/deeppatel2899/playwright-test-automation/actions/workflows/tests.yml)

A UI and API test automation framework in **Python**, using **Playwright** and **pytest**.
It tests two public practice apps:

- **[Sauce Demo](https://www.saucedemo.com)**: an e-commerce store (login, catalog, cart, checkout)
- **[Restful Booker](https://restful-booker.herokuapp.com/apidoc/index.html)**: a hotel booking REST API (auth and full CRUD)

## What it shows

| Area | How |
|---|---|
| **Page Object Model** | Each screen is a class in `pages/`. Tests read like user stories and selectors live in one place. |
| **API client layer** | `api/booking_client.py` wraps the endpoints using Playwright's built-in `APIRequestContext`. No extra HTTP library is needed. |
| **Data-driven tests** | `pytest.mark.parametrize` covers login validation, checkout validation and all four sort orders. |
| **Fixtures and cleanup** | Fixtures log in, create bookings and delete them afterwards, so every test is independent. |
| **Contract tests** | JSON Schemas in `api/schemas.py` catch API changes such as a field changing type, going missing, or new fields appearing. |
| **Authorization tests** | `tests/api/test_authorization.py` sends PUT, PATCH and DELETE with no credentials, a forged token, a wrong Basic password and an unsupported Bearer scheme. Each must return 403 **and** leave the booking unchanged, since a 403 that still applies the write is a real security bug. Valid Basic auth and token reuse are covered too. |
| **Token lifecycle tests** | `tests/api/test_token_lifecycle.py` checks how `/auth` issues tokens and how strictly writes check them. Near-miss logins (case, whitespace, missing fields) and injection payloads such as a MongoDB `$ne` operator must get no token; every login gets a distinct token and earlier ones stay valid. A truncated, extended or altered token, or the real token in the wrong cookie, a query string, a custom header or a Bearer header, must be refused without changing the booking. Strict `xfail`s track bad credentials answered with 200 instead of 401, a cacheable token response (no `Cache-Control: no-store`), 15-hex-character tokens that can hold at most 60 bits, and a case-sensitive Basic scheme name. |
| **Input validation tests** | `tests/api/test_input_validation.py` checks that names in other scripts and with quotes or markup round-trip unchanged, optional fields stay optional, unknown fields such as `isAdmin` are dropped instead of stored, and malformed JSON gets a 400. Business rules the API does not enforce (checkout before checkin, negative or non-numeric prices, unparseable or impossible dates) are recorded as strict `xfail`s that state what the API actually stores. |
| **Content negotiation tests** | `tests/api/test_content_negotiation.py` sends the same booking as JSON, XML and form-urlencoded and reads it back as JSON and XML; every format must store the same record. Defects found this way are strict `xfail`s: XML responses labelled `text/html`, a create refused with 418 that is still stored, an unsupported Content-Type crashing with 500 instead of 415, and XML `false` stored as `true`. |
| **Search filter tests** | `tests/api/test_search_filters.py` checks the booking list's documented filters inside a guest name unique to each run, so other people's data on the shared API cannot leak in. Name filters must match exactly, unknown filters are ignored, deleted bookings drop out of results, and date filters are checked on both sides of each stay. Three gaps between the filters and their own docs are strict `xfail`s: `checkin` excludes a stay starting on the given date, `checkout` returns stays ending *before* the date instead of after, and a malformed date crashes with 500 instead of 400. |
| **HTTP semantics tests** | `tests/api/test_http_semantics.py` checks the protocol rules clients and caches depend on: HEAD mirrors GET's status and headers with no body, OPTIONS advertises exactly the methods each route serves and every advertised method is routed, a conditional GET with the current ETag returns 304, and an update changes the ETag so a stale copy is refreshed. Two defects are strict `xfail`s: unsupported methods return 404 instead of 405 Method Not Allowed, and every response leaks `X-Powered-By: Express`. |
| **Idempotency and concurrent writes** | `tests/api/test_idempotency.py` checks what happens when a request is retried or two clients edit one booking. Repeating a PUT, PATCH or DELETE must leave the same state (a repeated PUT even keeps the same ETag), while a retried POST is shown to create a duplicate. With two separately logged-in clients, PATCHes to different fields must both survive, and a PUT without a precondition is shown to be last-write-wins. The client sends `If-Match`, and a write with the current ETag must succeed; the API ignoring a stale ETag and applying the write instead of answering 412 Precondition Failed is a strict `xfail`. |
| **Accessibility checks** | `tests/ui/test_accessibility.py` scans login, inventory, cart and checkout with axe-core (WCAG 2.1 A/AA). Known issues live in `a11y/baseline.json`, so the build fails only on a NEW serious or critical violation. |
| **Visual regression** | `tests/ui/test_visual.py` compares login, inventory, product and cart screenshots with per-browser baselines in `visual/baselines/`. A light blur plus a per-pixel tolerance absorbs sub-pixel text rendering differences between machines, and a test proves the check still catches `problem_user`'s wrong product images. Failures save the actual and a red-highlighted diff image. |
| **Session and state** | `tests/ui/test_session.py` checks that every logged-in page redirects to login when there is no session, that logout clears the session cookie and the back button cannot restore it, that the cart survives a reload and a re-login, and that Reset App State clears the stored cart. Assertions cover both the UI and the underlying cookie and localStorage. |
| **Network interception** | `tests/ui/test_network.py` uses `page.route` to block every third-party request (fonts, error telemetry) and to make every product image return 404, and checks that a shopper can still log in and fill the cart. A `NetworkLog` in `network/` records first-party 4xx/5xx responses and failed requests through a full purchase, ignoring requests the browser cancels on navigation, so a broken asset fails the build even when the page looks fine. |
| **JavaScript errors** | `tests/ui/test_js_errors.py` attaches a `JsErrorLog` (`js_errors/`) before login and requires a full shopping trip to finish with no uncaught exception, alert or crash report. The built-in `error_user`, whose clicks throw with no message on screen, proves the monitor works: each failed Add to cart must be caught, must leave the button, badge and stored cart in agreement, and must send exactly one crash report (answered locally with `page.route`, so no fake crashes reach the vendor). Three `error_user` defects are strict `xfail`s: Remove does nothing in the catalog, checkout accepts a missing last name, and Finish never places the order. |
| **Performance budgets** | `tests/ui/test_performance.py` reads the browser's own Performance APIs instead of timing clicks from the runner. Navigation Timing must keep the login page's first byte, DOMContentLoaded and load under budget; a buffered `PerformanceObserver` installed with `add_init_script` must report Largest Contentful Paint under 2.5 s and, in Chromium, Cumulative Layout Shift under 0.1 on the products page. Resource Timing caps first-party JavaScript at 300 KB over the wire and requires scripts and stylesheets to arrive compressed. Completed network requests must not include any asset downloaded twice. Product thumbnails being 640px files shown at about 160px is a strict `xfail`. |
| **Client-side security** | `tests/ui/test_client_security.py` checks what the store trusts the browser with. Typed markup and script in the login and checkout forms must never run (no dialog, no injected handler fires), the password field must be masked, the session cookie must expire within an hour, and a hand-made session cookie for an unknown or locked-out user must be turned away. Six gaps are strict `xfail`s: a forged cookie for a real user opens the store without a password, the cookie is readable from JavaScript and lacks `Secure`, any site can frame the store (clickjacking, proven with a local attacker page served by `page.route`), a stored product id missing from the catalog inflates the cart badge, and a corrupt stored cart blanks the whole page. |
| **Multiple tabs and history** | `tests/ui/test_multi_tab.py` opens extra tabs in the same browser context, a second context, and presses Back. A tab opened later must show the current cart, a stale tab must catch up when it navigates, and a write from a stale tab must merge with the stored cart rather than overwrite it, so neither an add nor a removal made in another tab is lost. Logging out in one tab must end the session in all of them, and a separate browser context must share neither the session nor the cart. Two gaps are strict `xfail`s: an idle tab's cart badge stays stale because the store ignores storage events, and Back after an order reopens the overview with an active Finish button for a $0.00 order. |
| **Offline and dropped connections** | `tests/ui/test_offline.py` cuts the browser context off with `context.set_offline(True)` after the first load. A full purchase must still complete with no connection, since routing, the cart and checkout run in the browser; cart changes made offline must still be there after reconnecting and reloading; and a navigation that failed offline must not break the session once the network returns. Login is shown to be decided in the browser: offline, a wrong password is still rejected and the right one still gets in, so the server never sees a failed login. One gap is a strict `xfail`: the store ships no service worker, so a reload while offline shows the browser's error page instead of the store. |
| **Display preferences** | `tests/ui/test_display_preferences.py` checks the WCAG rules that depend on how a page reacts to the user's own settings, which axe-core cannot see. At 320 CSS px wide (a 1280px window at 400% zoom) no page may scroll sideways or cut text off, and the login form must still work (SC 1.4.10). With the SC 1.4.12 text-spacing overrides injected, no element may clip its text; a control test squeezes product names behind an ellipsis to prove the check fails when it should. With forced colours emulated, the header's menu and cart icons must keep 3:1 contrast (SC 1.4.11), measured from screenshot pixels by `a11y/display.py` because both icons are images. With `prefers-reduced-motion: reduce` the menu must still open, close and log out. Three gaps are strict `xfail`s: both header icons fall to about 1.3:1 in a dark high-contrast theme, Firefox drops the cart icon entirely in any high-contrast theme because it is a CSS background image, and the menu keeps its 0.5 s slide animation when reduced motion is requested. |
| **Locale and time zone** | `tests/ui/test_locale.py` opens fresh browser contexts with a different `locale` and `timezone_id` (German, Turkish, Arabic, Hindi and Japanese browsers), which changes `navigator.language`, the `Accept-Language` header and the `Intl` defaults the way a real visitor's browser would. Displayed prices, all four sort orders and the checkout subtotal, tax and total must match an en-US shopper's exactly, and prices must stay in the store's `$29.99` format; this catches a stray `toLocaleString()` or `localeCompare` that would turn prices into `29,99 $` or reorder names under Turkish casing rules. Each context first proves the setting took effect, comparing the zone by UTC offset because browsers may report an alias such as `Asia/Calcutta`. Checkout must accept names in accented Latin, Japanese and Arabic and non-US postal codes. With `page.clock` pinned to 11:00 UTC on 31 December, the footer must show 2027 in Kiritimati (UTC+14) and 2026 in Pago Pago (UTC-11), since the copyright year is rendered from the visitor's local clock. |
| **Form input** | `tests/ui/test_form_input.py` fills the login and checkout forms the way browsers and people do, not one key press at a time. Values are set the way autofill sets them (the native `value` setter plus `input`/`change` events, no keystrokes) and must still log in and complete an order, which catches controlled inputs that only listen for key events. Both login fields must accept paste (WCAG 2.2 SC 3.3.8), the password must stay masked, and a rejected submit must keep what the shopper already typed. Three gaps are strict `xfail`s: no input declares an `autocomplete` token (SC 1.3.5), a checkout field containing only spaces passes the required-field check, and a username with a trailing space from a paste is rejected instead of trimmed. |
| **Printing** | `tests/ui/test_print.py` checks the receipt a shopper prints or saves as PDF from the checkout overview and confirmation page. With print media emulated (Chromium and Firefox), the order lines, payment and shipping details and the totals must still render with the same amounts as on screen, and nothing may run past the printable width of an A4 sheet. In Chromium the overview is printed to a real A4 PDF, read back with `pypdf`, and must contain both products and the total on its first sheet. The store has no print stylesheet, so two gaps are strict `xfail`s: Finish/Cancel, the menu button and the cart icon are printed, and they push a two-item overview onto a second sheet. |
| **Page metadata** | `tests/ui/test_page_metadata.py` checks what lives in `<head>` and the files beside it: every page declares `lang`, UTF-8, a mobile viewport and a description; the favicon and touch icon decode as real images (read with Pillow); the web app manifest parses, its `start_url` opens the store inside its `scope`, and every icon matches its declared size and type, including the 192 and 512 px icons Chromium needs to offer installation; and `noindex` is set while robots.txt still lets crawlers read it. Three gaps are strict `xfail`s: every page is titled "Swag Labs" (WCAG 2.4.2), the HTML `theme-color` disagrees with the manifest, and valid deep links such as `/cart.html` answer HTTP 404 before a redirect script loads the app. |
| **Cross-origin access** | `tests/ui/test_cross_origin.py` checks what a web page on another site can do with the booking API. Over HTTP, neither a plain request nor a CORS preflight from a foreign origin gets any `Access-Control-Allow-*` header. In real Chromium and Firefox, a page served from a local foreign origin cannot read a booking, and cannot update or delete one even with valid Basic credentials; each booking is read back through the API to prove it is unchanged. A form-encoded POST still creates a booking with an opaque response, which shows that CORS hides answers but does not block simple writes. The page comes from a local HTTP server, not `page.route`: with interception on, Playwright answers preflights itself in Chromium, and the blocked PUT and DELETE would reach the API. |
| **Screen reader view** | `tests/ui/test_screen_reader.py` checks the accessibility tree that screen readers read, using Playwright ARIA snapshots (`to_match_aria_snapshot`) written from a user's point of view. The login and checkout forms must be announced by name with labelled fields, validation errors must be live alerts that can be dismissed, the cart button's accessible name must track the item count on every add and remove, the side menu must leave the tree when closed, and the sort combobox must expose its options and current selection. axe-core cannot judge whether the tree makes sense, so four gaps are strict `xfail`s: invalid fields are not marked `aria-invalid`, every product is announced twice (image and title are separate controls with the same name), the menu icon is exposed as an image, and the cart has column headers but no list or table semantics. |
| **URL tampering** | `tests/ui/test_url_tampering.py` covers what a logged-in user reaches by editing the address bar instead of clicking. Loosely formatted product ids (`04`, a leading space, `4.5`, a repeated `id` parameter) must still open product 4 and never a different product; text, negative, empty and missing ids must show the not-found page; mistyped paths must answer a real HTTP 404 rather than a soft 404; and unknown query parameters or fragments must not change the catalog or its order. Three ways the URL lets a user break the flow are strict `xfail`s: the not-found page can be added to the cart, so the badge counts an item the cart never lists; the order overview opens without customer details, skipping step one; and the confirmation page thanks the user for an order that was never placed. |
| **Rapid clicks** | `tests/ui/test_rapid_clicks.py` covers impatient users who double-click out of habit or hammer a slow button. Clicking down the whole catalog with no pause must add all six products exactly once, double-click login must sign in cleanly, and double-clicking Checkout, Continue and Finish must stop at every step (the overview is never skipped) and place one order. Sauce Demo's cart buttons toggle in place, so four cases are strict `xfail`s: a double-click on Add to cart (products page and product page) adds the item and removes it again, a double-click on Remove puts it straight back, and a double-click on Remove in the cart also deletes the next row, which moves up under the pointer. |
| **Data consistency** | `tests/ui/test_product_details.py` checks that every product's detail page shows the same name, description and price as the catalog, that the cart badge and Add/Remove buttons stay in sync between the two pages, that an unknown product id shows a not-found page, and that buying the whole catalog is charged the listed prices plus 8% tax. |
| **Mobile and touch** | `tests/ui/test_mobile.py` reruns key journeys on an emulated Pixel 7 (412px viewport, mobile user agent, touch) by overriding pytest-playwright's `browser_context_args` for that module only. It completes a purchase and a logout using `tap()` alone, checks that no page scrolls sideways, that the catalog collapses to one column and the side menu goes full width, and that header and catalog controls meet WCAG 2.5.8's 24x24 px minimum touch target. The 20x20 px menu button is tracked as a known defect. |
| **Keyboard-only navigation** | `tests/ui/test_keyboard.py` drives the store with Tab, Enter, Space, arrow keys and Escape only (WCAG 2.1.1 and 2.4.3). A `Keyboard` helper in `pages/keyboard.py` presses Tab until the browser reports the target as focused, and never calls `focus()`, so an element Tab cannot reach fails the test. It covers login, the catalog's tab order against its visual order, adding to the cart with Enter and Space, sorting with arrow keys, opening and closing the menu, and a full checkout without a click. Three keyboard defects are tracked: the header cart link is not focusable, focus drops to the page body after Add to cart, and Enter in the checkout form triggers Cancel because Cancel is the form's default submit button. |
| **Flow exits** | `tests/ui/test_cart_navigation.py` covers every way out of the purchase flow: removing items on the cart page, Continue Shopping, Cancel on both checkout steps, and Back Home after an order. Each must leave the cart exactly as the shopper left it: cancelling never places the order, and finishing always empties the cart. Checking out an empty cart is tracked as a known defect with a strict `xfail`. |
| **Known-defect tracking** | Strict `xfail`s record real bugs, such as the API returning 500 instead of 400, 405 instead of 404 for a deleted booking, Reset App State leaving stale "Remove" buttons, and an empty cart being accepted at checkout, an undersized menu button on phones, and checkout controls that keyboard users cannot reach or that cancel the order on Enter, booking date filters that contradict the API docs, and stale `If-Match` writes that overwrite another client's change. The suite flags each one if the bug is ever fixed. |
| **Cross-browser** | CI runs the UI suite on Chromium and Firefox in parallel with `pytest-xdist`. |
| **Debuggability** | Failed UI tests keep a Playwright trace and a screenshot. Every run publishes an HTML report. |
| **Allure reporting** | CI merges the API job and both browser jobs into one Allure report. Tests are grouped by layer and feature, failed UI tests carry a screenshot and the URL, and failures are sorted into categories (product defect, a11y regression, visual regression, contract break, timeout, known defect) by `reporting/categories.json`. |
| **CI/CD** | GitHub Actions runs lint, API and UI jobs on every push and PR, plus a daily scheduled run. |

## Project layout

```
pages/            Page objects (login, inventory, product, cart, checkout), the side menu component and a Tab-only keyboard driver
api/              Restful Booker API client
a11y/             axe-core scanner, the accessibility baseline and display-preference measurements
visual/           Screenshot comparison and per-browser baselines
network/          Request recording and first-party checks for network tests
js_errors/        Uncaught exception and alert recording
reporting/        Allure labels, environment info and failure categories
tests/ui/         Browser tests
tests/api/        API tests
config.py         URLs and credentials, all overridable with env vars
.github/workflows CI pipeline
```

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

pytest                      # everything
pytest -m smoke             # quick smoke subset
pytest -m api               # API tests only
pytest -m ui --headed       # watch the browser
pytest -m ui --browser firefox -n 4 --html=reports/report.html --self-contained-html
```

To build the Allure report locally (needs Java):

```bash
pytest --alluredir=allure-results
npx allure-commandline generate allure-results --clean --single-file -o allure-report
```

In CI, download the `allure-report` artifact and open `index.html`.

After an intended UI change, re-record the visual baselines for each browser and review the PNGs before committing:

```bash
pytest -m visual --browser chromium --update-snapshots
pytest -m visual --browser firefox --update-snapshots
```

To point the suite at another environment, set `UI_BASE_URL` or `API_BASE_URL`.

To debug a failure, download the CI artifact and open the trace:

```bash
playwright show-trace test-results/<test-name>/trace.zip
```

## Roadmap

- [x] Visual regression checks against per-browser baselines (`tests/ui/test_visual.py`)
- [x] Accessibility checks with axe-core, gated on a baseline (`tests/ui/test_accessibility.py`)
- [x] JSON schema validation for API responses (`api/schemas.py`)
- [x] Faulty-user tests: login time budget and tracked defects (`tests/ui/test_problem_users.py`)
- [x] Allure reporting with failure categories (`reporting/`)
- [x] Session and state tests: auth guards, logout, cart persistence, reset (`tests/ui/test_session.py`)
- [x] Authorization tests: rejected writes must not change data (`tests/api/test_authorization.py`)
- [x] Network interception: third-party outages, failed images, first-party request health (`tests/ui/test_network.py`)
- [x] Product detail consistency: catalog vs detail page, shared cart state, checkout totals (`tests/ui/test_product_details.py`)
- [x] Cart and checkout exits: remove, continue shopping, cancel at each step, empty-cart defect (`tests/ui/test_cart_navigation.py`)
- [x] Input validation: text round-trips, unknown fields dropped, unenforced business rules tracked as defects (`tests/api/test_input_validation.py`)
- [x] Mobile and touch: emulated phone, tap-only purchase, responsive layout, touch target sizes (`tests/ui/test_mobile.py`)
- [x] Keyboard-only navigation: tab order, Enter/Space/arrow/Escape, checkout without a mouse, focus defects (`tests/ui/test_keyboard.py`)
- [x] Content negotiation: JSON, XML and form bodies, Accept handling, refused writes with side effects (`tests/api/test_content_negotiation.py`)
- [x] Search filters: name and date filters checked against the API docs, documented-behaviour gaps tracked (`tests/api/test_search_filters.py`)
- [x] HTTP semantics: HEAD/OPTIONS consistency, ETag revalidation, 405 handling and header disclosure (`tests/api/test_http_semantics.py`)
- [x] JavaScript errors: clean shopping trip, silent failures caught and contained, crash reporting (`tests/ui/test_js_errors.py`)
- [x] Idempotency and concurrent writes: retried requests, two-client edits, `If-Match` lost-update protection (`tests/api/test_idempotency.py`)
- [x] Performance budgets: navigation timing, LCP and CLS, JavaScript weight, compression, oversized images (`tests/ui/test_performance.py`)
- [x] Client-side security: injected input never executed, forgeable session cookie, clickjacking, tampered cart storage (`tests/ui/test_client_security.py`)
- [x] Multiple tabs and history: shared cart across tabs, stale-tab writes merge, logout everywhere, isolated contexts, Back after an order (`tests/ui/test_multi_tab.py`)
- [x] Offline and dropped connections: purchase with no network, offline cart changes survive reconnecting, recovery after a failed reload, in-browser login, no offline fallback (`tests/ui/test_offline.py`)
- [x] Display preferences: reflow at 400% zoom, text-spacing overrides, header icon contrast in high-contrast themes, reduced motion (`tests/ui/test_display_preferences.py`)
- [x] Locale and time zone: prices, sorting and totals unchanged in five browser locales, international checkout details, local year across the date line (`tests/ui/test_locale.py`)
- [x] Form input: autofill without keystrokes, paste into login fields, values kept after errors, `autocomplete` tokens and whitespace-only fields tracked (`tests/ui/test_form_input.py`)
- [x] Printing: order overview and confirmation under print media, A4 width, PDF receipt read back with `pypdf`, printed controls and extra sheets tracked (`tests/ui/test_print.py`)
- [x] Screen reader view: ARIA snapshots of forms, alerts, cart count, side menu and sort control; missing `aria-invalid`, duplicate product controls and list-less cart tracked (`tests/ui/test_screen_reader.py`)
- [x] URL tampering: lenient and malformed product ids, real 404s for mistyped paths, ignored query strings; phantom not-found cart item, skippable customer details and unearned order confirmation tracked (`tests/ui/test_url_tampering.py`)
- [x] Rapid clicks: fast clicks add every product once, double-clicks move through checkout one step at a time; toggling cart buttons and a cart row that slides under the second click tracked (`tests/ui/test_rapid_clicks.py`)
- [x] Token lifecycle: exact-match login, injection payloads, distinct concurrent tokens, tokens refused outside the `token` cookie; 200 on bad credentials, cacheable tokens, 60-bit tokens and case-sensitive Basic scheme tracked (`tests/api/test_token_lifecycle.py`)
- [x] Page metadata: language, viewport, icons and web app manifest checked, `noindex` visible to crawlers; identical page titles, mismatched `theme-color` and 404 status on valid deep links tracked (`tests/ui/test_page_metadata.py`)
- [x] Cross-origin access: no CORS grants for foreign origins, browser-blocked reads, updates and deletes verified against the API, simple form POSTs shown to bypass CORS (`tests/ui/test_cross_origin.py`)
