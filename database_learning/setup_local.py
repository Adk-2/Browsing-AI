"""Create ignored local credentials once, without printing or rotating passwords."""

import secrets
from pathlib import Path


def main():
    directory = Path(__file__).resolve().parent.parent / ".local"
    directory.mkdir(exist_ok=True)
    passwords = {}
    for name in ("postgres", "redis"):
        path = directory / f"{name}-password.txt"
        if not path.exists():
            with path.open("xb") as output:
                output.write((secrets.token_urlsafe(24) + "\n").encode())
        passwords[name] = path.read_text().strip()
    environment = directory / "database.env"
    if not environment.exists():
        text = (
            "BROWSING_AI_POSTGRES_DSN=host=127.0.0.1 port=55432 dbname=browsing_ai "
            f"user=browsing_ai password={passwords['postgres']}\n"
            f"BROWSING_AI_REDIS_URL=redis://:{passwords['redis']}@127.0.0.1:56379/0\n"
        )
        with environment.open("xb") as output:
            output.write(text.encode())
    print("Local credential files are ready in ignored .local/. No existing files were overwritten.")


if __name__ == "__main__":
    main()
