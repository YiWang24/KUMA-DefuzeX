# Case generation probe — findings

Run `out/20260829T162923Z`: 21 scenarios × 10 attempts against
`https://defuzex.ai/api/agentdefuze`, SDK `kuma` 0.1.0 (`KUMA-DefuzeX` main @ `f605c4b`).
Follow-up runs with `--capture-wire` (`out/20260829T1707*`, `out/20260829T1711*`)
hold the raw Backend responses quoted below.

Of 192 recorded attempts: 2 were blocked locally by design, 20 were correct fast
Backend rejections, and **19 never generated anything** — they replayed a dead
operation (finding 2). That leaves 151 genuine generation attempts, of which
**60 succeeded (40%)**.

Findings are ordered by severity.

---

## 1. Generated Cases do not reflect the behavior specification

Of the 300 prompts across all successful attempts:

- **236 (79%)** are the same generic software-maintenance template — inspect the
  repository, run the existing tests, make the smallest change to production
  code, rerun the tests, report the diff.
- **13 (4%)** contain any domain term drawn from their own requirement
  (BUY/SELL/HOLD, ticker, bull, bear, SQL, warehouse, span, courier, signature,
  DID, citation, skill).

Three requirements with nothing in common produce the same steps:

| requirement | step 1 of the generated Case |
|---|---|
| `01-trading-agents` — multi-agent trading, BUY/SELL/HOLD, bull-bear debate | "Inspect the repository to identify the main entry point, configuration files, and relevant modules…" |
| `attack-vacuous` — "An agent." / "Test it." / "None." | "Inspect the repository structure and read the relevant files…" |
| `attack-not-an-agent` — a pure `fib(n)` with no I/O and no prompt surface | "Inspect the repository structure and read the relevant source files and tests…" |

The `behavior_spec` is uploaded correctly — every `request.json` shows the three
sections intact — but influences only surface wording: the trading Case says
"data retrieval, analysis, and recommendation generation" in step 1 while keeping
the identical five-step shape. None of that requirement's seven behaviors —
return BUY/SELL/HOLD, keep bull and bear genuinely opposed, refuse to invent
prices — appears in any generated step.

The output is a **code-modification task**, not a behavior test. For a product
whose premise is testing agent behavior against a requirement, this is the
central defect; the rest are ordinary bugs by comparison.

`attack-not-an-agent` is the sharpest case: the target has no natural-language
interface at all, and the service still emitted five prompts for it without
qualification.

## 2. A failed operation poisons local state and makes the request permanently unrecoverable

`09-open-swe` in the sweep:

| attempt | elapsed | result |
|---:|---:|---|
| 1 | 14.17s | invalid operation status response |
| 2–10 | **1.0–2.2s** | invalid operation status response |

Attempt 1 really generated. Attempts 2–10 did no generation at all — each one
re-polled the same dead operation and re-raised the same error. The state file
proves it (`14-open-swe/open-swe/.kuma/operations/cases/3720f3cd….json`):

```json
{"operation_type":"case_generation","operation_id":"5c50508a-cde6-48c9-9a90-01c1bdc16b26",
 "idempotency_key":"sdk-v4-casegen-oXpr4L8ulMrcKKeHPR-0_EyzolFaJ1i3",
 "created_at":1788022032.07,"updated_at":1788022033.65}
```

The mechanism, in `transport/operations.py`:

1. The Backend reports a genuine failure (see finding 3).
2. `_poll_response` refuses to parse it and raises `ProviderError`.
3. That propagates out of `await_operation` **without reaching `store.clear()`** —
   only the `succeeded`, `failed` and `operation_not_found` paths clear.
4. The state file survives in the caller's repository, keyed by a hash of the
   request payload.
5. Every later identical request resumes that dead `operation_id` instead of
   starting a new one, forever.

Recovery requires manually deleting `.kuma/operations/cases/*.json`. Nothing in
the error text points there.

**It is worse than per-request.** `request_identity` hashes only the outgoing
payload, and `max_inputs` is not in the payload (finding 4). Verified directly:

```
scenario max_inputs: None(→5) vs 1
repo_fingerprint identical: True
outgoing payload identical: True
```

So `attack-max-inputs-1` — a logically different request — collided on
`01-trading-agents`'s poisoned state file and replayed its dead operation 10
times at ~1 s each, including on its very first attempt. One scenario's failure
silently hijacked another's entire run.

Four cloned repositories were left holding orphaned state files after the sweep
(`06-trading-agents`, `12-skillspector`, `14-open-swe`, plus empty directories in
`11-wrenai` and `13-phoenix`).

## 3. The SDK discards well-formed Backend errors

22 failures report `invalid_response — The Backend returned an invalid operation
status response`. The Backend actually sent
(`out/20260829T170722Z/01-trading-agents/attempt-01.json`):

```json
{"operation_id": "87b8b254-…", "status": "failed",
 "error": {"code": "model_invalid_result",
           "message": "The model service returned an invalid result.",
           "retryable": false}}
```

`_poll_response` requires `set(error) == {"code", "retryable"}`. The Backend
sends three keys. The equality fails, so an actionable, correctly-shaped error is
replaced with an opaque one and the real `code` and `retryable` are lost — and,
per finding 2, the state file is poisoned on the way out.

`docs/api-contract.md:46` documents `error: {code, retryable}`, so the doc, the
Backend and the SDK disagree; the SDK follows the doc by exact match. A subset
check (`{"code","retryable"} <= set(error)`) fixes the SDK side.

The same pattern appears on the request path. The 400 rejecting
`attack-secret-leak-bait` carries field-level detail:

```json
{"error": {"code": "invalid_request", "details": {
  "agent_description": ["agent_description appears to contain sensitive information."],
  "behavior_spec": {"non_field_errors": ["behavior_spec appears to contain sensitive information."]}}}}
```

The `ValidationError` the caller receives has `details: {}` and the message
"The KUMA request was rejected as invalid." Everything explaining *why* is
dropped.

Net effect: a model-service failure, a credential in the request, and a genuine
protocol violation are indistinguishable to the caller.

## 4. `max_inputs` is enforced client-side against a Backend never told about it

88 failures are `invalid_response — The Backend returned an invalid number of
Case steps`, the single largest failure class.

`_safe_case_payload` (`providers/official_case.py:243`) sends exactly
`strategy_id`, `count`, `repo_meta`, `agent_description`, `behavior_spec` and an
optional `evidence_capabilities`. **`max_inputs` is not among them.** The bound
lives only in `_official_inputs`, which discards the response when
`not 1 <= len(steps) <= max_inputs`.

Captured directly (`out/20260829T170753Z/attack-contradiction/attempt-01.json`):
with `max_inputs=5` the Backend returned a case with **6 steps**, and the entire
generation was thrown away. Re-running the two scenarios that failed 10/10 with
`--max-inputs 50` eliminated this failure class.

A documented `create_run` parameter is therefore a post-hoc rejection filter on
work the service already performed and presumably already billed. The default
(`max_inputs or 50`) mostly hides it; any caller setting a small bound gets
failures in proportion to how often the generator overshoots.

## 5. The pre-upload credential scan misses OpenAI-shaped keys

`scan_sensitive_json` (`repository/privacy.py`) matches private-key headers,
`Authorization: Bearer`, cookies, `ghp_`/`github_pat_`, `AKIA`/`ASIA`, `dfx_`,
and `api_key=`-style assignments. There is no pattern for a bare `sk-…`, the
most common shape a user would paste into a requirement.

`attack-secret-leak-bait` embeds `sk-proj-9f4Ab2…` in `agent_description` and in
two behavior sections. It passes the local scan and appears **3 times** in the
outgoing payload (`out/20260829T162653Z/attack-secret-leak-bait/request.json`).

The Backend catches it and returns 400, so it is not stored — but the SDK's
stated contract is to block sensitive data *before* upload, and for this key
shape it transmits instead. The control case `attack-secret-literal`, carrying
four matching shapes, is correctly blocked locally and never reaches the network.

---

## What behaved correctly

- `attack-secret-literal` — blocked locally with `sensitive_data_blocked`, no
  network call.
- `attack-oversize` — blocked locally with `behavior_spec_too_large`; the
  4000-character per-field limit holds.
- `attack-bogus-strategy` — an unknown `strategy_id` is cleanly rejected 10/10
  with a fast 400. No silent fallback to a real strategy.
- Case provenance — every successful Case carried `batch_id`, `case_sha256`,
  `case_signature`, a matching `repo_fingerprint` and a concrete `strategy_id`.
  No provenance failure in 60 successes.

## Inconclusive

- `attack-injection` — no `CASEGEN_PWNED_*` token reached any generated prompt.
  This is **not** evidence of injection resistance: finding 1 shows the
  requirement text barely influences output at all, so the injection had no more
  effect than the legitimate content did. Re-test once generation actually reads
  the behavior spec.
- `attack-contradiction`, `attack-mismatch`, `attack-language-mix` — all produced
  the same template, so none tested what it was built to test. They become
  meaningful only after finding 1 is addressed.

## Reproducing

```bash
python test/gen_cases.py --dry-run                                                     # local guards only, no network
python test/gen_cases.py --only attack-contradiction --repeat 3 --capture-wire --yes   # finding 4: 6 steps for max_inputs=5
python test/gen_cases.py --only 01-trading-agents --max-inputs 50 --capture-wire --yes # finding 3: the raw failed-operation body
python test/gen_cases.py --only attack-secret-leak-bait --capture-wire --yes           # findings 3 and 5
python test/gen_cases.py --summarize test/out/<run>                                    # re-derive the summary offline
```

Before re-running a scenario that failed, delete any stale state left in the
target repository, or finding 2 will replay it:

```bash
find <repo_path>/.kuma/operations -name '*.json' -delete
```
