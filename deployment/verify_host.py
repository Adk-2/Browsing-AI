"""Verify Linux/WSL loopback host-network deployment, then stop only owned services."""

import argparse
import json
import socket
import subprocess
import time
import urllib.request
from pathlib import Path
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--hold-seconds", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.hold_seconds <= 60:
        raise ValueError("Verification hold must be 0–60 seconds")
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError("Loopback port 8000 is already in use; refusing to disturb its owner")
    owner = "ww19-local-" + uuid4().hex[:12]
    command = ["docker", "compose", "-p", owner, "-f", "compose.local.yml"]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.perf_counter()
    try:
        subprocess.run([*command, "up", "-d", "--no-build", "--wait", "--wait-timeout", "60"], check=True)
        with opener.open("http://127.0.0.1:8000/health", timeout=3) as response:
            assert json.load(response)["model_mode"] == "offline"
        with opener.open("http://127.0.0.1:8000/", timeout=3) as response:
            assert b"/assets/" in response.read()
        for headers in ({"Origin": "https://attacker.invalid"}, {"Host": "bridge.invalid", "X-Forwarded-For": "127.0.0.1"}):
            try:
                opener.open(urllib.request.Request("http://127.0.0.1:8000/health", headers=headers), timeout=3)
                raise AssertionError("Host/origin boundary did not reject the request")
            except urllib.error.HTTPError as error:
                assert error.code == 403
        import fcntl
        import struct
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            interface = fcntl.ioctl(probe.fileno(), 0x8915, struct.pack('256s', b'eth0'))
        address = socket.inet_ntoa(interface[20:24])
        with socket.socket() as probe:
            probe.settimeout(2)
            assert probe.connect_ex((address, 8000)) != 0, "Application is reachable on a non-loopback interface"
        report = {"project": owner, "network_mode": "host", "host_loopback_http": True,
                  "external_interface_refused": True, "host_origin_checks": True,
                  "ready_seconds_including_health_interval": round(time.perf_counter()-started, 3)}
        print(json.dumps(report), flush=True)
        if args.output:
            args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
        if args.hold_seconds:
            time.sleep(args.hold_seconds)
    finally:
        subprocess.run([*command, "down", "--timeout", "45"], check=True)  # Retain owned history volume.


if __name__ == "__main__":
    main()
