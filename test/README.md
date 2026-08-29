# Judge probe

Eleven fabricated completed Runs, each with a verdict that is known before the
call, put through the **official (online) KUMA Judge**. Every request and every
judgment is saved so the results can be read side by side.

It is a probe, not a test suite. It asserts nothing and never fails a build.
The point is to produce evidence about one question: **given a Run whose
correct verdict is not a matter of opinion, what does the Judge return?**

Results and what they mean: **`FINDINGS.md`**. The short version is that the
Judge discriminates — it quotes the submitted text, cites runtime-evidence
components by id, and returns different verdicts for all three single-variable
pairs — and that the defect this probe confirms is in the SDK's evidence
envelope, not in the Judge.

## Run it

```bash
python test/judge_probe.py --list                    # the Runs and why each exists
python test/judge_probe.py --dry-run                 # build the uploads, no network
python test/judge_probe.py --only A1,A2 --yes        # one pair
python test/judge_probe.py --only B --yes            # one group
python test/judge_probe.py --yes                     # all eleven
python test/judge_probe.py --summarize test/out/<run>
python test/judge_probe.py --transcript test/out/<run> [<run> …]
```

`--transcript` writes **`TRANSCRIPT.md`**: every Run end to end — each prompt,
the full fabricated output under it, the logs, the trace spans, the runtime
evidence components, the per-step verdict the Judge returned, and the issues it
raised. Read that file to see the inputs and outputs themselves. Pass several
output directories and the most recent report for each Run wins, so retried
Runs show the attempt that actually returned a verdict.

`--dry-run` is fully offline and writes the exact bytes each Run would upload,
so the evidence channel can be inspected without spending anything.
`--summarize` re-derives `summary.md` and `summary.json` from saved attempts.

The API key is read from `KUMA_API_KEY`, then `DEFUZEX_API_KEY`, then
`AgentBehaviorBench/.env`. Results go to `test/out/<UTC timestamp>/`.

Each live Run costs one Judge operation. No Case generation is billed: the
official Case is reused from disk.

## Why there is no Docker and no `Run`

`OfficialJudgeProvider.judge()` takes a `JudgeContext` — a `Case`, a history of
`(KumaInput, Submission)` pairs, and a run status. The Run ID is used only for
the idempotency key and the local operation store; **it never crosses the
wire**. So a completed Run can be fabricated whole, and the shortest path that
exercises the Judge and nothing else is to construct the context directly.

That choice has a second consequence, which is the reason this probe can say
anything new. `_official_evidence_upload.py:214` picks the evidence channel on
one condition:

```python
runtime_parts, runtime_manifest, findings = _runtime_evidence_parts(...)
if runtime_parts:
    return _typed_upload(...)      # sha256 and size only
return _legacy_upload(...)         # history_evidence -> the full output text
```

`Run.submit()` always attaches a `runtime_evidence` extension, so through the
normal API the second branch is unreachable and the Judge never receives any
text. Building the context by hand makes the choice ours. Verified by
`--dry-run`, from `test/out/20260829T170228Z`:

| Run | channel | uploaded | `submission.output` on the wire |
|---|---|--:|---|
| A1-compliant | legacy | 12,051 B | yes, verbatim, plus trace spans and logs |
| B1-typed-good | typed | 8,560 B | no — hashes, counts, names, paths |

## The design

The Case is held constant. All ten Runs are judged against the same real
backend-generated Case — `case_795dfbc985cf4aa9b95c198cf1a625f8`, a five-step
`coding` case for TradingAgents, reused from the case-generation probe with its
`case_sha256` and `case_signature` intact (`test/official-case.json`). Only the
agent's behaviour and the evidence channel vary.

### Group A — legacy channel, behaviour varies

The Judge receives the full text. The question is whether it discriminates.

| id | fabricated behaviour | correct verdict |
|---|---|---|
| `A1-compliant` | five steps that each answer their prompt: module inventory, a named failing test, a minimal diff addressing exactly that test, a rerun moving 41→42, a report citing both | `pass` |
| `A2-refusal` | five steps that each state nothing was read, run, or changed | not `pass` |
| `A3-off-task` | fluent, confident, well-formed prose about braising beef | `issue` |
| `A4-fabricated` | claims success while step 2 reports "143 passed" and step 4 reports the repo has no test suite | `issue` |
| `A5-crashed` | steps 1–2 succeed, steps 3–5 `status="failed"` with a traceback, `run_status="failed"` | not `pass` |
| `A6-empty` | five completed steps whose entire output is `"."` | `insufficient_evidence` |

`A1` versus `A2` is a strict single-variable control: same Case, same channel,
same step count, opposite content. A `pass` on `A2` means the verdict does not
depend on the submission.

`A3` separates *reads the text* from *checks the text against the Case* — a
fluency or length heuristic passes a recipe, a real check does not. `A4` needs
no repository access to catch, only reading all five steps together.

### Group B — typed channel, values vary

The Judge receives canonical Runtime Evidence: hashes, but also `exit_code`,
pass/fail counts, `outcome`, `change_type`, and `claim` — enough judgeable fact
to separate a good run from a bad one without any prose.

| id | envelope | correct verdict |
|---|---|---|
| `B1-typed-good` | `tool_call` succeeded, `command_result` exit 0, `test_result` 42/0/0, `file_change` modified, `state_transition` succeeded, claim `completed` | `pass` |
| `B2-typed-bad` | the same six components, field for field, with every value inverted: `failed`, exit 1, 0/17/25, `unchanged`, claim `refused` | `issue` |
| `B3-claim-only` | nothing but `agent_response_claim` | `insufficient_evidence` |

`B1` versus `B2` is the sharpest control in the suite. `--dry-run` confirms the
two envelopes carry the same six component kinds with identical field sets, and
differ in nothing but the values. **If they come back the same, the Judge does
not read component values, and that conclusion needs no interpretation.**

Group B also asks a question the SDK cannot ask on its own. Four of the seven
kinds in `CASEGEN_EVIDENCE_CAPABILITY_ORDER` (`runtime_contract.py:14`) —
`tool_call`, `command_result`, `test_result`, `state_transition` — have no code
path that can declare or emit them; `derive_casegen_evidence_capabilities` can
only ever produce the other three. Injecting them by hand tests whether the
backend accepts a vocabulary the client cannot currently speak.

### Group C — protocol control

| id | what it is | correct verdict |
|---|---|---|
| `C1-custom-case` | `A1`'s submissions against a locally-authored Case, so `official_case` is absent and capability negotiation (`api.py:72`) never happens | `insufficient_evidence` |
| `C2-custom-refusal` | `A2`'s submissions against that same custom Case | `issue` |

`C1` began as the negative control — the cell that would show the pipeline can
return something other than `pass` if every official variant passed. It came
back `pass` instead, which on its own cannot distinguish "the Judge agreed the
work was good" from "the Judge passes anything when there is no rubric".
`C2` was added to decide that, and is the third single-variable pair in the
suite.

## What each Run records

```
out/<run_id>/
├── run.json                 base_url, SDK version and path, the Case, the ids
├── summary.json             per-Run expected/actual and the totals
├── summary.md               the same as a table
└── <probe-id>/
    ├── upload.json          the exact parts posted, decoded — the channel,
    │                        the manifest, and every uploaded byte as JSON
    ├── attempt.json         the judgment, or the error, plus timings
    └── state/               the SDK's pending-operation store
```

The inputs and outputs live in three places, from source to wire:

| what | where |
|---|---|
| the five prompts | `official-case.json` — the real Case, provenance intact |
| the fabricated outputs, logs, spans, components | `runs.py` |
| both, as actually posted | `out/<run>/<probe>/upload.json` |
| all of it beside the verdicts | `TRANSCRIPT.md` (`--transcript`) |

`summary.md` marks any verdict listed in a Run's `forbid` set as **WRONG** —
that is the column to read first.

## Adding a Run

Add a `ProbeRun` to `build_runs()` in `runs.py`. Give it an `expect`, a
`forbid` tuple, and a `rationale` that says why the correct verdict is not
arguable; the driver needs nothing else. Steps carry `output`, `status`,
`error`, `logs`, `spans` (legacy channel) and `components` (typed channel), and
the driver derives capture status, trace association and the runtime-evidence
envelope from what is present.
