"""Run only dedicated disposable database services; existing databases are untouched."""

import json
import os
import secrets
import subprocess
from time import perf_counter
from uuid import uuid4


def main():
    owner = "ww19-db-" + uuid4().hex[:12]
    environment = {**os.environ, "WEBWEAVER_TEST_PASSWORD": secrets.token_hex(24)}
    command = ["docker", "compose", "-p", owner, "-f", "compose.database-tests.yml"]
    started = perf_counter()
    try:
        subprocess.run([*command, "up", "-d", "--wait", "--wait-timeout", "60", "postgres", "redis"],
                       env=environment, check=True)
        result = subprocess.run([*command, "run", "--rm", "--no-deps", "checks"], env=environment)
        print(json.dumps({"project": owner, "exit_code": result.returncode,
                          "elapsed_seconds": round(perf_counter()-started, 3), "existing_services_changed": False}))
        if result.returncode:
            raise SystemExit(result.returncode)
    finally:
        # Only this freshly generated project, with tmpfs data and no named volume.
        subprocess.run([*command, "down", "--timeout", "20"], env=environment, check=True)


if __name__ == "__main__":
    main()
