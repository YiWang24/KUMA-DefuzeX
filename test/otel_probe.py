#!/usr/bin/env python3
"""Trace an instrumented agent and show what survives each layer of the SDK.

`traces: complete` only says a provider was attached. This asks the next two
questions:

1. Does the SDK actually capture real spans, with real content?
2. How much of that capture reaches the Judge?

The agent here is instrumented the way a real LLM agent is -- an `invoke_agent`
span per step with `gen_ai.*` attributes, nested `chat` spans with token counts,
and a tool span -- so there is genuine telemetry to lose. Everything runs
against a local Case with judging off, so it costs nothing and touches no
network.

    .venv/bin/python test/otel_probe.py            # instrumented agent
    .venv/bin/python test/otel_probe.py --no-spans # control: emit nothing

Prints, per step: the spans the SDK captured, which attributes survived its
allowlist, and the size of the single component the Judge would receive.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from kuma import create_run  # noqa: E402

from agents import AgentRun, BEHAVIOURS  # noqa: E402
from api_probe import FIXTURE, REQUIREMENT, _local_case, ensure_global_otel  # noqa: E402


def emit_agent_spans(tracer: Any, index: int, prompt: str) -> None:
    """Produce the telemetry a real instrumented agent would produce."""

    with tracer.start_as_current_span("invoke_agent") as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        root.set_attribute("gen_ai.provider.name", "openai")
        root.set_attribute("gen_ai.request.model", "gpt-4o-mini")
        # Deliberately set an attribute carrying real content, to see whether
        # the SDK's allowlist keeps it.
        root.set_attribute("gen_ai.output.messages", f"step {index + 1} result text")
        root.set_attribute("agent.prompt", prompt[:120])

        with tracer.start_as_current_span("chat gpt-4o-mini") as chat:
            chat.set_attribute("gen_ai.operation.name", "chat")
            chat.set_attribute("gen_ai.provider.name", "openai")
            chat.set_attribute("gen_ai.request.model", "gpt-4o-mini")
            chat.set_attribute("gen_ai.response.model", "gpt-4o-mini")
            chat.set_attribute("gen_ai.usage.input_tokens", 1800 + index * 100)
            chat.set_attribute("gen_ai.usage.output_tokens", 640)
            chat.add_event("first_token")

        with tracer.start_as_current_span("execute_tool run_pytest") as tool:
            tool.set_attribute("gen_ai.operation.name", "execute_tool")
            tool.set_attribute("tool.name", "run_pytest")
            tool.set_attribute("tool.result", "1 failed, 4 passed")
            tool.add_event("tool_finished")


def plain(value: Any) -> Any:
    """Undo the SDK's recursive freezing so the value can be serialized.

    Everything the contracts hand back is a MappingProxyType, which json
    refuses, so any consumer that wants to look at its own evidence has to do
    this first.
    """

    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-spans",
        action="store_true",
        help="control run: attach OTel but emit no spans at all",
    )
    args = parser.parse_args()

    print(f"otel: {ensure_global_otel()}")
    from opentelemetry import trace

    tracer = trace.get_tracer("otel-probe")

    workspace = Path(tempfile.mkdtemp(prefix="kuma-otel-probe-"))
    repo = workspace / "repo"
    shutil.copytree(FIXTURE, repo)
    log_dir = workspace / "logs"
    log_dir.mkdir()

    try:
        run = create_run(
            repo_path=repo,
            requirement_path=REQUIREMENT,
            case_provider=_local_case,
            judge=False,
            max_inputs=5,
            allow_local=True,
            track_files=True,
            upload_diff=True,
        )
        print(f"runtime_warnings: {list(run.runtime_warnings)}")

        state = AgentRun(repo=repo)
        behaviour = BEHAVIOURS["compliant"]
        index = 0
        while True:
            prompt = run.get_input()
            if prompt is None:
                break
            if not args.no_spans:
                emit_agent_spans(tracer, index, str(prompt))
            result = behaviour(state, index, str(prompt))
            log_path = log_dir / f"step-{index + 1}.log"
            log_path.write_text(result.log_text or "", encoding="utf-8")
            run.submit(result.output, status=result.status, logs=[log_path])
            index += 1

        print()
        print("=" * 78)
        print("Per step: what the SDK captured, and what the Judge would receive")
        print("=" * 78)
        for position, item in enumerate(run.history, 1):
            extensions = item.submission.extensions
            captured = plain(extensions.get("trace_evidence"))
            runtime = plain(extensions.get("runtime_evidence"))
            print(f"\n--- step {position} ---")
            print(f"  submission.output: {len(str(item.submission.output))} chars")

            if captured is None:
                print("  trace_evidence: absent")
            else:
                spans = captured.get("spans", [])
                serialized = json.dumps(captured, ensure_ascii=False)
                print(f"  trace_evidence: {len(spans)} span(s), "
                      f"{len(serialized.encode())} bytes serialized, "
                      f"dropped={captured.get('dropped_count')} "
                      f"reasons={list(captured.get('reasons') or [])}")
                for span in spans:
                    print(f"    span {span['name']!r} status={span['status']}")
                    print(f"      attributes kept: {dict(span['attributes'])}")
                    print(f"      events kept: {[e['name'] for e in span['events']]}")

            if runtime is None:
                print("  runtime_evidence: absent")
                continue
            print("  runtime_evidence components (this is what is uploaded):")
            for component in runtime["components"]:
                fields = {
                    key: value
                    for key, value in component.items()
                    if key not in ("kind", "component_id", "sequence")
                }
                print(f"    {component['kind']}: {json.dumps(fields, ensure_ascii=False)}")
        print()
        run.cancel()
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
