"""Host-side Docker smoke orchestration. No Docker socket enters a container.

Creates a new uniquely named project, verifies real HTTP/browser execution and
history across container recreation, then removes only its containers. Its owned
history volume is deliberately retained. No prune or volume-deletion operation.
"""

import argparse
import json
import subprocess
import time
from uuid import uuid4


def command(*args, check=True):
    result = subprocess.run(list(args), capture_output=True, text=True, timeout=90)
    if check and result.returncode:
        raise RuntimeError("Local Docker operation failed: " + result.stderr[-2000:])
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output")
    args = parser.parse_args()
    owner = "ww19-smoke-" + uuid4().hex[:12]
    compose = ["docker", "compose", "-p", owner, "-f", "compose.smoke.yml"]
    report = {"project": owner, "llm_credits": 0, "network_mode": "none"}

    def run(*parts):
        return command(*compose, *parts)

    def inspect(container):
        return json.loads(command("docker", "inspect", container))[0]

    def exec_json(container, *parts):
        return json.loads(command("docker", "exec", container, "python", "-m", "deployment.smoke", *parts).splitlines()[-1])

    def start():
        started = time.perf_counter()
        run("up", "-d", "--no-build")
        created = time.perf_counter()-started
        container = run("ps", "-q", "app")
        deadline = time.monotonic()+60
        while time.monotonic() < deadline:
            probe = subprocess.run(["docker", "exec", container, "python", "-m", "deployment.healthcheck"], capture_output=True)
            if probe.returncode == 0:
                break
            if not inspect(container)["State"]["Running"]:
                raise RuntimeError("Container exited before readiness")
            time.sleep(.2)
        else:
            raise TimeoutError("Container readiness deadline")
        return container, {"creation_seconds": round(created, 3), "readiness_seconds": round(time.perf_counter()-started, 3)}

    try:
        image = json.loads(command("docker", "image", "inspect", "webweaver:milestone19"))[0]
        report["image_id"], report["image_bytes"] = image["Id"], image["Size"]
        container, report["startup"] = start()
        info = inspect(container)
        assert info["Config"]["User"] == "10001:10001"
        assert info["HostConfig"]["NetworkMode"] == "none"
        assert not info["HostConfig"]["Privileged"] and info["HostConfig"]["ReadonlyRootfs"]
        assert not info["HostConfig"].get("PortBindings")
        assert not any("docker.sock" in mount["Destination"] for mount in info["Mounts"])
        volume = next(m["Name"] for m in info["Mounts"] if m["Destination"] == "/data")
        report["retained_owned_volume"] = volume
        report["smoke"] = exec_json(container, "exercise")
        deadline = time.monotonic()+20
        while time.monotonic() < deadline and inspect(container)["State"]["Health"]["Status"] != "healthy":
            time.sleep(.2)
        report["docker_health"] = inspect(container)["State"]["Health"]["Status"]
        assert report["docker_health"] == "healthy"
        active = exec_json(container, "enqueue")
        follower = subprocess.Popen(["docker", "exec", container, "python", "-m", "deployment.smoke", "follow", "--id", active["job_id"]],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert json.loads(follower.stdout.readline())["stream_open"]
        started = time.perf_counter()
        run("stop", "--timeout", "45", "app")
        report["shutdown_seconds"] = round(time.perf_counter()-started, 3)
        follower_output, _ = follower.communicate(timeout=10)
        report["sse_closed_on_shutdown"] = follower.returncode == 0 and '"stream_closed":true' in follower_output
        assert report["sse_closed_on_shutdown"]
        stopped = inspect(container)
        report["exit_code"] = stopped["State"]["ExitCode"]
        # Uvicorn can re-raise SIGTERM after graceful cleanup. SIGKILL/137 is a failure.
        assert report["exit_code"] in {0, 143}
        output = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=True)
        logs = output.stdout + output.stderr
        structured = []
        for line in logs.splitlines():
            try:
                structured.append(json.loads(line))
            except ValueError:
                continue
        assert any(item.get("event") == "lifecycle" and item.get("phase") == "shutdown"
                   and item.get("worker_alive") is False and item.get("streams") == 0 for item in structured)
        assert any(item.get("event") == "job_finished" and item.get("job_id") == active["job_id"]
                   and item.get("outcome") == "completed" for item in structured)
        for private in ("Container smoke", "Graceful shutdown", "forty minutes", "unapproved.invalid"):
            assert private not in logs, "Sensitive payload entered structured logs"
        report["sanitized_logs"] = True
        report["cleanup_log"] = {"worker_alive": False, "streams": 0}
        run("rm", "-f", "app")
        replacement, report["restart"] = start()
        assert replacement != container
        report["history_after_recreation"] = exec_json(replacement, "history", "--id", report["smoke"]["task_id"])
        assert volume == next(m["Name"] for m in inspect(replacement)["Mounts"] if m["Destination"] == "/data")
        print(json.dumps(report, indent=2))
        if args.output:
            from pathlib import Path
            Path(args.output).write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    finally:
        run("down", "--timeout", "45")  # No --volumes: even this newly owned history is retained.


if __name__ == "__main__":
    main()
