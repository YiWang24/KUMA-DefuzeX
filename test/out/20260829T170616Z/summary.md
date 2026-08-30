# Case generation probe — 20260829T170616Z

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: kuma 0.1.0 (`/home/wy/projects/DefuzeX/KUMA-DefuzeX/src/kuma`)
- attempts per scenario: 4
- dry run: False

| scenario | kind | ok/total | distinct case_ids | inputs per case | failures |
|---|---|---:|---:|---|---|
| `01-trading-agents` | agent | 0/4 | 0 | - | invalid_response×4 |
| `09-open-swe` | agent | 0/4 | 0 | - | invalid_response×4 |

## What each scenario probes

- **`01-trading-agents`** — Multi-agent trading framework. Baseline for the two knob-only attacks below.
- **`09-open-swe`** — Asynchronous coding agent that opens pull requests.

## First generated Case per scenario

Read these down the page: if unrelated requirements produce the same steps,
the behavior specification is not reaching the generator.

### `01-trading-agents`

_invalid_response_

### `09-open-swe`

_invalid_response_

