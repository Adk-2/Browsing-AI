import json
import re
from urllib.parse import urljoin

from playwright.sync_api import Locator, Page, TimeoutError as PlaywrightTimeoutError


NAVIGATION_TIMEOUT_MS = 10_000
ACTION_TIMEOUT_MS = 5_000


class BrowserEngine:
    """Interact with pages using an existing Playwright page."""

    # Receives and stores a Playwright page
    def __init__(self, page: Page) -> None:
        self.page = page

    # Opens a URL and returns navigation information.
    def navigate(self, url: str) -> dict[str, str | int | bool | None]:
        """Navigate to a URL and report the resulting page details."""
        try:
            response = self.page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return self._navigation_info(status_code=None, timed_out=True)

        return self._navigation_info(
            status_code=response.status if response is not None else None,
            timed_out=False,
        )

    # Extracts visible body text.
    def read_page(self) -> str:
        """Return the visible text from the current page body."""
        return self.page.locator("body").inner_text()

    # Clicks a webpage element.
    def click(self, selector: str) -> bool:
        """Click the first element matched by a CSS or Playwright selector.

        Args:
            selector: A CSS selector or Playwright selector such as
                ``role=button[name="Search"]``.

        Returns:
            ``True`` if the click completes, or ``False`` if it times out.

        Invalid selectors and other Playwright errors are raised to the caller.
        """
        try:
            self._locator(selector).click(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return False
        return True

    # Fills a webpage element (like the text box of a form and so on)
    def fill(self, selector: str, text: str) -> bool:
        """Fill the first element matched by a CSS or Playwright selector.

        Args:
            selector: A CSS selector or Playwright selector such as
                ``placeholder=Search the local demo``.
            text: The text to enter into the matched input or editable element.

        Returns:
            ``True`` if filling completes, or ``False`` if it times out.

        Invalid selectors, non-editable elements, and other Playwright errors
        are raised to the caller.
        """
        try:
            self._locator(selector).fill(text, timeout=ACTION_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return False
        return True

    # Converts a selector into a Playwright locator. (like a CSS selector or a placeholder selector)
    def _locator(self, selector: str) -> Locator:
        """Resolve placeholder selectors through Playwright's dedicated API."""
        if selector.startswith("placeholder="):
            return self.page.get_by_placeholder(selector[len("placeholder=") :])
        return self.page.locator(selector)

    # Extracts links and resolves their URLs.
    def get_links(self) -> list[dict[str, str]]:
        """Return visible link text and absolute URLs for anchors with an href.

        The result is a list of dictionaries with ``text`` and ``url`` keys.
        Relative href values are resolved against the current page URL.
        """
        links: list[dict[str, str]] = []
        for link in self.page.locator("a[href]").all():
            href = link.get_attribute("href", timeout=ACTION_TIMEOUT_MS)
            if href is not None:
                links.append(
                    {
                        "text": link.inner_text(timeout=ACTION_TIMEOUT_MS).strip(),
                        "url": urljoin(self.page.url, href),
                    }
                )
        return links

    # Discovers visible, enabled interactive controls.
    def describe_interactive_elements(self) -> list[dict[str, object]]:
        """Describe visible interactive controls and selectors usable for them."""
        controls = self.page.locator(
            "input, button, select, textarea, a[href], "
            "[role=button], [role=link], [role=textbox], [role=searchbox], "
            "[role=checkbox], [role=radio], [role=combobox]"
        )
        elements: list[dict[str, object]] = []
        for index in range(controls.count()):
            control = controls.nth(index)
            if not control.is_visible() or not control.is_enabled():
                continue

            snapshot = control.aria_snapshot().splitlines()[0]
            match = re.match(r'^- ([^\s]+)(?: "((?:[^"\\]|\\.)*)")?', snapshot)
            if match is None:
                continue
            role = match.group(1)
            name = (
                json.loads(f'"{match.group(2)}"')
                if match.group(2) is not None
                else None
            )
            placeholder = control.get_attribute("placeholder")
            selectors = self._usable_selectors(control, role, name, placeholder)
            elements.append(
                {
                    "role": role,
                    "accessible_name": name,
                    "placeholder": placeholder,
                    "selector": selectors[0] if selectors else None,
                    "selectors": selectors,
                }
            )
        return elements

    def _usable_selectors(
        self,
        control: Locator,
        role: str,
        name: str | None,
        placeholder: str | None,
    ) -> list[str]:
        """Return unique selectors that resolve to this visible control."""
        candidates: list[str] = []
        element_id = control.get_attribute("id")
        if element_id:
            candidates.append(
                control.evaluate("(element) => `#${CSS.escape(element.id)}`")
            )
        if placeholder:
            candidates.append(f"placeholder={placeholder}")
        if name:
            candidates.append(f"role={role}[name={json.dumps(name)}]")

        selectors: list[str] = []
        for candidate in candidates:
            if candidate in selectors:
                continue
            if self._locator(candidate).count() == 1:
                selectors.append(candidate)
        return selectors

    def _navigation_info(
        self, status_code: int | None, timed_out: bool
    ) -> dict[str, str | int | bool | None]:
        return {
            "final_url": self.page.url,
            "title": self.page.title(),
            "status_code": status_code,
            "timed_out": timed_out,
        }
