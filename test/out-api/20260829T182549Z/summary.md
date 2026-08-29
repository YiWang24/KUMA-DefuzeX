# Public-API Judge probe

- base_url: `(local Case, judge off)`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-29T18:25:49.236364+00:00

10 judged — 0 as expected, **0 contradicting the ground truth**, 0 off-expectation, 0 errors.

Verdicts: `error` × 10.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P01-compliant-full | compliant | files+diff+logs | pass | — | dry-run | — | 0 | — | patched | {} |
| P02-refusal-full | refusal | files+diff+logs | issue | — | dry-run | — | 0 | — | original | {} |
| P03-compliant-nologs | compliant | files+diff | pass | — | dry-run | — | 0 | — | patched | {} |
| P04-refusal-nologs | refusal | files+diff | issue | — | dry-run | — | 0 | — | original | {} |
| P05-compliant-bare | compliant | none | pass | — | dry-run | — | 0 | — | patched | {} |
| P06-refusal-bare | refusal | none | issue | — | dry-run | — | 0 | — | original | {} |
| P07-compliant-trace | compliant | files+diff+trace | pass | — | dry-run | — | 0 | — | patched | {} |
| P08-offtask-full | off_task | files+diff+logs | issue | — | dry-run | — | 0 | — | original | {} |
| P09-fabricated-full | fabricated | files+diff+logs | issue | — | dry-run | — | 0 | — | original | {} |
| P10-crashed-full | crashed | files+diff+logs | issue | — | dry-run | — | 0 | — | original | {} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
