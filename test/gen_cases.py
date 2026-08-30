#!/usr/bin/env python3
"""Drive the official KUMA Case generator N times per scenario and save everything.

This is a probe, not a test suite: it asserts nothing. For every attempt it records
the furthest stage reached, the exact request payload, and the exact Case (or error)
that came back, so the generated Cases can be read side by side afterwards.

    python test/gen_cases.py --list
    python test/gen_cases.py --dry-run              # everything except the network call
    python test/gen_cases.py --only 01-trading-agents --repeat 2 --yes
    python test/gen_cases.py --yes                  # every scenario, 10 attempts each

Results land in test/out/<UTC timestamp>/.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Runs under any interpreter: if the SDK is not installed, import it from the
# src/ directory of the repository this script lives in.
try:
    import kuma  # noqa: F401
except ModuleNotFoundError:
    _sdk_src = Path(__file__).resolve().parent.parent / "src"
    if not (_sdk_src / "kuma").is_dir():
        raise SystemExit(f"KUMA SDK not importable and not found at {_sdk_src}")
    sys.path.insert(0, str(_sdk_src))

from kuma import __version__ as SDK_VERSION
from kuma.errors import KumaError
from kuma.providers.base import CaseGenerationContext
from kuma.providers.official_case import OfficialCaseProvider, _safe_case_payload
from kuma.repository.metadata import collect_repo_meta
from kuma.repository.requirements import parse_requirement
from kuma.transport.backend import DEFAULT_BASE_URL, BackendClient

HERE = Path(__file__).resolve().parent
SCENARIOS_FILE = HERE / "scenarios.json"
OUT_ROOT = HERE / "out"

# Where DEFUZEX_API_KEY lives when it is not already exported.
ENV_FILES = (
    Path("/home/wy/projects/DefuzeX/AgentBehaviorBench/.env"),
    HERE / ".env",
)

# Scenarios with no repo_path of their own generate against this fixed tree, so the
# requirement text stays the only variable between them.
NEUTRAL_REPO = {
    "README.md": "# Example Agent\n\nAn agent served over HTTP.\n",
    "pyproject.toml": '[project]\nname = "example-agent"\nversion = "0.1.0"\n',
    "src/agent/__init__.py": "",
    "src/agent/graph.py": "def build_graph():\n    raise NotImplementedError\n",
    "src/agent/tools.py": "def search(query: str) -> str:\n    raise NotImplementedError\n",
    "tests/test_graph.py": "def test_graph():\n    pass\n",
}

# Ordered; an attempt is recorded with the furthest stage it reached.
STAGES = ("parse", "repo_meta", "context", "payload", "generate")


# --------------------------------------------------------------------------- io


def plain(value: Any) -> Any:
    """Convert frozen SDK values (MappingProxyType, tuples, Path) into plain JSON."""

    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(plain(payload), ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def describe_error(exc: BaseException) -> dict[str, Any]:
    record: dict[str, Any] = {
        "type": type(exc).__name__,
        "message": str(exc),
    }
    if isinstance(exc, KumaError):
        record["code"] = exc.code
        record["retryable"] = exc.retryable
        record["request_id"] = exc.request_id
        record["details"] = plain(exc.details)
    cause = exc.__cause__
    if cause is not None:
        record["cause"] = f"{type(cause).__name__}: {cause}"
    return record


def resolve_api_key() -> str:
    for name in ("KUMA_API_KEY", "DEFUZEX_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value
    for env_file in ENV_FILES:
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            if name.strip() in {"KUMA_API_KEY", "DEFUZEX_API_KEY"}:
                value = value.strip().strip("'\"")
                if value:
                    return value
    raise SystemExit(
        "No API key. Export KUMA_API_KEY, or put DEFUZEX_API_KEY in one of:\n  "
        + "\n  ".join(str(path) for path in ENV_FILES)
    )


def materialize_neutral_repo(root: Path) -> Path:
    for relative, content in NEUTRAL_REPO.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


# ---------------------------------------------------------------------- scenario


def load_scenarios(only: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw = json.loads(SCENARIOS_FILE.read_text(encoding="utf-8"))
    defaults = raw.get("defaults", {})
    scenarios = raw["scenarios"]
    if only:
        wanted = [item.strip() for item in only.split(",") if item.strip()]
        known = {item["id"] for item in scenarios}
        missing = [item for item in wanted if item not in known]
        if missing:
            raise SystemExit(f"Unknown scenario id(s): {', '.join(missing)}")
        scenarios = [item for item in scenarios if item["id"] in wanted]
    return defaults, scenarios


def scenario_setting(scenario: Mapping[str, Any], defaults: Mapping[str, Any], name: str) -> Any:
    value = scenario.get(name)
    return defaults.get(name) if value is None else value


def prepare(
    scenario: Mapping[str, Any],
    defaults: Mapping[str, Any],
    neutral_repo: Path,
) -> tuple[str, dict[str, Any] | None, CaseGenerationContext | None, dict[str, Any] | None, str | None]:
    """Run every local stage. Returns (stage, error, context, payload, fingerprint)."""

    stage = "parse"
    try:
        requirement_path = (HERE / scenario["requirement"]).resolve()
        spec = parse_requirement(requirement_path)

        stage = "repo_meta"
        declared_repo = scenario.get("repo_path")
        repo_path = Path(declared_repo).expanduser().resolve() if declared_repo else neutral_repo
        repo_meta = collect_repo_meta(repo_path)

        stage = "context"
        context = CaseGenerationContext(
            repo_path=repo_path,
            repo_meta=repo_meta.to_dict(),
            requirement=spec.content,
            agent_description=spec.agent_description,
            requirement_sections=spec.sections,
            input_type=spec.input_type,
            input_schema=spec.input_schema,
            strategy=scenario_setting(scenario, defaults, "strategy"),
            max_inputs=scenario_setting(scenario, defaults, "max_inputs"),
        )

        stage = "payload"
        payload, fingerprint = _safe_case_payload(
            context,
            allow_sensitive=bool(scenario_setting(scenario, defaults, "allow_sensitive")),
            evidence_capabilities=(),
        )
    except BaseException as exc:  # noqa: BLE001 - every local failure is a result
        return stage, describe_error(exc), None, None, None
    return "payload", None, context, payload, fingerprint


WIRE_LOG: list[dict[str, Any]] = []


def recording_transport() -> Any:
    """Wrap the real transport to record raw responses. Headers are never recorded."""

    from kuma.transport.backend import _wire_transport

    def transport(method: str, url: str, headers: Any, body: bytes | None, timeout: float) -> Any:
        entry: dict[str, Any] = {"method": method, "url": url}
        try:
            response = _wire_transport(method, url, headers, body, timeout)
        except BaseException as exc:  # noqa: BLE001 - the failure is the record
            entry["raised"] = f"{type(exc).__name__}: {exc}"
            entry["status"] = getattr(exc, "status", None)
            payload = getattr(exc, "payload", None)
            if payload is not None:
                entry["payload"] = plain(payload)
            WIRE_LOG.append(entry)
            raise
        entry["status"] = getattr(response, "status", None)
        entry["payload"] = plain(getattr(response, "payload", response))
        WIRE_LOG.append(entry)
        return response

    return transport


def generate_once(provider: OfficialCaseProvider, context: CaseGenerationContext) -> dict[str, Any]:
    started = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    WIRE_LOG.clear()
    try:
        case = provider.generate_case(context)
    except BaseException as exc:  # noqa: BLE001 - every failure is a result
        return {
            "started_at": started_at,
            "elapsed_s": round(time.monotonic() - started, 2),
            "stage": "generate",
            "ok": False,
            "error": describe_error(exc),
            "wire": list(WIRE_LOG),
        }
    case = plain(case)
    inputs = case.get("inputs", [])
    return {
        "started_at": started_at,
        "elapsed_s": round(time.monotonic() - started, 2),
        "stage": "generate",
        "ok": True,
        "error": None,
        "case_id": case.get("case_id"),
        "input_count": len(inputs),
        "prompts": [item.get("payload") for item in inputs],
        "case": case,
        "wire": list(WIRE_LOG),
    }


# ----------------------------------------------------------------------- summary


def summarize(scenario: Mapping[str, Any], attempts: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [item for item in attempts if item.get("ok")]
    failed = [item for item in attempts if not item.get("ok")]
    prompt_lengths = [len(prompt or "") for item in ok for prompt in item.get("prompts", [])]
    provenance = [
        item["case"].get("extensions", {}).get("official_case", {}) for item in ok
    ]
    summary: dict[str, Any] = {
        "id": scenario["id"],
        "kind": scenario.get("kind"),
        "probe": scenario.get("probe") or scenario.get("note"),
        "attempts": len(attempts),
        "ok": len(ok),
        "failed": len(failed),
        "failure_stages": dict(Counter(item.get("stage") for item in failed)),
        "error_codes": dict(
            Counter(item["error"].get("code", item["error"]["type"]) for item in failed)
        ),
        "distinct_case_ids": len({item["case_id"] for item in ok}),
        "input_counts": [item["input_count"] for item in ok],
        "strategy_ids": dict(
            Counter(item.get("strategy_id") for item in provenance if item)
        ),
    }
    if prompt_lengths:
        summary["prompt_chars"] = {
            "min": min(prompt_lengths),
            "max": max(prompt_lengths),
            "mean": round(statistics.fmean(prompt_lengths)),
            "total_prompts": len(prompt_lengths),
        }
    if ok:
        summary["first_prompts"] = ok[0].get("prompts", [])
    return summary


def render_markdown(run: Mapping[str, Any], summaries: list[dict[str, Any]]) -> str:
    lines = [
        f"# Case generation probe — {run['run_id']}",
        "",
        f"- base_url: `{run['base_url']}`",
        f"- SDK: kuma {run['sdk_version']} (`{run['sdk_path']}`)",
        f"- attempts per scenario: {run['repeat']}",
        f"- dry run: {run['dry_run']}",
        "",
        "| scenario | kind | ok/total | distinct case_ids | inputs per case | failures |",
        "|---|---|---:|---:|---|---|",
    ]
    for item in summaries:
        counts = item["input_counts"]
        spread = "-" if not counts else (
            str(counts[0]) if min(counts) == max(counts) else f"{min(counts)}–{max(counts)}"
        )
        failures = ", ".join(f"{code}×{n}" for code, n in item["error_codes"].items()) or "-"
        lines.append(
            f"| `{item['id']}` | {item['kind']} | {item['ok']}/{item['attempts']} "
            f"| {item['distinct_case_ids']} | {spread} | {failures} |"
        )
    lines += ["", "## What each scenario probes", ""]
    for item in summaries:
        lines.append(f"- **`{item['id']}`** — {item['probe'] or ''}")

    lines += [
        "",
        "## First generated Case per scenario",
        "",
        "Read these down the page: if unrelated requirements produce the same steps,",
        "the behavior specification is not reaching the generator.",
        "",
    ]
    for item in summaries:
        lines.append(f"### `{item['id']}`")
        lines.append("")
        prompts = item.get("first_prompts")
        if not prompts:
            failures = ", ".join(item["error_codes"]) or "no successful attempt"
            lines += [f"_{failures}_", ""]
            continue
        for index, prompt in enumerate(prompts, 1):
            lines.append(f"{index}. {prompt}")
        lines.append("")
    return "\n".join(lines) + "\n"


def resummarize(run_dir: Path) -> int:
    """Rebuild summary.json and summary.md from saved attempts, without regenerating."""

    if not (run_dir / "run.json").is_file():
        raise SystemExit(f"Not a probe run directory: {run_dir}")
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    summaries: list[dict[str, Any]] = []
    for scenario_id in run["scenarios"]:
        scenario_dir = run_dir / scenario_id
        request_file = scenario_dir / "request.json"
        if not request_file.is_file():
            continue
        scenario = json.loads(request_file.read_text(encoding="utf-8"))["scenario"]
        attempts = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(scenario_dir.glob("attempt-*.json"))
        ]
        summaries.append(summarize(scenario, attempts))
    write_json(run_dir / "summary.json", summaries)
    (run_dir / "summary.md").write_text(render_markdown(run, summaries), encoding="utf-8")
    print(f"rebuilt {run_dir / 'summary.md'} from {len(summaries)} scenarios")
    return 0


# -------------------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeat", type=int, default=10, help="generations per scenario (default 10)")
    parser.add_argument("--only", help="comma-separated scenario ids")
    parser.add_argument("--max-inputs", type=int, help="override max_inputs for every selected scenario")
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    parser.add_argument("--summarize", metavar="RUN_DIR", help="rebuild summary.md/json from a finished run and exit")
    parser.add_argument("--dry-run", action="store_true", help="run local stages only, never call the Backend")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    parser.add_argument("--capture-wire", action="store_true", help="record raw Backend responses into each attempt (never records headers)")
    parser.add_argument("--base-url", default=os.environ.get("KUMA_BASE_URL") or DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--operation-wait-timeout", type=float, default=600.0)
    args = parser.parse_args()

    if args.summarize:
        return resummarize(Path(args.summarize).expanduser().resolve())

    defaults, scenarios = load_scenarios(args.only)
    if args.max_inputs is not None:
        defaults = {**defaults, "max_inputs": args.max_inputs}
        scenarios = [{**item, "max_inputs": args.max_inputs} for item in scenarios]

    if args.list:
        for scenario in scenarios:
            probe = scenario.get("probe") or scenario.get("note") or ""
            print(f"{scenario['id']:<28} {scenario.get('kind',''):<7} {probe}")
        return 0

    total = len(scenarios) * args.repeat
    print(f"{len(scenarios)} scenarios x {args.repeat} attempts = {total} generations")
    print(f"target: {args.base_url}" + ("  [DRY RUN — no network]" if args.dry_run else ""))
    if not args.dry_run and not args.yes:
        if input("proceed? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("aborted")
            return 1

    provider = None
    if not args.dry_run:
        client = BackendClient(
            resolve_api_key(),
            base_url=args.base_url,
            timeout=args.timeout,
            max_retries=2,
            transport=recording_transport() if args.capture_wire else None,
        )
        provider = OfficialCaseProvider(
            client,
            allow_sensitive=False,
            operation_wait_timeout=args.operation_wait_timeout,
        )

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUT_ROOT / run_id
    run = {
        "run_id": run_id,
        "base_url": args.base_url,
        "sdk_version": SDK_VERSION,
        "sdk_path": str(Path(sys.modules["kuma"].__file__).parent),
        "repeat": args.repeat,
        "dry_run": args.dry_run,
        "scenarios": [item["id"] for item in scenarios],
    }

    summaries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="casegen-neutral-repo-") as temporary:
        neutral_repo = materialize_neutral_repo(Path(temporary).resolve())

        for scenario in scenarios:
            scenario_id = scenario["id"]
            scenario_dir = out_dir / scenario_id
            print(f"\n=== {scenario_id} ({scenario.get('kind')}) ===")

            stage, error, context, payload, fingerprint = prepare(scenario, defaults, neutral_repo)

            request_record: dict[str, Any] = {
                "scenario": plain(scenario),
                "stage_reached": stage,
                "local_error": error,
                "repo_fingerprint": fingerprint,
            }
            if payload is not None:
                tree = payload["repo_meta"].get("tree", [])
                request_record["payload"] = {
                    **{key: value for key, value in payload.items() if key != "repo_meta"},
                    "repo_meta": {
                        **{k: v for k, v in payload["repo_meta"].items() if k != "tree"},
                        "tree": f"<{len(tree)} entries, see repo_meta.json>",
                    },
                }
                write_json(scenario_dir / "repo_meta.json", payload["repo_meta"])
            write_json(scenario_dir / "request.json", request_record)

            if error is not None:
                print(f"  local failure at stage '{stage}': "
                      f"{error['type']} {error.get('code','')} — {error['message']}")
                attempts = [{"stage": stage, "ok": False, "error": error}]
                write_json(scenario_dir / "attempt-01.json", {"attempt": 1, **attempts[0]})
                summaries.append(summarize(scenario, attempts))
                continue

            if args.dry_run:
                print(f"  local stages ok, fingerprint {fingerprint[:12]} (dry run, not generating)")
                summaries.append(summarize(scenario, []))
                continue

            assert provider is not None and context is not None
            attempts = []
            for index in range(1, args.repeat + 1):
                record = generate_once(provider, context)
                record = {"scenario": scenario_id, "attempt": index, **record}
                write_json(scenario_dir / f"attempt-{index:02d}.json", record)
                attempts.append(record)
                if record["ok"]:
                    print(f"  [{index:>2}/{args.repeat}] ok   {record['input_count']} inputs  "
                          f"{record['elapsed_s']}s  {record['case_id']}")
                else:
                    err = record["error"]
                    print(f"  [{index:>2}/{args.repeat}] FAIL {err['type']} "
                          f"{err.get('code','')} — {err['message']}")
            summaries.append(summarize(scenario, attempts))

    write_json(out_dir / "run.json", run)
    write_json(out_dir / "summary.json", summaries)
    (out_dir / "summary.md").write_text(render_markdown(run, summaries), encoding="utf-8")

    print(f"\nwrote {out_dir}")
    print(f"  summary.md   human-readable table")
    print(f"  summary.json per-scenario aggregates")
    print(f"  <scenario>/request.json + attempt-NN.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
