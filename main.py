from playwright.sync_api import sync_playwright

from browser import BrowserEngine


def main() -> None:
    """Run an interactive browsing session using one Chrome instance."""
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=False)
            try:
                context = browser.new_context()
                try:
                    page = context.new_page()
                    engine = BrowserEngine(page)

                    while True:
                        url = input(
                            "Enter a website URL (or 'quit' to exit): "
                        ).strip()
                        if url.lower() in {"quit", "exit", "q"}:
                            break
                        if not url:
                            continue

                        navigation = engine.navigate(url)
                        print(navigation)
                        if navigation["timed_out"]:
                            print("Navigation timed out. You can try another URL.")
                            continue

                        print("\nPage text:")
                        print(engine.read_page())
                finally:
                    context.close()
            finally:
                browser.close()
    except KeyboardInterrupt:
        print("\nBrowsing session ended.")


if __name__ == "__main__":
    main()
