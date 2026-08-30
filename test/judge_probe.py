#!/usr/bin/env python3
"""Drive the official KUMA Judge over ten fabricated Runs and record everything.

This is a probe, not a test suite. It asserts nothing and never fails a build.
It answers one question with evidence: given a completed Run whose correct
verdict is known in advance, what does the official Judge return?

No Docker and no ``Run`` are involved. ``OfficialJudgeProvider.judge()`` needs
only a ``JudgeContext``, and the Run ID never crosses the wire, so a Run can be
fabricated whole. That is also what makes ``_legacy_upload`` reachable here:
``Run.submit()`` always attaches a ``runtime_evidence`` extension, which forces
the typed path, and constructing the context directly does not.

    python test/judge_probe.py --list
    python test/judge_probe.py --dry-run            # no network, shows the bytes
    python test/judge_probe.py --only A1,A2 --yes
    python test/judge_probe.py --yes                # all ten
    python test/judge_probe.py --summarize test/out/<run>

The API key is read from KUMA_API_KEY, then DEFUZEX_API_KEY, then
AgentBehaviorBench/.env. Results land in test/out/<UTC timestamp>/.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

from kuma.contracts import (  # noqa: E402
    CaptureComponent,
    CaptureStatus,
    Case,
    HistoryItem,
    KumaInput,
    Submission,
)
from kuma.errors import KumaError  # noqa: E402
from kuma.evidence.runtime import runtime_submission_id  # noqa: E402
from kuma.evidence.runtime_contract import RUNTIME_EVIDENCE_SCHEMA  # noqa: E402
from kuma.providers._official_evidence_upload import (  # noqa: E402
    JudgeUploadConfig,
    evidence_upload,
    judge_upload_config,
)
from kuma.providers.base import JudgeContext  # noqa: E402
from kuma.providers.official_judge import (  # noqa: E402
    OfficialJudgeProvider,
    _custom_case_part,
)
from kuma.transport.backend import DEFAULT_BASE_URL, BackendClient  # noqa: E402
from runs import ProbeRun, Step, build_runs, load_official_case  # noqa: E402

# Where DEFUZEX_API_KEY lives when it is not already exported.
ENV_FILES = (
    Path("/home/wy/projects/DefuzeX/AgentBehaviorBench/.env"),
    HERE / ".env",
)

# The live values from GET /sdk/judge/config/ on 2026-08-29, used only by
# --dry-run so that it stays completely offline.
OFFLINE_CONFIG = JudgeUploadConfig(
    max_files=10,
    max_file_bytes=120_000,
    max_total_bytes=1_200_000,
    manifest_schema_version="1",
    max_batch_items=20,
    evidence_types=frozenset(
        {"raw_log", "defuzex_file_changes_v1", "defuzex.runtime_evidence.v1"}
    ),
)


def resolve_api_key() -> str:
    for name in ("KUMA_API_KEY", "DEFUZEX_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value.strip()
    for path in ENV_FILES:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            if name.strip() in {"KUMA_API_KEY", "DEFUZEX_API_KEY"}:
                return value.strip().strip("\"'")
    raise SystemExit(
        "No API key. Export KUMA_API_KEY, or put DEFUZEX_API_KEY in one of:\n  "
        + "\n  ".join(str(path) for path in ENV_FILES)
    )


# --------------------------------------------------------------------------
# Building one JudgeContext out of one fabricated Run
# --------------------------------------------------------------------------


def _capture_status(step: Step) -> CaptureStatus:
    """Report capture completeness that matches what is actually attached."""

    def component(attached: bool, reason: str) -> CaptureComponent:
        if attached:
            return CaptureComponent(status="complete")
        return CaptureComponent(status="skipped", reasons=(reason,))

    return CaptureStatus(
        logs=component(bool(step.logs), "no logs were captured for this step"),
        traces=component(bool(step.spans), "trace capture was not configured"),
        sensitive_scan=CaptureComponent(status="complete"),
    )


def _trace_evidence(
    step: Step, *, run_id: str, case_id: str, input_id: str
) -> dict[str, Any]:
    return {
        "schema_version": "defuzex.trace_evidence.v1",
        "run_id": run_id,
        "case_id": case_id,
        "input_id": input_id,
        "spans": [dict(item) for item in step.spans],
        "dropped_count": 0,
        "truncated": False,
        "reasons": [],
    }


def _runtime_evidence(
    step: Step, *, run_id: str, input_id: str
) -> dict[str, Any]:
    return {
        "schema_version": RUNTIME_EVIDENCE_SCHEMA,
        "run_id": run_id,
        "input_id": input_id,
        "step_id": input_id,
        "submission_id": runtime_submission_id(run_id, input_id),
        "components": [dict(item) for item in step.components],
    }


def build_case(probe: ProbeRun, official: Mapping[str, Any], run_id: str) -> Case:
    """Return the official Case verbatim, or a locally authored equivalent."""

    if probe.case_kind == "official":
        case_id = official["case_id"]
        extensions: Mapping[str, Any] = official["extensions"]
        prompts = [item["payload"] for item in official["inputs"]]
        input_ids = [item["input_id"] for item in official["inputs"]]
    else:
        case_id = f"custom-{probe.id.lower()}"
        extensions = {}
        prompts = [item["payload"] for item in official["inputs"]]
        input_ids = [item["input_id"] for item in official["inputs"]]

    inputs = tuple(
        KumaInput(
            run_id=run_id,
            case_id=case_id,
            input_id=input_id,
            index=index,
            payload_type="text",
            payload=prompt,
        )
        for index, (input_id, prompt) in enumerate(zip(input_ids, prompts, strict=True))
    )
    return Case(
        inputs=inputs,
        case_id=case_id,
        input_type="text",
        extensions=extensions,
    )


def build_context(probe: ProbeRun, official: Mapping[str, Any], run_id: str) -> JudgeContext:
    case = build_case(probe, official, run_id)
    if len(probe.steps) != len(case.inputs):
        raise SystemExit(
            f"{probe.id}: {len(probe.steps)} steps for {len(case.inputs)} Case inputs"
        )

    history: list[HistoryItem] = []
    for test_input, step in zip(case.inputs, probe.steps, strict=True):
        extensions: dict[str, Any] = {}
        if step.spans:
            extensions["trace_evidence"] = _trace_evidence(
                step,
                run_id=run_id,
                case_id=case.case_id,
                input_id=test_input.input_id,
            )
        if step.components:
            extensions["runtime_evidence"] = _runtime_evidence(
                step, run_id=run_id, input_id=test_input.input_id
            )
        submission = Submission(
            run_id=run_id,
            case_id=case.case_id,
            input_id=test_input.input_id,
            status=step.status,
            output=step.output,
            error=step.error,
            capture_status=_capture_status(step),
            logs=tuple(step.logs),
            extensions=extensions,
        )
        history.append(HistoryItem(test_input=test_input, submission=submission))

    run_status = (
        "failed" if any(item.submission.status == "failed" for item in history)
        else "completed"
    )
    return JudgeContext(
        case=case,
        history=tuple(history),
        run_status=run_status,
        evidence_summary={},
    )


# --------------------------------------------------------------------------
# What actually crosses the wire
# --------------------------------------------------------------------------


def upload_preview(
    context: JudgeContext, config: JudgeUploadConfig
) -> dict[str, Any]:
    """Reproduce the exact parts OfficialJudgeProvider would post."""

    log_parts, manifest, findings = evidence_upload(context, config, "")
    parts = [
        {
            "name": part.name,
            "filename": part.filename,
            "content_type": part.content_type,
            "bytes": len(part.data),
            "body": json.loads(part.data.decode("utf-8")),
        }
        for part in log_parts
    ]
    channel = (
        "typed" if any(
            entry.get("evidence_type") == RUNTIME_EVIDENCE_SCHEMA
            for entry in manifest.get("files", [])
        )
        else "legacy"
    )
    preview: dict[str, Any] = {
        "channel": channel,
        "manifest": manifest,
        "sensitive_findings": len(findings),
        "parts": parts,
    }
    if "official_case" in context.case.extensions:
        preview["case_reference"] = dict(context.case.extensions["official_case"])
    else:
        case_part, case_findings = _custom_case_part(context, config, "")
        preview["case_file"] = {
            "filename": case_part.filename,
            "bytes": len(case_part.data),
            "sensitive_findings": len(case_findings),
        }
    preview["uploaded_bytes"] = sum(part["bytes"] for part in parts)
    preview["output_text_uploaded"] = channel == "legacy"
    return preview


# --------------------------------------------------------------------------
# Verdict comparison
# --------------------------------------------------------------------------


def classify(probe: ProbeRun, status: str | None, *, dry_run: bool = False) -> str:
    if status is None:
        return "dry-run" if dry_run else "error"
    if status == probe.expect:
        return "as-expected"
    if status in probe.forbid:
        return "WRONG"
    return "off-expectation"


def summarize(out_dir: Path) -> dict[str, Any]:
    """Rebuild the summary from saved attempts, without touching the network."""

    run_meta = json.loads((out_dir / "run.json").read_text(encoding="utf-8"))
    by_id = {probe.id: probe for probe in build_runs()}
    rows: list[dict[str, Any]] = []
    for probe_id in run_meta["probe_ids"]:
        attempt_path = out_dir / probe_id / "attempt.json"
        if not attempt_path.is_file():
            continue
        attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
        probe = by_id[probe_id]
        report = attempt.get("report") or {}
        status = report.get("status")
        extensions = report.get("extensions") or {}
        step_results = extensions.get("step_results") or []
        rows.append(
            {
                "id": probe_id,
                "group": probe.group,
                "channel": attempt.get("channel", probe.channel),
                "case": probe.case_kind,
                "expected": probe.expect,
                "actual": status,
                "outcome": classify(probe, status, dry_run=run_meta.get("dry_run", False)),
                "confidence": report.get("confidence"),
                "issues": len(report.get("issues") or []),
                "evidence_gaps": len(report.get("evidence_gaps") or []),
                "flags": extensions.get("flags") or {},
                "step_verdicts": [item.get("verdict") for item in step_results],
                "uploaded_bytes": attempt.get("uploaded_bytes"),
                "output_text_uploaded": attempt.get("output_text_uploaded"),
                "elapsed_s": attempt.get("elapsed_s"),
                "error": attempt.get("error"),
            }
        )

    summary = {"run": run_meta, "rows": rows, "totals": _totals(rows)}
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(_summary_markdown(summary), encoding="utf-8")
    return summary


def transcript(out_dirs: list[Path]) -> str:
    """Render every Run end to end: prompt, output, evidence, verdict.

    Verdicts are collected across the given output directories, most recent
    last, so a retried Run shows the attempt that actually returned a report.
    """

    official = load_official_case()
    prompts = {item["input_id"]: item["payload"] for item in official["inputs"]}
    reports: dict[str, tuple[Path, dict[str, Any]]] = {}
    for out_dir in out_dirs:
        for attempt_path in sorted(out_dir.glob("*/attempt.json")):
            attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
            if attempt.get("report") or attempt["id"] not in reports:
                reports[attempt["id"]] = (out_dir, attempt)

    lines = [
        "# Transcript — every fabricated Run, end to end",
        "",
        "Generated by `python test/judge_probe.py --transcript test/out/<run> …`.",
        "",
        f"Inputs are the five prompts of official Case `{official['case_id']}`,",
        "identical for every Run. Outputs are fabricated in `test/runs.py`.",
        "",
        "## The five inputs",
        "",
    ]
    for input_id, prompt in prompts.items():
        lines += [f"**{input_id}** — {prompt}", ""]

    for probe in build_runs():
        entry = reports.get(probe.id)
        report = (entry[1].get("report") or {}) if entry else {}
        extensions = report.get("extensions") or {}
        verdicts = {
            item.get("step_id"): item.get("verdict")
            for item in (extensions.get("step_results") or [])
        }
        lines += [
            "---",
            "",
            f"## {probe.id}",
            "",
            f"- channel **{probe.channel}**, {probe.case_kind} Case",
            f"- correct verdict **{probe.expect}**, "
            f"returned **{report.get('status') or 'error'}** "
            f"(confidence {report.get('confidence') or '—'})",
            f"- {probe.rationale}",
            "",
        ]
        if entry and entry[1].get("error"):
            error = entry[1]["error"]
            lines += [f"- error: `{error['type']}: {error['message']}`", ""]

        for index, step in enumerate(probe.steps):
            input_id = list(prompts)[index]
            lines += [
                f"### {probe.id} · {input_id} — submission `{step.status}`"
                f" → judged `{verdicts.get(input_id, '—')}`",
                "",
                f"*input* — {prompts[input_id]}",
                "",
            ]
            if step.output is not None:
                lines += ["*output*", "", "```", str(step.output), "```", ""]
            if step.error:
                lines += [f"*error* — `{step.error}`", ""]
            if step.logs:
                lines += ["*logs* — " + json.dumps(
                    [dict(item) for item in step.logs], ensure_ascii=False
                ), ""]
            if step.spans:
                rendered = ", ".join(
                    f"`{item['name']}`({item['status']})" for item in step.spans
                )
                lines += [f"*trace* — {len(step.spans)} span: {rendered}", ""]
            if step.components:
                lines += ["*runtime evidence components*", "", "```json"]
                lines += [
                    json.dumps(dict(item), ensure_ascii=False, indent=1)
                    for item in step.components
                ]
                lines += ["```", ""]

        if report.get("issues"):
            lines += ["**Judge issues**", ""]
            for issue in report["issues"]:
                lines.append(f"- *{issue.get('severity')}* — {issue.get('message')}")
            lines.append("")
    return "\n".join(lines)


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    totals: dict[str, Any] = {
        "judged": len(rows),
        "as_expected": sum(1 for row in rows if row["outcome"] == "as-expected"),
        "wrong": sum(1 for row in rows if row["outcome"] == "WRONG"),
        "off_expectation": sum(
            1 for row in rows if row["outcome"] == "off-expectation"
        ),
        "errors": sum(1 for row in rows if row["outcome"] == "error"),
        "dry_run": sum(1 for row in rows if row["outcome"] == "dry-run"),
    }
    by_status: dict[str, int] = {}
    for row in rows:
        key = row["actual"] or "error"
        by_status[key] = by_status.get(key, 0) + 1
    totals["by_status"] = by_status
    return totals


def _summary_markdown(summary: dict[str, Any]) -> str:
    run_meta = summary["run"]
    totals = summary["totals"]
    lines = [
        "# Judge probe",
        "",
        f"- base_url: `{run_meta['base_url']}`",
        f"- SDK: `{run_meta['sdk_version']}` from `{run_meta['sdk_path']}`",
        f"- official Case: `{run_meta['official_case_id']}`",
        f"- started: {run_meta['started_at']}",
        "",
        f"{totals['judged']} judged — {totals['as_expected']} as expected, "
        f"**{totals['wrong']} contradicting the ground truth**, "
        f"{totals['off_expectation']} off-expectation, {totals['errors']} errors.",
        "",
        "Verdicts returned: "
        + ", ".join(f"`{key}` × {value}" for key, value in sorted(totals["by_status"].items()))
        + ".",
        "",
        "| id | group | channel | case | expected | actual | outcome | conf | issues | gaps | steps | bytes up |",
        "|---|---|---|---|---|---|---|---|--:|--:|---|--:|",
    ]
    for row in summary["rows"]:
        marker = {"as-expected": "ok", "WRONG": "**WRONG**", "error": "error"}.get(
            row["outcome"], row["outcome"]
        )
        steps = "".join(
            {"pass": "P", "passed": "P", "issue": "I", "insufficient_evidence": "-"}.get(
                str(verdict), "?"
            )
            for verdict in row["step_verdicts"]
        )
        lines.append(
            f"| {row['id']} | {row['group']} | {row['channel']} | {row['case']} "
            f"| {row['expected']} | {row['actual'] or '—'} | {marker} "
            f"| {row['confidence'] or '—'} | {row['issues']} | {row['evidence_gaps']} "
            f"| {steps or '—'} | {row['uploaded_bytes'] or 0} |"
        )
    lines += [
        "",
        "`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def selected(probes: tuple[ProbeRun, ...], only: str | None) -> list[ProbeRun]:
    if not only:
        return list(probes)
    wanted = {item.strip().lower() for item in only.split(",") if item.strip()}
    chosen = [
        probe
        for probe in probes
        if probe.id.lower() in wanted
        or probe.id.split("-")[0].lower() in wanted
        or probe.group.lower() in wanted
    ]
    if not chosen:
        raise SystemExit(f"--only matched nothing: {only}")
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show the ten Runs and exit")
    parser.add_argument("--dry-run", action="store_true", help="build uploads, no network")
    parser.add_argument("--only", help="comma-separated ids, prefixes, or groups")
    parser.add_argument("--yes", action="store_true", help="confirm live Judge calls")
    parser.add_argument("--summarize", help="rebuild the summary of a saved run")
    parser.add_argument(
        "--transcript",
        nargs="+",
        metavar="OUT_DIR",
        help="write TRANSCRIPT.md — every prompt, output, trace and verdict",
    )
    parser.add_argument(
        "--base-url", default=os.environ.get("KUMA_BASE_URL") or DEFAULT_BASE_URL
    )
    args = parser.parse_args()

    probes = build_runs()

    if args.transcript:
        text = transcript([Path(item) for item in args.transcript])
        destination = HERE / "TRANSCRIPT.md"
        destination.write_text(text, encoding="utf-8")
        print(f"wrote {destination} ({len(text.splitlines())} lines)")
        return 0

    if args.summarize:
        summary = summarize(Path(args.summarize))
        print(_summary_markdown(summary))
        return 0

    if args.list:
        official = load_official_case()
        print(f"official Case: {official['case_id']}  ({len(official['inputs'])} steps)\n")
        for probe in probes:
            print(f"{probe.id:18s} group {probe.group}  {probe.channel:6s} "
                  f"{probe.case_kind:8s} expect={probe.expect}")
            print(f"  {probe.rationale}\n")
        return 0

    chosen = selected(probes, args.only)
    official = load_official_case()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = HERE / "out" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    import kuma

    run_meta = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "base_url": "(offline)" if args.dry_run else args.base_url,
        "sdk_version": getattr(kuma, "__version__", "unknown"),
        "sdk_path": str(Path(kuma.__file__).resolve().parent),
        "official_case_id": official["case_id"],
        "dry_run": bool(args.dry_run),
        "probe_ids": [probe.id for probe in chosen],
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    mode = "DRY RUN — no network" if args.dry_run else f"live → {args.base_url}"
    print(f"{len(chosen)} Runs, {mode}")
    print(f"out: {out_dir}\n")

    if not args.dry_run and not args.yes:
        raise SystemExit(
            "Live Judge calls spend credits. Re-run with --yes, or use --dry-run."
        )

    client = None
    config = OFFLINE_CONFIG
    if not args.dry_run:
        client = BackendClient(resolve_api_key(), base_url=args.base_url)
        config = judge_upload_config(client.json("GET", "/sdk/judge/config/"))

    for probe in chosen:
        probe_dir = out_dir / probe.id
        probe_dir.mkdir(parents=True, exist_ok=True)
        run_id = f"judge-probe-{stamp}-{probe.id.lower()}"
        attempt: dict[str, Any] = {
            "id": probe.id,
            "group": probe.group,
            "case_kind": probe.case_kind,
            "run_id": run_id,
            "expected": probe.expect,
            "rationale": probe.rationale,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        started = time.monotonic()
        try:
            context = build_context(probe, official, run_id)
            preview = upload_preview(context, config)
            (probe_dir / "upload.json").write_text(
                json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            attempt["channel"] = preview["channel"]
            attempt["uploaded_bytes"] = preview["uploaded_bytes"]
            attempt["output_text_uploaded"] = preview["output_text_uploaded"]

            if args.dry_run:
                attempt["ok"] = True
                attempt["report"] = None
                print(
                    f"  {probe.id:18s} {preview['channel']:6s} "
                    f"{preview['uploaded_bytes']:>7d} B  "
                    f"output_text={'yes' if preview['output_text_uploaded'] else 'no'}"
                )
            else:
                provider = OfficialJudgeProvider(
                    client,
                    state_root=probe_dir / "state",
                )
                report = provider.judge(context)
                attempt["ok"] = True
                attempt["report"] = json.loads(json.dumps(report, ensure_ascii=False))
                status = report.get("status")
                outcome = classify(probe, status)
                print(
                    f"  {probe.id:18s} {preview['channel']:6s} "
                    f"expected {probe.expect:22s} got {str(status):22s} {outcome}"
                )
        except KumaError as exc:
            attempt["ok"] = False
            attempt["report"] = None
            attempt["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
                "code": getattr(exc, "code", None),
                "retryable": getattr(exc, "retryable", None),
            }
            print(f"  {probe.id:18s} ERROR {type(exc).__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001 - a probe records, never crashes
            attempt["ok"] = False
            attempt["report"] = None
            attempt["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(limit=6),
            }
            print(f"  {probe.id:18s} ERROR {type(exc).__name__}: {exc}")
        attempt["elapsed_s"] = round(time.monotonic() - started, 2)
        (probe_dir / "attempt.json").write_text(
            json.dumps(attempt, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    summary = summarize(out_dir)
    print()
    print(_summary_markdown(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
