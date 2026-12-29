"""Container-local readiness probe, with no proxy/environment inheritance."""

import json
import urllib.request


def main():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://127.0.0.1:8000/diagnostics/ready", timeout=2) as response:
        data = json.load(response)
        if response.status != 200 or data.get("ready") is not True:
            raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(1) from None
