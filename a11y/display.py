"""Measurements for display-preference tests: what a page looks like to someone
who zooms in, widens text spacing, turns on a high-contrast theme or asks for
less motion.

Each helper reads the rendered page (layout boxes, computed styles or pixels)
rather than the stylesheet, so it checks what the user actually sees."""

import io

from PIL import Image
from playwright.sync_api import Locator, Page

# WCAG 2.1 SC 1.4.12 (Text Spacing, AA): content must survive these overrides.
TEXT_SPACING_CSS = """
* {
  line-height: 1.5 !important;
  letter-spacing: 0.12em !important;
  word-spacing: 0.16em !important;
}
p { margin-bottom: 2em !important; }
"""

# Elements that hold their own text (not just children that do), are rendered,
# and cut off what does not fit. Those are the ones that can hide text.
_CLIPPED_TEXT_JS = """() => {
  const clipped = [];
  for (const el of document.querySelectorAll('body *')) {
    const ownText = [...el.childNodes]
      .filter(n => n.nodeType === Node.TEXT_NODE)
      .map(n => n.textContent.trim())
      .join(' ');
    if (!ownText || el.getClientRects().length === 0) continue;
    const style = getComputedStyle(el);
    const clipsX = ['hidden', 'clip'].includes(style.overflowX) || style.textOverflow === 'ellipsis';
    const clipsY = ['hidden', 'clip'].includes(style.overflowY);
    // 1px of slack absorbs sub-pixel rounding between scroll and client sizes.
    const cutX = clipsX && el.scrollWidth > el.clientWidth + 1;
    const cutY = clipsY && el.scrollHeight > el.clientHeight + 1;
    if (cutX || cutY) {
      const classes = (el.getAttribute('class') || '').trim();
      clipped.push(`${el.tagName.toLowerCase()}.${classes}: "${ownText.slice(0, 40)}"`);
    }
  }
  return clipped;
}"""


def horizontal_overflow(page: Page) -> int:
    """How many CSS pixels the page is wider than the viewport (0 = no sideways scroll)."""
    return page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")


def apply_text_spacing(page: Page):
    page.add_style_tag(content=TEXT_SPACING_CSS)


def clipped_text(page: Page) -> list[str]:
    """Every element whose own text is cut off by `overflow: hidden`, `clip` or an ellipsis."""
    return page.evaluate(_CLIPPED_TEXT_JS)


def transition_seconds(locator: Locator) -> float:
    """The longest CSS transition on an element, in seconds."""
    durations = locator.evaluate("el => getComputedStyle(el).transitionDuration")  # e.g. "0.5s, 200ms"
    return max(_seconds(d.strip()) for d in durations.split(","))


def _seconds(css_time: str) -> float:
    if css_time.endswith("ms"):
        return float(css_time[:-2]) / 1000
    return float(css_time[:-1])


def _luminance(rgb: tuple[int, int, int]) -> float:
    """WCAG relative luminance of an sRGB colour."""

    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def icon_contrast(locator: Locator) -> float:
    """Contrast ratio between an icon and the background it sits on, from pixels.

    The background is the most common colour in the element's screenshot; the
    icon is whichever pixel differs from it most. Icons drawn as images or CSS
    backgrounds have no `color` to read, so pixels are the only reliable source,
    and this is what WCAG 1.4.11 (Non-text Contrast) asks to be at least 3:1."""
    image = Image.open(io.BytesIO(locator.screenshot())).convert("RGB")
    counts = image.getcolors(maxcolors=image.width * image.height)
    background = _luminance(max(counts)[1])
    icon = max((_luminance(colour) for _, colour in counts), key=lambda lum: abs(lum - background))
    lighter, darker = max(background, icon), min(background, icon)
    return (lighter + 0.05) / (darker + 0.05)
