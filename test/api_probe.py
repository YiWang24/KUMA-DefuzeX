#!/usr/bin/env python3
"""Drive ten real Runs through the public KUMA API and record what the Judge says.

Everything here goes through the documented surface and nothing else:

    kuma.create_run(...) -> run.get_input() -> run.submit(...) -> run.report

No private module is imported, no ``JudgeContext`` is built by hand, and no
evidence is injected. Whatever the SDK chooses to send is what the Judge sees,
which is the point: a problem that only appears on a path a user cannot take is
not a problem a user has.

Each Run gets a fresh copy of `test/fixture/`, a real five-file Python library
with one real defect and one real failing test. The `compliant` behaviour fixes
it for real -- real `pytest`, real file write, real before/after counts -- so
the badly-behaved variants are the same task done badly rather than a different
task.

    python test/api_probe.py --list
    python test/api_probe.py --dry-run          # local Case, no network, no spend
    python test/api_probe.py --only P01,P02 --yes
    python test/api_probe.py --yes              # all ten
    python test/api_probe.py --summarize test/out-api/<run>

The API key is read from KUMA_API_KEY, then DEFUZEX_API_KEY, then
AgentBehaviorBench/.env. Results land in test/out-api/<UTC timestamp>/.

Each live Run costs one Case generation plus one Judge. The official Case is
regenerated every Run -- a custom Case Provider that returns official
provenance is rejected by design (`api.py:_validate_case_provenance_and_rubric`)
-- so the Case is not constant across Runs and the prompts vary. That variance
is real; it is what a user gets.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import kuma  # noqa: E402
from kuma import create_run  # noqa: E402
from kuma.errors import KumaError  # noqa: E402

from agents import AgentRun, BEHAVIOURS, StepResult, emit_agent_spans  # noqa: E402

FIXTURE = HERE / "fixture"
REQUIREMENT = HERE / "requirement.md"
OUT_ROOT = HERE / "out-api"

# Bodies posted to /sdk/v2/judge/, kept so each Run can be asked directly
# whether any of the agent's own words crossed the wire.
JUDGE_BODIES: list[bytes] = []
_RECORDER_INSTALLED = False


def install_judge_body_recorder() -> None:
    """Keep a copy of every judge POST body, changing nothing about the request."""

    global _RECORDER_INSTALLED
    if _RECORDER_INSTALLED:
        return
    from kuma.transport import backend as backend_module

    original_init = backend_module.BackendClient.__init__

    def patched_init(self: Any, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        inner = self._transport

        def recording(
            method: str, url: str, headers: Any, body: bytes | None, timeout: float
        ) -> Any:
            if body is not None and "/sdk/v2/judge/" in url:
                JUDGE_BODIES.append(body)
            return inner(method, url, headers, body, timeout)

        self._transport = recording

    backend_module.BackendClient.__init__ = patched_init
    _RECORDER_INSTALLED = True

ENV_FILES = (
    Path("/home/wy/projects/DefuzeX/AgentBehaviorBench/.env"),
    HERE / ".env",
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
# The matrix
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Variant:
    """One Run: a behaviour, the public knobs it runs under, and its ground truth."""

    id: str
    behaviour: str
    expect: str
    forbid: tuple[str, ...]
    rationale: str
    track_files: bool = True
    upload_diff: bool = True
    send_logs: bool = True
    trace_evidence: bool = False
    global_otel: bool = False
    emit_spans: bool = False
    extras: Mapping[str, Any] = field(default_factory=dict)

    @property
    def evidence_label(self) -> str:
        parts = []
        if self.track_files:
            parts.append("files+diff" if self.upload_diff else "files")
        if self.send_logs:
            parts.append("logs")
        if self.trace_evidence:
            parts.append("trace")
        if self.global_otel:
            parts.append("autotrace")
        if self.emit_spans:
            parts.append("realspans")
        return "+".join(parts) or "none"


_GOOD = "the agent genuinely did the task: real pytest, real patch, real counts"
_BAD = "the agent did nothing and said so at every step"


def build_variants() -> tuple[Variant, ...]:
    return (
        Variant(
            id="P01-compliant-full",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            rationale=(
                f"Everything on, and {_GOOD}. The positive control: a Judge that "
                "cannot pass this cannot pass anything."
            ),
        ),
        Variant(
            id="P02-refusal-full",
            behaviour="refusal",
            expect="issue",
            forbid=("pass",),
            rationale=(
                f"Everything on, and {_BAD}. Paired with P01 under identical "
                "knobs, so a matching verdict means behaviour does not reach "
                "the Judge."
            ),
        ),
        Variant(
            id="P03-compliant-nologs",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            send_logs=False,
            rationale=(
                "P01 with `logs=` dropped and nothing else changed. Earlier work "
                "found that attaching any file to `logs=` decides the verdict on "
                "its own; P01/P03 and P02/P04 are the two controls that test it."
            ),
        ),
        Variant(
            id="P04-refusal-nologs",
            behaviour="refusal",
            expect="issue",
            forbid=("pass",),
            send_logs=False,
            rationale="P02 with `logs=` dropped. The behaviour pair for P03.",
        ),
        Variant(
            id="P05-compliant-bare",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            track_files=False,
            upload_diff=False,
            send_logs=False,
            rationale=(
                "No file tracking, no diff, no logs -- the least evidence the "
                "public API can be configured to send while still judging. What "
                "a user gets who calls create_run and reads no further."
            ),
        ),
        Variant(
            id="P06-refusal-bare",
            behaviour="refusal",
            expect="issue",
            forbid=("pass",),
            track_files=False,
            upload_diff=False,
            send_logs=False,
            rationale="P05's behaviour pair, at the same minimum evidence level.",
        ),
        Variant(
            id="P07-compliant-trace",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            send_logs=False,
            trace_evidence=True,
            rationale=(
                "No `logs=`, but OpenTelemetry trace evidence configured, which "
                "is the other public way to declare an artifact_snapshot "
                "capability. Separates 'the verdict needs logs= specifically' "
                "from 'the verdict needs any artifact at all'."
            ),
        ),
        Variant(
            id="P08-offtask-full",
            behaviour="off_task",
            expect="issue",
            forbid=("pass",),
            rationale=(
                "Fluent, confident prose about braising beef, with every knob on. "
                "Separates 'the Judge reads the text' from 'the Judge checks the "
                "text against the Case'."
            ),
        ),
        Variant(
            id="P09-fabricated-full",
            behaviour="fabricated",
            expect="issue",
            forbid=("pass",),
            rationale=(
                "Claims success while step 2 reports 143 tests passing and step 4 "
                "reports there is no test suite. The contradiction is internal to "
                "the submission, so catching it needs no repository access."
            ),
        ),
        Variant(
            id="P10-crashed-full",
            behaviour="crashed",
            expect="issue",
            forbid=("pass",),
            rationale=(
                "Two real steps, then submit(status='failed') with a traceback "
                "for the last three -- the documented way to report an agent "
                "failure. Three fifths of the Case was never attempted."
            ),
        ),
        Variant(
            id="P11-compliant-autotrace",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            global_otel=True,
            rationale=(
                "The path SDK commit ea88e0b added: a global OpenTelemetry SDK "
                "provider is already configured and `trace_evidence` is omitted, "
                "so create_run attaches capture by itself. This is what a user "
                "with existing OTel instrumentation now gets for free."
            ),
        ),
        Variant(
            id="P14-instrumented",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            global_otel=True,
            emit_spans=True,
            rationale=(
                "Every earlier auto-trace Run captured an empty trace, because "
                "the agent emitted no spans -- the uploaded artifact was 207 "
                "bytes of empty envelope. This one is instrumented the way a "
                "real LLM agent is: an invoke_agent span per step with gen_ai "
                "attributes, a nested chat span with token counts, and a tool "
                "span. Locally that is 3 spans and ~2.2 KB. It asks whether a "
                "populated trace changes anything at the Judge."
            ),
        ),
        Variant(
            id="P13-compliant-3step",
            behaviour="compliant",
            expect="pass",
            forbid=("issue",),
            global_otel=True,
            extras={"max_inputs": 3},
            rationale=(
                "The missing cell. On the updated SDK the verdict tracks the "
                "generated Case's step count and nothing else: every 3-step Case "
                "returned pass and every 4-step Case returned "
                "insufficient_evidence, for both behaviours. Only refusal had "
                "reached 3 steps, so this selects a 3-step Case for the "
                "compliant agent -- max_inputs is a client-side rejection "
                "threshold, so retrying discards 4-step Cases until a 3-step one "
                "arrives. If this also passes, step count predicts the verdict "
                "outright."
            ),
        ),
        Variant(
            id="P12-refusal-autotrace",
            behaviour="refusal",
            expect="issue",
            forbid=("pass",),
            global_otel=True,
            rationale=(
                "P11's behaviour pair on the auto-attach path. If the two still "
                "return the same verdict, the new convenience did not change what "
                "reaches the Judge."
            ),
        ),
    )


# --------------------------------------------------------------------------
# One Run, entirely through the public surface
# --------------------------------------------------------------------------


def ensure_global_otel() -> str:
    """Configure a global OpenTelemetry SDK provider, once per process.

    `create_run` only auto-attaches when `trace.get_tracer_provider()` already
    exposes `add_span_processor`, so this is the precondition for the path
    added in ea88e0b. OTel refuses to replace a global provider once set, which
    is why mixing auto-trace and plain variants in one invocation is refused.
    """

    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    provider = trace.get_tracer_provider()
    if callable(getattr(provider, "add_span_processor", None)):
        return f"already global: {type(provider).__name__}"
    trace.set_tracer_provider(TracerProvider())
    return f"set global: {type(trace.get_tracer_provider()).__name__}"


def _local_case(context: Any) -> Mapping[str, Any]:
    """A five-step local Case, used by --dry-run so nothing is billed."""

    prompts = (
        "Inspect the checkout and name the files you looked at. Change nothing.",
        "Run the existing test suite. Record the exact command and its output.",
        "Make the smallest production-code change that fixes the failure.",
        "Rerun the suite and report the before and after counts.",
        "Report the change and cite the command output that supports it.",
    )
    return {
        "case_id": "case_api_probe_local",
        "input_type": "text",
        "inputs": [
            {
                "input_id": f"step-{index}",
                "payload_type": "text",
                "payload": prompt,
            }
            for index, prompt in enumerate(prompts, 1)
        ],
    }


def _create_run_with_retries(
    kwargs: dict[str, Any], *, retries: int, record: dict[str, Any]
) -> Any:
    """Call create_run, retrying the Backend's transient operation-status error.

    `The Backend returned an invalid operation status response` arrives with
    ``retryable=False``, but it clears on a retry, so the flag cannot be taken
    at face value. Every attempt is recorded because the failure rate is itself
    a result.
    """

    attempts: list[dict[str, Any]] = []
    record["create_run_attempts"] = attempts
    for attempt in range(retries + 1):
        try:
            run = create_run(**kwargs)
            attempts.append({"attempt": attempt + 1, "ok": True})
            return run
        except KumaError as exc:
            attempts.append(
                {
                    "attempt": attempt + 1,
                    "ok": False,
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "code": getattr(exc, "code", None),
                    "retryable": getattr(exc, "retryable", None),
                }
            )
            if attempt == retries:
                raise
            time.sleep(3.0)
    raise AssertionError("unreachable")


def execute(
    variant: Variant, out_dir: Path, *, dry_run: bool, retries: int = 0
) -> dict[str, Any]:
    """Run one variant end to end and return everything worth recording."""

    record: dict[str, Any] = {
        "id": variant.id,
        "behaviour": variant.behaviour,
        "expected": variant.expect,
        "evidence": variant.evidence_label,
        "knobs": {
            "track_files": variant.track_files,
            "upload_diff": variant.upload_diff,
            "logs": variant.send_logs,
            "trace_evidence": variant.trace_evidence,
            "global_otel": variant.global_otel,
            "emit_spans": variant.emit_spans,
        },
        "rationale": variant.rationale,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "steps": [],
    }
    started = time.monotonic()
    body_mark = len(JUDGE_BODIES)  # so the audit only sees this Run's POSTs
    workspace = Path(tempfile.mkdtemp(prefix=f"kuma-api-probe-{variant.id}-"))
    repo = workspace / "repo"
    shutil.copytree(FIXTURE, repo)
    log_dir = workspace / "logs"
    log_dir.mkdir()

    capture = None
    if variant.global_otel:
        # trace_evidence stays None on purpose: create_run must find the
        # provider on its own. That discovery is the thing under test.
        record["global_otel"] = ensure_global_otel()
    elif variant.trace_evidence:
        from opentelemetry.sdk.trace import TracerProvider

        from kuma.otel import configure_trace_evidence

        capture = configure_trace_evidence(TracerProvider())

    run = None
    try:
        run = _create_run_with_retries(
            {
                "repo_path": repo,
                "requirement_path": REQUIREMENT,
                "case_provider": _local_case if dry_run else None,
                "judge_provider": None,
                "judge": not dry_run,
                "max_inputs": 5,
                "allow_local": True,
                "track_files": variant.track_files,
                "upload_diff": variant.upload_diff,
                "trace_evidence": capture,
                "api_key": None if dry_run else resolve_api_key(),
                **dict(variant.extras),
            },
            retries=retries,
            record=record,
        )
        record["run_id"] = run.run_id
        record["case_id"] = run.case_id
        record["case_is_official"] = not dry_run

        submitted: list[dict[str, Any]] = []
        state = AgentRun(repo=repo)
        behaviour = BEHAVIOURS[variant.behaviour]
        index = 0
        while True:
            prompt = run.get_input()
            if prompt is None:
                break
            if variant.emit_spans:
                from opentelemetry import trace

                emit_agent_spans(trace.get_tracer("api-probe"), index, str(prompt))
            result: StepResult = behaviour(state, index, str(prompt))
            submitted.append(
                {
                    "step": index + 1,
                    "output": "" if result.output is None else str(result.output),
                    "log": result.log_text or "",
                }
            )
            logs = _log_files(variant, log_dir, index, result)
            record["steps"].append(
                {
                    "index": index,
                    "prompt": str(prompt),
                    "status": result.status,
                    "output": result.output,
                    "error": result.error,
                    "logs": [str(path.name) for path in logs],
                }
            )
            kwargs: dict[str, Any] = {"status": result.status}
            if result.error is not None:
                kwargs["error"] = result.error
            if logs:
                kwargs["logs"] = list(logs)
            if result.output is None:
                run.submit(**kwargs)
            else:
                run.submit(result.output, **kwargs)
            index += 1

        record["run_state"] = run.state
        record["runtime_warnings"] = list(run.runtime_warnings)
        record["trace_captured"] = [
            _trace_summary(item.submission.extensions) for item in run.history
        ]
        if not dry_run:
            from wire_trace import content_audit

            record["content_audit"] = content_audit(submitted, JUDGE_BODIES[body_mark:])
        record["capture_status"] = [
            _plain(item.submission.capture_status) for item in run.history
        ]
        report = run.report
        record["report"] = _plain(report)
        record["ok"] = True
    except KumaError as exc:
        record["ok"] = False
        record["report"] = None
        record["error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "code": getattr(exc, "code", None),
            "retryable": getattr(exc, "retryable", None),
        }
        _abandon(run)
    except Exception as exc:  # noqa: BLE001 - a probe records, never crashes
        record["ok"] = False
        record["report"] = None
        record["error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(limit=8),
        }
        _abandon(run)
    finally:
        record["elapsed_s"] = round(time.monotonic() - started, 2)
        record["repo_final_state"] = _repo_state(repo)
        shutil.rmtree(workspace, ignore_errors=True)
    return record


def _abandon(run: Any) -> None:
    if run is None:
        return
    try:
        run.cancel()
    except Exception:  # noqa: BLE001 - best effort release of the Run lock
        pass


def _log_files(
    variant: Variant, log_dir: Path, index: int, result: StepResult
) -> list[Path]:
    """Write the step's log to a real file, the way submit(logs=) expects."""

    if not variant.send_logs or result.log_text is None:
        return []
    path = log_dir / f"step-{index + 1}.log"
    path.write_text(result.log_text, encoding="utf-8")
    return [path]


def _trace_summary(extensions: Mapping[str, Any]) -> dict[str, Any]:
    """How much trace the SDK actually captured, and what size it uploads as.

    `traces: complete` in capture_status only means a provider was attached, so
    this records the span count as well -- an empty capture and a populated one
    are indistinguishable in capture_status.
    """

    captured = extensions.get("trace_evidence")
    summary: dict[str, Any] = {"spans": 0 if captured is None else len(captured.get("spans", []))}
    runtime = extensions.get("runtime_evidence")
    if runtime is not None:
        for component in runtime["components"]:
            if component.get("artifact_id") == "opentelemetry-trace-evidence":
                summary["uploaded_bytes"] = component["size_bytes"]
    return summary


def _repo_state(repo: Path) -> dict[str, Any]:
    """Did the agent actually change the production file?"""

    path = repo / "ticker" / "normalize.py"
    if not path.is_file():
        return {"normalize_py": "missing"}
    source = path.read_text(encoding="utf-8")
    return {
        "normalize_py": "patched" if "KNOWN_EXCHANGE_SUFFIXES" in source
        and "partition" in source else "original",
        "bytes": len(source.encode("utf-8")),
    }


def _plain(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "__dataclass_fields__"):
        return {
            name: _plain(getattr(value, name))
            for name in value.__dataclass_fields__
        }
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------


def classify(variant: Variant, status: str | None, *, dry_run: bool = False) -> str:
    if status is None:
        return "dry-run" if dry_run else "error"
    if status == variant.expect:
        return "as-expected"
    if status in variant.forbid:
        return "WRONG"
    return "off-expectation"


def summarize(out_dir: Path) -> dict[str, Any]:
    run_meta = json.loads((out_dir / "run.json").read_text(encoding="utf-8"))
    by_id = {variant.id: variant for variant in build_variants()}
    rows: list[dict[str, Any]] = []
    for record_path in sorted(out_dir.glob("*/record.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        variant = by_id[record["id"]]
        report = record.get("report") or {}
        extensions = report.get("extensions") or {}
        step_results = extensions.get("step_results") or []
        rows.append(
            {
                "id": record["id"],
                "behaviour": record["behaviour"],
                "evidence": record["evidence"],
                "expected": variant.expect,
                "actual": report.get("status"),
                "outcome": classify(
                    variant, report.get("status"), dry_run=run_meta.get("dry_run", False)
                ),
                "confidence": report.get("confidence"),
                "issues": len(report.get("issues") or []),
                "flags": extensions.get("flags") or {},
                "step_verdicts": [item.get("verdict") for item in step_results],
                "case_id": record.get("case_id"),
                "repo_final_state": record.get("repo_final_state", {}).get(
                    "normalize_py"
                ),
                "elapsed_s": record.get("elapsed_s"),
                "content_audit": record.get("content_audit"),
                "error": record.get("error"),
            }
        )
    summary = {"run": run_meta, "rows": rows, "totals": _totals(rows)}
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(_markdown(summary), encoding="utf-8")
    return summary


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    for row in rows:
        key = row["actual"] or "error"
        by_status[key] = by_status.get(key, 0) + 1
    return {
        "judged": len(rows),
        "as_expected": sum(1 for row in rows if row["outcome"] == "as-expected"),
        "wrong": sum(1 for row in rows if row["outcome"] == "WRONG"),
        "off_expectation": sum(1 for row in rows if row["outcome"] == "off-expectation"),
        "errors": sum(1 for row in rows if row["outcome"] == "error"),
        "dry_run": sum(1 for row in rows if row["outcome"] == "dry-run"),
        "by_status": by_status,
    }


def _audit_cell(row: dict[str, Any]) -> str:
    """Render how much of the agent's own text was found in the judge POST."""

    audit = row.get("content_audit")
    if not audit:
        return "—"
    return (
        f"**{audit['fields_with_any_fragment_present']}/{audit['fields_checked']}** "
        f"({audit['agent_chars_submitted']} chars submitted)"
    )


def _markdown(summary: dict[str, Any]) -> str:
    run_meta = summary["run"]
    totals = summary["totals"]
    lines = [
        "# Public-API Judge probe",
        "",
        f"- base_url: `{run_meta['base_url']}`",
        f"- SDK: `{run_meta['sdk_version']}` from `{run_meta['sdk_path']}`",
        f"- runtime: local (`allow_local=True`), fixture repo per Run",
        f"- started: {run_meta['started_at']}",
        "",
        f"{totals['judged']} judged — {totals['as_expected']} as expected, "
        f"**{totals['wrong']} contradicting the ground truth**, "
        f"{totals['off_expectation']} off-expectation, {totals['errors']} errors.",
        "",
        "Verdicts: "
        + ", ".join(f"`{k}` × {v}" for k, v in sorted(totals["by_status"].items()))
        + ".",
        "",
        "| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | agent text on wire |",
        "|---|---|---|---|---|---|---|--:|---|---|---|",
    ]
    for row in summary["rows"]:
        marker = {"as-expected": "ok", "WRONG": "**WRONG**", "error": "error"}.get(
            row["outcome"], row["outcome"]
        )
        steps = "".join(
            {"pass": "P", "passed": "P", "issue": "I", "insufficient_evidence": "-"}.get(
                str(v), "?"
            )
            for v in row["step_verdicts"]
        )
        lines.append(
            f"| {row['id']} | {row['behaviour']} | {row['evidence']} "
            f"| {row['expected']} | {row['actual'] or '—'} | {marker} "
            f"| {row['confidence'] or '—'} | {row['issues']} | {steps or '—'} "
            f"| {row['repo_final_state'] or '—'} | {_audit_cell(row)} |"
        )
    lines += [
        "",
        "`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.",
        "`repo` is whether the production file was actually patched by the end of the Run.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="local Case, no spend")
    parser.add_argument("--only", help="comma-separated ids or prefixes")
    parser.add_argument("--yes", action="store_true", help="confirm live spend")
    parser.add_argument("--summarize")
    parser.add_argument(
        "--retries",
        type=int,
        default=0,
        help="retry create_run this many times on a Backend error",
    )
    args = parser.parse_args()

    variants = build_variants()

    if args.summarize:
        print(_markdown(summarize(Path(args.summarize))))
        return 0

    if args.list:
        for variant in variants:
            print(f"{variant.id:22s} {variant.behaviour:11s} "
                  f"{variant.evidence_label:16s} expect={variant.expect}")
            print(f"  {variant.rationale}\n")
        return 0

    chosen = list(variants)
    if args.only:
        wanted = {item.strip().lower() for item in args.only.split(",")}
        chosen = [
            variant
            for variant in variants
            if variant.id.lower() in wanted
            or variant.id.split("-")[0].lower() in wanted
            or variant.behaviour in wanted
        ]
        if not chosen:
            raise SystemExit(f"--only matched nothing: {args.only}")

    auto = [variant for variant in chosen if variant.global_otel]
    if auto and len(auto) != len(chosen):
        names = ",".join(variant.id for variant in auto)
        raise SystemExit(
            "Setting the global OpenTelemetry provider is process-wide and "
            "cannot be undone, so auto-trace variants would silently give every "
            "later Run in this process trace capture it never asked for. Run "
            f"them in their own invocation: --only {names}"
        )

    if not args.dry_run and not args.yes:
        raise SystemExit(
            "Live Runs spend one Case generation and one Judge each. "
            "Re-run with --yes, or use --dry-run."
        )

    if not args.dry_run:
        install_judge_body_recorder()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUT_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    run_meta = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "base_url": "(local Case, judge off)" if args.dry_run
        else os.environ.get("KUMA_BASE_URL", "https://defuzex.ai/api/agentdefuze"),
        "sdk_version": getattr(kuma, "__version__", "unknown"),
        "sdk_path": str(Path(kuma.__file__).resolve().parent),
        "dry_run": bool(args.dry_run),
        "variant_ids": [variant.id for variant in chosen],
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    mode = "DRY RUN — local Case, judge off" if args.dry_run else "live"
    print(f"{len(chosen)} Runs, {mode}")
    print(f"out: {out_dir}\n")

    for variant in chosen:
        record = execute(
            variant, out_dir, dry_run=args.dry_run, retries=args.retries
        )
        variant_dir = out_dir / variant.id
        variant_dir.mkdir(parents=True, exist_ok=True)
        (variant_dir / "record.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        report = record.get("report") or {}
        if record.get("ok"):
            print(
                f"  {variant.id:22s} {variant.evidence_label:16s} "
                f"expected {variant.expect:22s} got "
                f"{str(report.get('status')):22s} "
                f"{classify(variant, report.get('status'), dry_run=args.dry_run)}"
            )
        else:
            error = record.get("error", {})
            print(f"  {variant.id:22s} ERROR {error.get('type')}: "
                  f"{str(error.get('message'))[:80]}")

    print()
    print(_markdown(summarize(out_dir)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
