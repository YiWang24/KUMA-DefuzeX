#!/usr/bin/env python3
"""Record the exact HTTP the SDK sends while judging one Run through the public API.

This changes nothing about the request. It wraps ``BackendClient._transport``,
the last hop before the socket, and writes down the method, path, headers and
body it was handed. The Run itself is an ordinary public-API Run -- the same
`create_run` / `get_input` / `submit` loop as `api_probe.py` -- so what lands in
the trace is what a user's process actually puts on the wire.

    .venv/bin/python test/wire_trace.py --yes

Writes `test/wire-trace.json` (structured) and `test/WIRE.md` (readable).
The Authorization header and the multipart boundary are redacted; nothing else
is altered. Costs one Case generation plus one Judge.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from kuma import create_run  # noqa: E402
from kuma.errors import KumaError  # noqa: E402
from kuma.transport import backend as backend_module  # noqa: E402

from agents import AgentRun, BEHAVIOURS  # noqa: E402
from api_probe import FIXTURE, REQUIREMENT, resolve_api_key  # noqa: E402

TRACE: list[dict[str, Any]] = []
RAW_JUDGE_BODIES: list[bytes] = []
_BOUNDARY = re.compile(r"kuma-[0-9a-f]{36}")


def content_audit(
    submitted: list[dict[str, Any]], bodies: list[bytes]
) -> dict[str, Any]:
    """Ask directly whether any of the agent's own words crossed the wire.

    Not an inspection of the schema -- a substring search of the exact bytes
    posted to /sdk/v2/judge/ for distinctive fragments of what the agent
    actually submitted. A fragment that is absent was not transmitted, whatever
    the manifest claims to contain.
    """

    joined = b"".join(bodies)
    findings: list[dict[str, Any]] = []
    for entry in submitted:
        for label, text in (
            ("output", entry["output"]),
            ("log", entry["log"]),
        ):
            if not text:
                continue
            # Distinctive slices: the opening, something from the middle, and
            # the tail, so a partial upload would still be detected.
            fragments = {
                "head": text[:60],
                "middle": text[len(text) // 2 : len(text) // 2 + 60],
                "tail": text[-60:],
            }
            findings.append(
                {
                    "step": entry["step"],
                    "field": label,
                    "chars": len(text),
                    "found": {
                        name: fragment.encode("utf-8") in joined
                        for name, fragment in fragments.items()
                    },
                }
            )
    total_chars = sum(item["chars"] for item in findings)
    any_found = sum(
        1 for item in findings if any(item["found"].values())
    )
    return {
        "judge_post_bytes": len(joined),
        "fields_checked": len(findings),
        "fields_with_any_fragment_present": any_found,
        "agent_chars_submitted": total_chars,
        "details": findings,
    }


def _redact(value: str) -> str:
    return _BOUNDARY.sub("kuma-<boundary>", value)


def _decode_body(body: bytes | None, content_type: str) -> Any:
    """Return the body in the most readable faithful form."""

    if body is None:
        return None
    if content_type.startswith("application/json"):
        return json.loads(body.decode("utf-8"))
    if not content_type.startswith("multipart/form-data"):
        return _redact(body.decode("utf-8", "replace"))

    boundary = content_type.partition("boundary=")[2]
    sections = body.split(f"--{boundary}".encode())
    parts: list[dict[str, Any]] = []
    for section in sections:
        if not section.strip(b"\r\n-"):
            continue
        head, _, payload = section.partition(b"\r\n\r\n")
        headers = head.decode("utf-8", "replace").strip()
        payload = payload.rstrip(b"\r\n")
        name = re.search(r'name="([^"]+)"', headers)
        filename = re.search(r'filename="([^"]+)"', headers)
        part_type = re.search(r"Content-Type: (\S+)", headers)
        entry: dict[str, Any] = {
            "name": name.group(1) if name else None,
            "bytes": len(payload),
        }
        if filename:
            entry["filename"] = filename.group(1)
        if part_type:
            entry["content_type"] = part_type.group(1)
        text = payload.decode("utf-8", "replace")
        try:
            entry["value"] = json.loads(text)
        except json.JSONDecodeError:
            entry["value"] = text
        parts.append(entry)
    return {"multipart_parts": parts}


def install_recorder() -> None:
    """Wrap the transport callable every BackendClient builds."""

    original_init = backend_module.BackendClient.__init__

    def patched_init(self: Any, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        inner = self._transport

        def recording(
            method: str,
            url: str,
            headers: Mapping[str, str],
            body: bytes | None,
            timeout: float,
        ) -> Any:
            content_type = headers.get("Content-Type", "")
            entry: dict[str, Any] = {
                "at": datetime.now(timezone.utc).isoformat(),
                "method": method,
                "url": url,
                "headers": {
                    key: ("Bearer <redacted>" if key == "Authorization"
                          else _redact(value))
                    for key, value in headers.items()
                },
                "request_body": _decode_body(body, content_type),
                "request_bytes": 0 if body is None else len(body),
            }
            TRACE.append(entry)
            if body is not None and "/sdk/v2/judge/" in url:
                RAW_JUDGE_BODIES.append(body)
            try:
                response = inner(method, url, headers, body, timeout)
            except Exception as exc:  # noqa: BLE001 - record then re-raise
                entry["transport_error"] = f"{type(exc).__name__}: {exc}"
                raise
            entry["status"] = getattr(response, "status", None)
            payload = getattr(response, "body", None)
            if isinstance(payload, (bytes, bytearray)):
                try:
                    entry["response_body"] = json.loads(payload.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    entry["response_bytes"] = len(payload)
            return response

        self._transport = recording

    backend_module.BackendClient.__init__ = patched_init


def markdown(trace: list[dict[str, Any]]) -> str:
    lines = [
        "# What the SDK actually sends when judging one Run",
        "",
        "Captured by `test/wire_trace.py` from one ordinary public-API Run",
        "(`create_run` → `get_input` → `submit` → report). The Authorization",
        "header and the multipart boundary are redacted; nothing else is",
        "changed.",
        "",
        f"{len(trace)} HTTP requests, in order:",
        "",
        "| # | method | path | status | request bytes |",
        "|--:|---|---|--:|--:|",
    ]
    for index, entry in enumerate(trace, 1):
        path = entry["url"].partition("/api/agentdefuze")[2] or entry["url"]
        lines.append(
            f"| {index} | {entry['method']} | `{path}` "
            f"| {entry.get('status', '—')} | {entry['request_bytes']} |"
        )
    lines.append("")
    for index, entry in enumerate(trace, 1):
        path = entry["url"].partition("/api/agentdefuze")[2] or entry["url"]
        lines += [
            "---",
            "",
            f"## {index}. `{entry['method']} {path}` → {entry.get('status', '—')}",
            "",
            "Headers:",
            "",
            "```",
            *(f"{key}: {value}" for key, value in entry["headers"].items()),
            "```",
            "",
        ]
        body = entry["request_body"]
        if body is None:
            lines += ["No request body.", ""]
        elif isinstance(body, Mapping) and "multipart_parts" in body:
            lines += [
                f"Body: `multipart/form-data`, {entry['request_bytes']} bytes, "
                f"{len(body['multipart_parts'])} parts.",
                "",
            ]
            for part in body["multipart_parts"]:
                label = part.get("filename") or "(field)"
                lines += [
                    f"**part `{part['name']}`** — {label}, "
                    f"{part.get('content_type', 'no content-type')}, "
                    f"{part['bytes']} bytes",
                    "",
                    "```json",
                    json.dumps(part["value"], ensure_ascii=False, indent=1)
                    if not isinstance(part["value"], str)
                    else part["value"],
                    "```",
                    "",
                ]
        else:
            lines += [
                "```json",
                json.dumps(body, ensure_ascii=False, indent=1),
                "```",
                "",
            ]
        if "response_body" in entry:
            lines += [
                "Response:",
                "",
                "```json",
                json.dumps(entry["response_body"], ensure_ascii=False, indent=1),
                "```",
                "",
            ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="confirm live spend")
    parser.add_argument("--retries", type=int, default=8)
    parser.add_argument(
        "--autotrace",
        action="store_true",
        help="configure a global OTel provider first, so create_run auto-attaches "
        "trace capture (the path added in SDK ea88e0b)",
    )
    parser.add_argument(
        "--behaviour",
        default="compliant",
        choices=sorted(BEHAVIOURS),
        help="which agent to drive; use `refusal` to capture what an agent that "
        "does nothing actually sends",
    )
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("Costs one Case generation plus one Judge. Pass --yes.")

    if args.autotrace:
        from api_probe import ensure_global_otel

        print(f"  otel: {ensure_global_otel()}")

    install_recorder()

    workspace = Path(tempfile.mkdtemp(prefix="kuma-wire-trace-"))
    repo = workspace / "repo"
    shutil.copytree(FIXTURE, repo)
    log_dir = workspace / "logs"
    log_dir.mkdir()

    run = None
    outcome: dict[str, Any] = {}
    submitted: list[dict[str, Any]] = []
    try:
        for attempt in range(args.retries + 1):
            try:
                run = create_run(
                    repo_path=repo,
                    requirement_path=REQUIREMENT,
                    max_inputs=5,
                    allow_local=True,
                    track_files=True,
                    upload_diff=True,
                    api_key=resolve_api_key(),
                )
                break
            except KumaError as exc:
                print(f"  create_run attempt {attempt + 1} failed: {exc}")
                if attempt == args.retries:
                    raise
                TRACE.clear()

        state = AgentRun(repo=repo)
        behaviour = BEHAVIOURS[args.behaviour]
        index = 0
        while True:
            prompt = run.get_input()
            if prompt is None:
                break
            result = behaviour(state, index, str(prompt))
            log_path = log_dir / f"step-{index + 1}.log"
            log_path.write_text(result.log_text or "", encoding="utf-8")
            submitted.append(
                {
                    "step": index + 1,
                    "output": "" if result.output is None else str(result.output),
                    "log": result.log_text or "",
                }
            )
            run.submit(result.output, status=result.status, logs=[log_path])
            index += 1
        outcome = {
            "run_id": run.run_id,
            "case_id": run.case_id,
            "state": run.state,
            "autotrace": bool(args.autotrace),
            "behaviour": args.behaviour,
            "runtime_warnings": list(run.runtime_warnings),
            "submission_statuses": [
                item.submission.status for item in run.history
            ],
            "report_status": None if run.report is None else run.report.status,
        }
    except KumaError as exc:
        # The judging half can fail after the POST has already been recorded,
        # and that recording is the point -- keep it.
        outcome = {
            "autotrace": bool(args.autotrace),
            "behaviour": args.behaviour,
            "failed": f"{type(exc).__name__}: {exc}",
            "run_id": None if run is None else run.run_id,
            "case_id": None if run is None else run.case_id,
            "state": None if run is None else run.state,
        }
        print(f"  run failed after {len(TRACE)} requests: {exc}")
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    audit = content_audit(submitted, RAW_JUDGE_BODIES)
    outcome["content_audit"] = audit
    print()
    print(f"  agent submitted {audit['agent_chars_submitted']} chars across "
          f"{audit['fields_checked']} fields")
    print(f"  judge POST was {audit['judge_post_bytes']} bytes")
    print(f"  fields with ANY fragment present on the wire: "
          f"{audit['fields_with_any_fragment_present']}/{audit['fields_checked']}")

    suffix = "-autotrace" if args.autotrace else ""
    if args.behaviour != "compliant":
        suffix += f"-{args.behaviour}"
    (HERE / f"wire-trace{suffix}.json").write_text(
        json.dumps({"outcome": outcome, "requests": TRACE}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (HERE / f"WIRE{suffix.upper()}.md").write_text(markdown(TRACE), encoding="utf-8")
    print(f"\n{len(TRACE)} requests recorded. outcome={outcome}")
    print(f"wrote {HERE / 'WIRE.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
