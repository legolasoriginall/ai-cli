#!/usr/bin/env python3
"""Publish honest recover-full CI summary + artifact; exit 1 on any failure."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _collect_flags(value: object, key: str, found: list[bool]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k == key and isinstance(v, bool):
                found.append(v)
            _collect_flags(v, key, found)
    elif isinstance(value, list):
        for item in value:
            _collect_flags(item, key, found)


def main(argv: list[str]) -> int:
    if len(argv) != 9:
        print("Usage: recover_ci_summary.py REPORT STDERR SUMMARY STATUS DURATION COMMIT ARTIFACT OUT_JSON", file=sys.stderr)  # noqa: E501
        return 2

    report_path = Path(argv[1])
    stderr_path = Path(argv[2])
    summary_path = Path(argv[3])
    command_status = int(argv[4])
    duration = int(argv[5])
    commit = argv[6]
    artifact_path = argv[7]
    out_json = Path(argv[8])

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        report = {
            "ok": False,
            "checks": [],
            "checks_passed": 0,
            "checks_failed": 1,
            "checks_total": 1,
            "error": f"cannot parse recovery report: {type(exc).__name__}: {exc}",
            "known_limits": [],
        }

    checks = report.get("checks", []) if isinstance(report, dict) else []
    passed = int(report.get("checks_passed", sum(1 for c in checks if c.get("ok"))) or 0)
    failed = int(report.get("checks_failed", sum(1 for c in checks if not c.get("ok"))) or 0)
    total = int(report.get("checks_total", passed + failed) or 0)
    known_limits = list(report.get("known_limits", []) or [])
    stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.exists() else ""

    original_flags: list[bool] = []
    _collect_flags(report, "original_guaranteed", original_flags)
    ok = command_status == 0 and report.get("ok") is True and failed == 0

    summary = {
        "name": "recover-ci-summary",
        "ok": ok,
        "command_status": command_status,
        "checks_total": total,
        "checks_passed": passed,
        "checks_failed": failed,
        "duration_seconds": duration,
        "commit_sha": commit,
        "artifact": artifact_path,
        "original_guaranteed_flags": original_flags,
        "original_guaranteed_note": "original_guaranteed=true only for retained-backup hash match; AI inpainting is never guaranteed original",  # noqa: E501
        "known_limits": known_limits,
        "sandbox_cleaned": report.get("sandbox_cleaned"),
        "stderr": stderr_text,
        "report_error": report.get("error"),
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Recovery full test",
        "",
        f"- **Status:** {'✅ passed' if ok else '❌ FAILED'}",
        f"- **Command exit status:** `{command_status}`",
        f"- **Checks:** `{passed}/{total}` passed; `{failed}` failed",
        f"- **Duration:** `{duration}s`",
        f"- **Commit:** `{commit}`",
        f"- **Artifact:** `{artifact_path}`",
        f"- **Sandbox cleaned:** `{summary['sandbox_cleaned']}`",
        "",
        "## `original_guaranteed`",
        "",
        f"`{json.dumps(original_flags)}` — `original_guaranteed=true` **only** for retained-backup hash match.",
        "AI inpainting is plausible reconstruction and **never guaranteed original**.",
        "",
        "## Known limits",
        "",
    ]
    lines.extend(f"- {item}" for item in known_limits) if known_limits else lines.append("- none reported")
    if report.get("error"):
        lines.extend(["", f"- report error: `{report['error']}`"])
    if stderr_text.strip():
        lines.extend(["", "## stderr", "", "```", stderr_text[-4000:].replace("```", "'''"), "```"])
    text = "\n".join(lines) + "\n"

    if summary_path:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        with summary_path.open("a", encoding="utf-8") as handle:
            handle.write(text)

    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
            handle.write(f"ok={str(ok).lower()}\nchecks_passed={passed}\nchecks_failed={failed}\n")

    if ok:
        print(
            f"::notice title=recover-ci-summary::Recovery full test passed: {passed}/{total}; commit={commit}; artifact={artifact_path}")  # noqa: E501
        return 0
    print(
        f"::error title=recover-ci-summary::Recovery full test FAILED; status={command_status}; checks={passed}/{total}; failed={failed}; commit={commit}; see {artifact_path}")  # noqa: E501
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
