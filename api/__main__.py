"""Run only on loopback, with one server process and access logging disabled."""

import uvicorn


def main() -> None:
    uvicorn.run(
        "api.main:app", host="127.0.0.1", port=8000, workers=1,
        reload=False, proxy_headers=False, access_log=False,
    )


if __name__ == "__main__":
    main()
