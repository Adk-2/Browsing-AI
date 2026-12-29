"""Measured local image build; never logs in, publishes, pushes or mounts app data."""

import argparse
import json
import os
import subprocess
from pathlib import Path
from time import perf_counter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("runtime", "tests"), default="runtime")
    parser.add_argument("--ca-file", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    tag = "webweaver:milestone19" if args.target == "runtime" else "webweaver-tests:milestone19"
    command = ["docker", "build", "--target", args.target, "--provenance=false", "-t", tag, "--progress", "plain"]
    if args.ca_file:
        command += ["--secret", f"id=trusted_ca,src={args.ca_file}"]
    command.append(".")
    started = perf_counter()
    subprocess.run(command, check=True, env={**os.environ, "BUILDX_GIT_INFO": "false"})
    elapsed = perf_counter()-started
    image = json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))[0]
    report = {"target": args.target, "elapsed_seconds": round(elapsed, 3), "image_id": image["Id"],
              "image_bytes": image["Size"], "result": "passed", "pushed": False}
    print(json.dumps(report))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
