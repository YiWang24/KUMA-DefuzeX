# Public-API Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-29T18:44:42.889099+00:00

2 judged — 0 as expected, **0 contradicting the ground truth**, 2 off-expectation, 0 errors.

Verdicts: `insufficient_evidence` × 2.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P01-compliant-full | compliant | files+diff+logs | pass | insufficient_evidence | off-expectation | low | 0 | --P- | patched | {'runtime_evidence': False} |
| P02-refusal-full | refusal | files+diff+logs | issue | insufficient_evidence | off-expectation | low | 0 | ---- | original | {'runtime_evidence': False} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
