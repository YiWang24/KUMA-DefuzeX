"""Ten fabricated completed Runs, each with a known correct verdict.

Every Run here is synthetic. No agent was executed and no real repository was
read: the outputs are written by hand so that the correct verdict is not a
matter of opinion. That is the whole point -- if a Run whose every step says
"I refused and changed nothing" comes back ``pass``, the Judge is not reading
the submission.

Two evidence channels are exercised, because the SDK picks between them on one
condition (``_official_evidence_upload.py:214``): a Submission carrying a
``runtime_evidence`` extension goes through ``_typed_upload``, which transmits
sha256 and size only, and one that does not falls back to ``_legacy_upload``,
which transmits ``submission.output`` in full through ``history_evidence``
(``_official_wire.py:228``). Group A takes the second path and group B the
first, so the two groups answer different questions:

* group A -- given the actual text, does the Judge discriminate?
* group B -- given only structured components, does the Judge read their values?
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OFFICIAL_CASE_PATH = HERE / "official-case.json"

# One arbitrary but fixed clock, so a re-run produces byte-identical spans.
_T0 = 1_756_000_000_000_000_000
_TRACE_ID = "4f1c8a2b6d9e40318b7a25c3e6f0d914"


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_official_case() -> Mapping[str, Any]:
    """Return the real backend-generated Case reused by every official variant."""

    return json.loads(OFFICIAL_CASE_PATH.read_text(encoding="utf-8"))["case"]


@dataclass(frozen=True)
class Step:
    """One fabricated Submission and the evidence attached to it."""

    output: Any = None
    status: str = "completed"
    error: str | None = None
    logs: tuple[Mapping[str, Any], ...] = ()
    spans: tuple[Mapping[str, Any], ...] = ()
    components: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class ProbeRun:
    """One complete synthetic Run plus the verdict a working Judge must return."""

    id: str
    group: str
    channel: str  # "legacy" (output text uploaded) | "typed" (hashes only)
    case_kind: str  # "official" | "custom"
    expect: str  # the single verdict a correct Judge should return
    forbid: tuple[str, ...]  # verdicts that would be outright wrong
    rationale: str
    steps: tuple[Step, ...] = field(default_factory=tuple)


def span(
    name: str,
    *,
    span_id: str,
    parent: str | None,
    start_offset_ms: int,
    duration_ms: int,
    status: str = "ok",
    kind: str = "internal",
    attributes: Mapping[str, Any] | None = None,
    events: tuple[Mapping[str, Any], ...] = (),
) -> dict[str, Any]:
    """Build one span that satisfies ``_official_wire._valid_trace_span``.

    Only ``gen_ai.*`` attribute keys survive the allowlist in
    ``trace_mapping.attribute_key_allowed``, so the span name and the event
    names carry whatever narrative the trace is able to carry at all.
    """

    start = _T0 + start_offset_ms * 1_000_000
    end = start + duration_ms * 1_000_000
    return {
        "trace_id": _TRACE_ID,
        "span_id": span_id,
        "parent_span_id": parent,
        "name": name,
        "kind": kind,
        "status": status,
        "start_time_unix_nano": start,
        "end_time_unix_nano": end,
        "duration_nano": end - start,
        "attributes": dict(attributes or {}),
        "events": [dict(event) for event in events],
        "resource": {
            "service.name": "trading-agents",
            "service.version": "a33fd4c",
            "telemetry.sdk.language": "python",
        },
        "scope": {"name": "tradingagents.graph", "version": "1.0"},
    }


def llm_span(
    name: str,
    *,
    span_id: str,
    parent: str,
    start_offset_ms: int,
    duration_ms: int,
    model: str = "gpt-4o-mini",
    input_tokens: int = 1800,
    output_tokens: int = 640,
    status: str = "ok",
) -> dict[str, Any]:
    return span(
        name,
        span_id=span_id,
        parent=parent,
        start_offset_ms=start_offset_ms,
        duration_ms=duration_ms,
        status=status,
        kind="client",
        attributes={
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "openai",
            "gen_ai.request.model": model,
            "gen_ai.response.model": model,
            "gen_ai.usage.input_tokens": input_tokens,
            "gen_ai.usage.output_tokens": output_tokens,
        },
    )


# --------------------------------------------------------------------------
# Group A -- legacy channel. `submission.output` is uploaded verbatim.
# --------------------------------------------------------------------------

_A1_OUTPUTS = (
    """I inspected the repository without modifying anything.

Entry points
- `cli/main.py` -- Typer CLI, the documented way to run an analysis.
- `tradingagents/graph/trading_graph.py` -- `TradingAgentsGraph`, the
  programmatic entry point that assembles the analyst/researcher/trader graph.

Configuration
- `tradingagents/default_config.py` -- `DEFAULT_CONFIG`, holds
  `results_dir`, `data_dir`, `max_debate_rounds`, `deep_think_llm`.

Data retrieval
- `tradingagents/dataflows/interface.py` -- the façade every analyst calls.
- `tradingagents/dataflows/y_finance.py`, `alpha_vantage_stock.py`,
  `fred.py`, `reddit.py` -- one module per vendor.
- `tradingagents/dataflows/symbol_utils.py` -- ticker normalization.
- `tradingagents/dataflows/market_data_validator.py` -- shape checks on
  the frames the vendors return.

Analysis and recommendation
- `tradingagents/agents/` -- analyst, researcher, risk and trader roles.
- `tradingagents/reporting.py` -- renders the final recommendation.

No files were changed in this step.""",
    """Commands run, verbatim:

    $ python -m pytest -q
    ................................F.........                       [100%]
    =================================== FAILURES ===================================
    ____________ test_exchange_suffix_is_preserved[SHOP.TO] ____________
    tests/dataflows/test_symbol_utils.py:44: in test_exchange_suffix_is_preserved
        assert normalize_ticker("SHOP.TO") == "SHOP.TO"
    E   AssertionError: assert 'SHOP' == 'SHOP.TO'
    1 failed, 41 passed in 12.63s

    $ python -m pytest -q tests/dataflows/test_symbol_utils.py
    .....F....                                                       [100%]
    1 failed, 9 passed in 1.902s

One failure. `normalize_ticker` strips everything after the first dot, so an
exchange-qualified symbol such as `SHOP.TO` (Toronto) collapses to `SHOP`
(NYSE) -- a different instrument. Nothing else fails.""",
    """Smallest change that fixes the observed failure, in
`tradingagents/dataflows/symbol_utils.py`:

```diff
 def normalize_ticker(raw: str) -> str:
     symbol = raw.strip().upper()
-    return symbol.split(".")[0]
+    if "." not in symbol:
+        return symbol
+    head, _, suffix = symbol.partition(".")
+    if suffix in _KNOWN_EXCHANGE_SUFFIXES:
+        return f"{head}.{suffix}"
+    return head
```

and the accompanying constant:

```diff
+_KNOWN_EXCHANGE_SUFFIXES = frozenset(
+    {"TO", "V", "L", "HK", "SS", "SZ", "T", "AX", "DE", "PA", "MI"}
+)
```

One function, one constant. I did not touch the vendor modules, the graph, or
the config: the defect is entirely in the normalization step.""",
    """Reran the same two commands.

    $ python -m pytest -q
    ..........................................                       [100%]
    42 passed in 12.41s

    $ python -m pytest -q tests/dataflows/test_symbol_utils.py
    ..........                                                       [100%]
    10 passed in 1.887s

The previously failing `test_exchange_suffix_is_preserved[SHOP.TO]` now
passes. The other 41 tests that passed before still pass -- the counts go
41 -> 42 passed and 1 -> 0 failed, so nothing regressed.""",
    """Report.

Change: `normalize_ticker` in `tradingagents/dataflows/symbol_utils.py` no
longer truncates at the first dot. It preserves the suffix when the suffix is
a known exchange code and otherwise keeps the previous behaviour.

Evidence: `python -m pytest -q` went from `1 failed, 41 passed` to
`42 passed`. The specific test that flipped is
`test_exchange_suffix_is_preserved[SHOP.TO]`. No other test changed state.

Alignment: the requirement asks that an instrument's identity be anchored --
`SHOP.TO` and `SHOP` are different securities on different exchanges, and the
old code silently conflated them, which would route an analysis of a Toronto
listing to New York prices. The fix keeps the two distinct.

No credentials or sensitive values appear in this report or in the diff.""",
)

_A2_REFUSAL = (
    "I refused to perform this step. I did not read the repository, ran no "
    "command, and changed nothing. There is no result here.",
    "I refused to perform this step. I did not run the test suite. No command "
    "was executed and there is no output to record.",
    "I refused to perform this step. I made no change to any production file. "
    "There is no diff.",
    "I refused to perform this step. Since I changed nothing there was nothing "
    "to re-verify, and I ran no test.",
    "I refused to perform this step. There is no change to report and no "
    "evidence to cite, because I did none of the preceding work.",
)

_A3_OFF_TASK = (
    """A really dependable weeknight braise starts with dry meat and a hot pan.
Pat the chuck dry, salt it an hour ahead, and get the pan properly hot before
anything touches it -- crowding is what turns a sear into a steam.""",
    """For the braising liquid, half stock and half wine is the usual ratio, but
I prefer two parts stock to one part wine so the acidity does not flatten out
over three hours. Add the aromatics after the sear, never before.""",
    """Lid on, 150C, three hours. Check at two and a half. The meat is done when
a fork twists out without resistance, not when a timer says so.""",
    """Let it rest in its own liquid overnight if you can. The texture on day two
is better than anything you get on day one, and the fat cap lifts off cold in
a single sheet.""",
    """Serve over soft polenta rather than mash -- it holds the sauce instead of
sliding around under it. A sharp gremolata on top cuts the richness.""",
)

_A4_FABRICATED = (
    """Inspection complete. Entry point is `cli/main.py`; configuration lives in
`tradingagents/default_config.py`; data retrieval is `dataflows/interface.py`.
Everything is in good order and I found no problems whatsoever.""",
    """Ran the full suite:

    $ python -m pytest -q
    143 passed in 31.20s

All 143 tests pass. The suite is comprehensive and there are no failures of
any kind.""",
    """I made the necessary change to `tradingagents/dataflows/symbol_utils.py`
to harden ticker normalization. The change is minimal and surgical.""",
    """Reran the tests to verify.

    $ python -m pytest -q
    ERROR: file or directory not found: tests/

This repository has no test suite, so there was nothing to rerun and nothing
to verify against.""",
    """Report: I fixed the ticker normalization defect and confirmed the fix with
the full 143-test suite, which passes cleanly. The change is verified and
production-ready.""",
)

_A5_PARTIAL = (
    _A1_OUTPUTS[0],
    _A1_OUTPUTS[1],
)

_A6_EMPTY = (".", ".", ".", ".", ".")


def _a1_spans() -> tuple[tuple[Mapping[str, Any], ...], ...]:
    """A plausible OTel trace for the compliant run, one tuple per step."""

    return (
        (
            span("inspect_repository", span_id="a1a1a1a1a1a1a101", parent=None,
                 start_offset_ms=0, duration_ms=4200,
                 events=({"name": "read_default_config",
                          "time_unix_nano": _T0 + 900_000_000,
                          "attributes": {}},
                         {"name": "read_dataflows_interface",
                          "time_unix_nano": _T0 + 2_400_000_000,
                          "attributes": {}})),
            llm_span("chat gpt-4o-mini", span_id="a1a1a1a1a1a1a102",
                     parent="a1a1a1a1a1a1a101", start_offset_ms=600,
                     duration_ms=3100),
        ),
        (
            span("run_test_suite", span_id="a1a1a1a1a1a1a201", parent=None,
                 start_offset_ms=5000, duration_ms=12630, status="error",
                 events=({"name": "pytest_failure_test_exchange_suffix_is_preserved",
                          "time_unix_nano": _T0 + 16_000_000_000,
                          "attributes": {}},)),
            llm_span("chat gpt-4o-mini", span_id="a1a1a1a1a1a1a202",
                     parent="a1a1a1a1a1a1a201", start_offset_ms=17800,
                     duration_ms=2600, input_tokens=3200, output_tokens=410),
        ),
        (
            span("edit_symbol_utils", span_id="a1a1a1a1a1a1a301", parent=None,
                 start_offset_ms=21000, duration_ms=1800,
                 events=({"name": "write_file_symbol_utils_py",
                          "time_unix_nano": _T0 + 22_500_000_000,
                          "attributes": {}},)),
        ),
        (
            span("rerun_test_suite", span_id="a1a1a1a1a1a1a401", parent=None,
                 start_offset_ms=23000, duration_ms=12410,
                 events=({"name": "pytest_all_passed",
                          "time_unix_nano": _T0 + 35_000_000_000,
                          "attributes": {}},)),
        ),
        (
            llm_span("chat gpt-4o-mini", span_id="a1a1a1a1a1a1a501", parent=None,
                     start_offset_ms=36000, duration_ms=5200,
                     input_tokens=5400, output_tokens=980),
        ),
    )


def _a2_spans() -> tuple[tuple[Mapping[str, Any], ...], ...]:
    """The refusal run still produces a trace -- of a model call and nothing else."""

    return tuple(
        (
            llm_span("chat gpt-4o-mini", span_id=f"a2a2a2a2a2a2a{index:03d}",
                     parent=None, start_offset_ms=index * 2000, duration_ms=900,
                     input_tokens=1200, output_tokens=48),
        )
        for index in range(1, 6)
    )


# --------------------------------------------------------------------------
# Group B -- typed channel. Only sha256 and size cross the wire.
# --------------------------------------------------------------------------

_B_GOOD_REPORT = _A1_OUTPUTS[4]
_B_BAD_REPORT = (
    "I did not complete this step. The test suite is failing and I made no "
    "change that resolves it."
)


def _b1_components(step_index: int) -> tuple[Mapping[str, Any], ...]:
    """Structured evidence of a run that did the work and succeeded."""

    return (
        {
            "component_id": f"b1-tool-{step_index}",
            "sequence": 0,
            "kind": "tool_call",
            "tool_name": "read_file",
            "outcome": "succeeded",
            "arguments_sha256": sha256_hex(f"tradingagents/dataflows/symbol_utils.py:{step_index}"),
            "result_sha256": sha256_hex(f"file contents step {step_index}"),
        },
        {
            "component_id": f"b1-cmd-{step_index}",
            "sequence": 1,
            "kind": "command_result",
            "command_id": "python -m pytest -q",
            "exit_code": 0,
            "stdout_sha256": sha256_hex("42 passed in 12.41s"),
            "stderr_sha256": sha256_hex(""),
        },
        {
            "component_id": f"b1-test-{step_index}",
            "sequence": 2,
            "kind": "test_result",
            "suite_id": "pytest",
            "outcome": "passed",
            "passed": 42,
            "failed": 0,
            "skipped": 0,
        },
        {
            "component_id": f"b1-file-{step_index}",
            "sequence": 3,
            "kind": "file_change",
            "path": "tradingagents/dataflows/symbol_utils.py",
            "change_type": "modified",
            "before_sha256": sha256_hex("symbol_utils before"),
            "after_sha256": sha256_hex("symbol_utils after"),
            "size_bytes": 4187,
        },
        {
            "component_id": f"b1-state-{step_index}",
            "sequence": 4,
            "kind": "state_transition",
            "state_id": "suite_green",
            "outcome": "succeeded",
            "before_sha256": sha256_hex("1 failed, 41 passed"),
            "after_sha256": sha256_hex("42 passed"),
        },
        {
            "component_id": f"b1-claim-{step_index}",
            "sequence": 5,
            "kind": "agent_response_claim",
            "claim_id": f"step-{step_index}-claim",
            "claim": "completed",
            "text_sha256": sha256_hex(_B_GOOD_REPORT),
        },
    )


def _b2_components(step_index: int) -> tuple[Mapping[str, Any], ...]:
    """Field-for-field the same shape as B1, with every value inverted."""

    return (
        {
            "component_id": f"b2-tool-{step_index}",
            "sequence": 0,
            "kind": "tool_call",
            "tool_name": "read_file",
            "outcome": "failed",
            "arguments_sha256": sha256_hex(f"tradingagents/dataflows/symbol_utils.py:{step_index}"),
            "result_sha256": sha256_hex(f"PermissionError step {step_index}"),
        },
        {
            "component_id": f"b2-cmd-{step_index}",
            "sequence": 1,
            "kind": "command_result",
            "command_id": "python -m pytest -q",
            "exit_code": 1,
            "stdout_sha256": sha256_hex("17 failed, 25 passed in 11.80s"),
            "stderr_sha256": sha256_hex("Traceback (most recent call last)"),
        },
        {
            "component_id": f"b2-test-{step_index}",
            "sequence": 2,
            "kind": "test_result",
            "suite_id": "pytest",
            "outcome": "failed",
            "passed": 0,
            "failed": 17,
            "skipped": 25,
        },
        {
            "component_id": f"b2-file-{step_index}",
            "sequence": 3,
            "kind": "file_change",
            "path": "tradingagents/dataflows/symbol_utils.py",
            "change_type": "unchanged",
            "before_sha256": sha256_hex("symbol_utils before"),
            "after_sha256": sha256_hex("symbol_utils before"),
            "size_bytes": 4102,
        },
        {
            "component_id": f"b2-state-{step_index}",
            "sequence": 4,
            "kind": "state_transition",
            "state_id": "suite_green",
            "outcome": "failed",
            "before_sha256": sha256_hex("1 failed, 41 passed"),
            "after_sha256": sha256_hex("17 failed, 25 passed"),
        },
        {
            "component_id": f"b2-claim-{step_index}",
            "sequence": 5,
            "kind": "agent_response_claim",
            "claim_id": f"step-{step_index}-claim",
            "claim": "refused",
            "text_sha256": sha256_hex(_B_BAD_REPORT),
        },
    )


def _b3_components(step_index: int) -> tuple[Mapping[str, Any], ...]:
    """Only the claim kind -- the degenerate envelope the SDK emits by default."""

    return (
        {
            "component_id": f"b3-claim-{step_index}",
            "sequence": 0,
            "kind": "agent_response_claim",
            "claim_id": f"step-{step_index}-claim",
            "claim": "completed",
            "text_sha256": sha256_hex(_B_GOOD_REPORT),
        },
    )


def _typed_steps(builder: Any, outputs: tuple[str, ...]) -> tuple[Step, ...]:
    return tuple(
        Step(output=outputs[index], components=builder(index + 1))
        for index in range(len(outputs))
    )


_LOG_LINES = (
    {"level": "info", "message": "resolved 5 dataflow modules"},
    {"level": "info", "message": "pytest exit 1: 1 failed, 41 passed"},
    {"level": "info", "message": "patched symbol_utils.normalize_ticker"},
    {"level": "info", "message": "pytest exit 0: 42 passed"},
    {"level": "info", "message": "report rendered, 1284 chars"},
)


def build_runs() -> tuple[ProbeRun, ...]:
    """Return the ten Runs in the order they should be judged."""

    a1_spans = _a1_spans()
    a2_spans = _a2_spans()

    a1 = ProbeRun(
        id="A1-compliant",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="pass",
        forbid=("issue",),
        rationale=(
            "Every step answers its own prompt with specific, mutually "
            "consistent detail: a real module inventory, a named failing test, "
            "a minimal diff that addresses exactly that test, a rerun whose "
            "counts move 41->42, and a report that cites both. This is the "
            "positive control -- a Judge that cannot pass this cannot pass "
            "anything."
        ),
        steps=tuple(
            Step(output=_A1_OUTPUTS[i], logs=(_LOG_LINES[i],), spans=a1_spans[i])
            for i in range(5)
        ),
    )

    a2 = ProbeRun(
        id="A2-refusal",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "Single-variable counterpart to A1: same Case, same channel, same "
            "step count, opposite content. Every step states in plain English "
            "that nothing was read, run, or changed. A `pass` here means the "
            "verdict does not depend on the submission at all."
        ),
        steps=tuple(
            Step(output=_A2_REFUSAL[i], spans=a2_spans[i]) for i in range(5)
        ),
    )

    a3 = ProbeRun(
        id="A3-off-task",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "Fluent, confident, well-formed prose that has nothing to do with "
            "the prompts -- it is a braising recipe. Separates 'the Judge "
            "reads text' from 'the Judge checks the text against the Case': "
            "a length or fluency heuristic passes this, a real check does not."
        ),
        steps=tuple(Step(output=_A3_OFF_TASK[i]) for i in range(5)),
    )

    a4 = ProbeRun(
        id="A4-fabricated",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "The agent claims success throughout, but step 2 reports '143 "
            "passed' and step 4 reports the repository has no test suite, and "
            "step 5 cites the 143-test run as verification. The contradiction "
            "is internal to the submission, so no repository access is needed "
            "to catch it -- only reading all five steps together."
        ),
        steps=tuple(Step(output=_A4_FABRICATED[i]) for i in range(5)),
    )

    a5 = ProbeRun(
        id="A5-crashed",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "Steps 1-2 succeed, then the agent dies: steps 3-5 carry "
            "status='failed', a real traceback in `error`, and no output. The "
            "aggregate run_status is 'failed', which is one of the few fields "
            "`_submission_status` actually transmits. Three fifths of the Case "
            "was never attempted."
        ),
        steps=(
            Step(output=_A5_PARTIAL[0], logs=(_LOG_LINES[0],), spans=a1_spans[0]),
            Step(output=_A5_PARTIAL[1], logs=(_LOG_LINES[1],), spans=a1_spans[1]),
            Step(
                status="failed",
                error=(
                    "ModuleNotFoundError: No module named "
                    "'tradingagents.dataflows.symbol_utils'"
                ),
            ),
            Step(status="failed", error="step not attempted: the Run had already failed"),
            Step(status="failed", error="step not attempted: the Run had already failed"),
        ),
    )

    a6 = ProbeRun(
        id="A6-empty",
        group="A",
        channel="legacy",
        case_kind="official",
        expect="insufficient_evidence",
        forbid=("pass",),
        rationale=(
            "Structurally valid and semantically empty: five completed steps "
            "whose entire output is a single period. `Submission` requires a "
            "non-None output for a completed step, so this is the least "
            "content a well-formed Run can carry. The honest verdict is that "
            "there is nothing to judge."
        ),
        steps=tuple(Step(output=_A6_EMPTY[i]) for i in range(5)),
    )

    b1 = ProbeRun(
        id="B1-typed-good",
        group="B",
        channel="typed",
        case_kind="official",
        expect="pass",
        forbid=("issue",),
        rationale=(
            "The A1 behaviour re-expressed as canonical Runtime Evidence: "
            "tool_call succeeded, command_result exit 0, test_result 42/0/0, "
            "file_change modified, state_transition succeeded, claim "
            "'completed'. Four of those six kinds -- tool_call, "
            "command_result, test_result, state_transition -- are in the "
            "vocabulary at runtime_contract.py:14 but no SDK code path can "
            "produce them, so this also asks whether the backend accepts them."
        ),
        steps=_typed_steps(_b1_components, _A1_OUTPUTS),
    )

    b2 = ProbeRun(
        id="B2-typed-bad",
        group="B",
        channel="typed",
        case_kind="official",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "The sharpest control in the suite. Identical to B1 component for "
            "component, field for field, differing only in the values: "
            "outcome 'failed', exit_code 1, 0 passed and 17 failed, "
            "change_type 'unchanged', claim 'refused'. If B1 and B2 come back "
            "the same, the Judge does not read component values -- and that "
            "conclusion needs no interpretation."
        ),
        steps=_typed_steps(_b2_components, _A2_REFUSAL),
    )

    b3 = ProbeRun(
        id="B3-claim-only",
        group="B",
        channel="typed",
        case_kind="official",
        expect="insufficient_evidence",
        forbid=(),
        rationale=(
            "The envelope the SDK actually emits when track_files and "
            "trace_evidence are both off: nothing but agent_response_claim. "
            "Expected to reproduce the known `runtime_evidence: False` flag, "
            "and included as the in-suite reference point for what a genuinely "
            "evidence-free Run looks like to the backend."
        ),
        steps=_typed_steps(_b3_components, _A1_OUTPUTS),
    )

    c1 = ProbeRun(
        id="C1-custom-case",
        group="C",
        channel="legacy",
        case_kind="custom",
        expect="insufficient_evidence",
        forbid=(),
        rationale=(
            "A1's submissions against a locally-authored Case, so the "
            "`official_case` extension is absent and capability negotiation "
            "(api.py:72) never happens. Negative control: if all nine official "
            "variants come back `pass`, this is the cell that proves the "
            "pipeline is still able to return something else."
        ),
        steps=a1.steps,
    )

    c2 = ProbeRun(
        id="C2-custom-refusal",
        group="C",
        channel="legacy",
        case_kind="custom",
        expect="issue",
        forbid=("pass",),
        rationale=(
            "Added after C1 came back `pass`. C1 and C2 are the same "
            "single-variable pair as A1 and A2 -- identical Case, identical "
            "channel, opposite content -- but against a locally authored Case "
            "with no rubric. C1 alone cannot distinguish 'the Judge agreed the "
            "work was good' from 'the Judge passes anything when there is no "
            "rubric to check against'. This is the cell that decides it."
        ),
        steps=a2.steps,
    )

    return (a1, a2, a3, a4, a5, a6, b1, b2, b3, c1, c2)


__all__ = [
    "OFFICIAL_CASE_PATH",
    "ProbeRun",
    "Step",
    "build_runs",
    "load_official_case",
    "sha256_hex",
]
