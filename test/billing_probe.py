#!/usr/bin/env python3
"""Measure whether a failed create_run still consumes Case-generation quota.

One question, one variable. Read `/sdk/entitlements/`, make a call that is
known to fail, read entitlements again, and print the delta. Nothing else runs
in between, so the delta is attributable.

Two failure modes are measured separately, because they fail at different
points and there is no reason to assume they bill the same way:

`client_reject`
    `max_inputs=1`. The Backend generates a Case and returns it; the SDK then
    rejects it because it has more steps than the caller allowed
    (`official_case.py:_official_inputs` -> "invalid number of Case steps").
    The work happened on the server and the caller gets an exception.

`backend_error`
    An ordinary `create_run` that fails with "invalid operation status
    response", the error that dominates this Backend's failure rate.

    .venv/bin/python test/billing_probe.py --yes [--repeat 3]

Writes `test/billing-probe.json`. Each attempt spends at most one Case
generation -- that is the thing being measured.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from kuma import create_run  # noqa: E402
from kuma.errors import KumaError  # noqa: E402
from kuma.transport.backend import DEFAULT_BASE_URL, BackendClient  # noqa: E402

from api_probe import FIXTURE, REQUIREMENT, resolve_api_key  # noqa: E402


def meter(client: BackendClient) -> dict[str, Any]:
    entitlements = client.json("GET", "/sdk/entitlements/")
    return {
        "casegen_used": entitlements["usage"]["casegen_used"],
        "judge_used": entitlements["usage"]["judge_used"],
        "balance": entitlements["credits"]["balance"],
    }


def attempt(mode: str, client: BackendClient) -> dict[str, Any]:
    """Run one failing create_run and return the metered cost of the failure."""

    before = meter(client)
    workspace = Path(tempfile.mkdtemp(prefix=f"kuma-billing-{mode}-"))
    repo = workspace / "repo"
    shutil.copytree(FIXTURE, repo)

    outcome: dict[str, Any] = {"mode": mode, "at": datetime.now(timezone.utc).isoformat()}
    run = None
    try:
        run = create_run(
            repo_path=repo,
            requirement_path=REQUIREMENT,
            max_inputs=1 if mode == "client_reject" else 5,
            allow_local=True,
            api_key=resolve_api_key(),
        )
        outcome["result"] = "unexpectedly succeeded"
        outcome["case_id"] = run.case_id
        try:
            run.cancel()
        except Exception:  # noqa: BLE001 - best effort
            pass
    except KumaError as exc:
        outcome["result"] = "failed"
        outcome["error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "code": getattr(exc, "code", None),
            "retryable": getattr(exc, "retryable", None),
        }
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    after = meter(client)
    outcome["before"] = before
    outcome["after"] = after
    outcome["delta"] = {
        key: after[key] - before[key] for key in ("casegen_used", "judge_used", "balance")
    }
    outcome["charged"] = (
        outcome["delta"]["casegen_used"] > 0 or outcome["delta"]["balance"] < 0
    )
    return outcome


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument(
        "--modes",
        default="client_reject,backend_error",
        help="comma-separated: client_reject, backend_error",
    )
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("Each attempt may spend one Case generation. Pass --yes.")

    client = BackendClient(resolve_api_key(), base_url=DEFAULT_BASE_URL)
    modes = [item.strip() for item in args.modes.split(",") if item.strip()]

    results: list[dict[str, Any]] = []
    for mode in modes:
        for index in range(args.repeat):
            outcome = attempt(mode, client)
            results.append(outcome)
            delta = outcome["delta"]
            print(
                f"{mode:14s} #{index + 1}  {outcome['result']:22s} "
                f"casegen{delta['casegen_used']:+d} "
                f"balance{delta['balance']:+d}  "
                f"charged={outcome['charged']}"
            )
            if outcome.get("error"):
                print(f"                 {outcome['error']['message']}")

    summary: dict[str, Any] = {}
    for mode in modes:
        rows = [r for r in results if r["mode"] == mode and r["result"] == "failed"]
        summary[mode] = {
            "failed_attempts": len(rows),
            "charged": sum(1 for r in rows if r["charged"]),
            "casegen_consumed": sum(r["delta"]["casegen_used"] for r in rows),
            "credits_consumed": -sum(r["delta"]["balance"] for r in rows),
        }
    (HERE / "billing-probe.json").write_text(
        json.dumps({"summary": summary, "attempts": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print()
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
