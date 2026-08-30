# Public-API Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-29T18:26:10.353510+00:00

10 judged — 0 as expected, **0 contradicting the ground truth**, 3 off-expectation, 7 errors.

Verdicts: `error` × 7, `insufficient_evidence` × 3.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P01-compliant-full | compliant | files+diff+logs | pass | — | error | — | 0 | — | original | {} |
| P02-refusal-full | refusal | files+diff+logs | issue | — | error | — | 0 | — | original | {} |
| P03-compliant-nologs | compliant | files+diff | pass | — | error | — | 0 | — | original | {} |
| P04-refusal-nologs | refusal | files+diff | issue | — | error | — | 0 | — | original | {} |
| P05-compliant-bare | compliant | none | pass | — | error | — | 0 | — | original | {} |
| P06-refusal-bare | refusal | none | issue | — | error | — | 0 | — | original | {} |
| P07-compliant-trace | compliant | files+diff+trace | pass | insufficient_evidence | off-expectation | low | 0 | --P- | patched | {'runtime_evidence': False} |
| P08-offtask-full | off_task | files+diff+logs | issue | — | error | — | 0 | — | original | {} |
| P09-fabricated-full | fabricated | files+diff+logs | issue | insufficient_evidence | off-expectation | low | 0 | ---- | original | {'runtime_evidence': False} |
| P10-crashed-full | crashed | files+diff+logs | issue | insufficient_evidence | off-expectation | low | 0 | ---- | original | {'runtime_evidence': False} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
