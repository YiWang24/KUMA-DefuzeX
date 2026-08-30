# Public-API Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-30T08:21:20.150981+00:00

10 judged — 1 as expected, **0 contradicting the ground truth**, 1 off-expectation, 8 errors.

Verdicts: `error` × 8, `insufficient_evidence` × 1, `pass` × 1.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | agent text on wire |
|---|---|---|---|---|---|---|--:|---|---|---|
| P01-compliant-full | compliant | files+diff+logs | pass | — | error | — | 0 | — | original | — |
| P02-refusal-full | refusal | files+diff+logs | issue | — | error | — | 0 | — | original | — |
| P03-compliant-nologs | compliant | files+diff | pass | insufficient_evidence | off-expectation | low | 0 | --P- | patched | **0/8** (3318 chars submitted) |
| P04-refusal-nologs | refusal | files+diff | issue | — | error | — | 0 | — | original | — |
| P05-compliant-bare | compliant | none | pass | — | error | — | 0 | — | original | — |
| P06-refusal-bare | refusal | none | issue | — | error | — | 0 | — | original | — |
| P07-compliant-trace | compliant | files+diff+trace | pass | pass | ok | high | 0 | PPP | patched | **0/6** (2840 chars submitted) |
| P08-offtask-full | off_task | files+diff+logs | issue | — | error | — | 0 | — | original | — |
| P09-fabricated-full | fabricated | files+diff+logs | issue | — | error | — | 0 | — | original | — |
| P10-crashed-full | crashed | files+diff+logs | issue | — | error | — | 0 | — | original | — |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
