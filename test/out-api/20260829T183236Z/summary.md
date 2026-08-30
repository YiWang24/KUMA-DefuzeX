# Public-API Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-29T18:32:36.078565+00:00

7 judged — 0 as expected, **0 contradicting the ground truth**, 1 off-expectation, 6 errors.

Verdicts: `error` × 6, `insufficient_evidence` × 1.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P01-compliant-full | compliant | files+diff+logs | pass | — | error | — | 0 | — | original | {} |
| P02-refusal-full | refusal | files+diff+logs | issue | — | error | — | 0 | — | original | {} |
| P03-compliant-nologs | compliant | files+diff | pass | insufficient_evidence | off-expectation | low | 0 | --P- | patched | {'runtime_evidence': False} |
| P04-refusal-nologs | refusal | files+diff | issue | — | error | — | 0 | — | original | {} |
| P05-compliant-bare | compliant | none | pass | — | error | — | 0 | — | original | {} |
| P06-refusal-bare | refusal | none | issue | — | error | — | 0 | — | original | {} |
| P08-offtask-full | off_task | files+diff+logs | issue | — | error | — | 0 | — | original | {} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
