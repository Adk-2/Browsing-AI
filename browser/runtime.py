"""Trusted local browser selection; permissions and launch budgets are unchanged."""

import os


def browser_launch_options(*, headless=True):
    browser = os.getenv("WEBWEAVER_BROWSER", "chrome")
    if browser not in {"chrome", "chromium"}:
        raise ValueError("WEBWEAVER_BROWSER must be chrome or chromium")
    options = {"headless": headless}
    if browser == "chrome":
        options["channel"] = "chrome"
    return options
