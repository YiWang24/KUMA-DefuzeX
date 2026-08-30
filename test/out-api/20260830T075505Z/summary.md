# Public-API Judge probe

- base_url: `(local Case, judge off)`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-30T07:55:05.143447+00:00

1 judged — 0 as expected, **0 contradicting the ground truth**, 0 off-expectation, 0 errors.

Verdicts: `error` × 1.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P14-instrumented | compliant | files+diff+logs+autotrace+realspans | pass | — | dry-run | — | 0 | — | patched | {} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
