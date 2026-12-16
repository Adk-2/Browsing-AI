import sys

from playwright.sync_api import sync_playwright


def visit_website(url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            context = browser.new_context()
            try:
                page = context.new_page()
                response = page.goto(url)
                return {
                    "title": page.title(),
                    "final_url": page.url,
                    "status_code": response.status if response else None,
                    "body_text": page.locator("body").inner_text(),
                }
            finally:
                context.close()
        finally:
            browser.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    url = input("Enter a website URL: ")
    result = visit_website(url)
    print(result)


if __name__ == "__main__":
    main()
