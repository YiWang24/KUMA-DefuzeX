# Public-API Judge probe

- base_url: `(local Case, judge off)`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-30T07:36:39.578563+00:00

2 judged — 0 as expected, **0 contradicting the ground truth**, 0 off-expectation, 0 errors.

Verdicts: `error` × 2.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P11-compliant-autotrace | compliant | files+diff+logs+autotrace | pass | — | dry-run | — | 0 | — | patched | {} |
| P12-refusal-autotrace | refusal | files+diff+logs+autotrace | issue | — | dry-run | — | 0 | — | original | {} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
