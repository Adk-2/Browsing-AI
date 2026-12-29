"""Read-only release audit of Git candidates, local documentation and known fixtures.

Findings identify filenames/categories only; matched secret bytes are never printed.
This is a narrow review aid, not a general secret scanner or data-loss guarantee.
"""

import argparse
import ast
import hashlib
import json
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT).decode().split("\0")
    paths = sorted({name for name in paths if name})
    runtime_findings, secret_findings, broken_links = [], [], []
    patterns = {"groq_key_shape": re.compile(r"gsk_[A-Za-z0-9]{24,}"),
                "provider_key_shape": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
                "private_key_header": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")}
    for name in paths:
        path = ROOT/name
        parts = set(path.relative_to(ROOT).parts)
        if (parts & {".local", ".venv", "node_modules", "__pycache__", ".pytest_cache"}
                or path.suffix in {".db", ".sqlite", ".sqlite3", ".pyc", ".pem", ".key"}
                or path.name == ".env" or path.name.startswith(".env.") and path.name != ".env.example"):
            runtime_findings.append(name)
        if not path.is_file() or path.suffix in {".png", ".jpg", ".woff", ".zip"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for category, pattern in patterns.items():
            for match in pattern.finditer(text):
                secret_findings.append({"file": name, "line": text[:match.start()].count("\n")+1, "category": category})
        if path.suffix == ".py" and (name.startswith("final_evaluation/") or name == "final_evaluation\\run.py"):
            ast.parse(text)
        if path.suffix == ".md":
            for target in re.findall(r"\]\(([^)]+)\)", text):
                if "://" in target or target.startswith(("#", "mailto:")):
                    continue
                destination = target.strip("<>").split("#")[0]
                if destination and not (path.parent/destination).exists():
                    broken_links.append({"file": name, "target": destination})
    from knowledge.benchmark import validate_manifest
    from answer_quality.dataset import load_dataset
    validate_manifest()
    load_dataset()
    screenshots = {}
    for suffix in ("desktop", "mobile", "jobs", "history"):
        name = f"diagnostics/milestone-18-{suffix}.png"
        content = (ROOT/name).read_bytes()
        original = subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=ROOT)
        screenshots[name] = {"sha256": hashlib.sha256(content).hexdigest(), "unchanged_from_head": content == original}
    report = {"candidate_files": len(paths), "tracked_and_untracked_source_candidates": True,
              "runtime_or_credential_filename_findings": runtime_findings, "high_signal_secret_findings": secret_findings,
              "broken_local_links": broken_links, "frozen_fixture_manifests_valid": True,
              "screenshots": screenshots, "git_write_actions": 0,
              "limitations": "No scan of ignored private files; signature checks and curated manifests do not prove all data is non-sensitive."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    ok = not (runtime_findings or secret_findings or broken_links) and all(v["unchanged_from_head"] for v in screenshots.values())
    print(json.dumps({"passed": ok, "candidate_files": len(paths), "findings": len(runtime_findings)+len(secret_findings),
                      "broken_links": len(broken_links)}))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
