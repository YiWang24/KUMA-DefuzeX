# Public-API Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- runtime: local (`allow_local=True`), fixture repo per Run
- started: 2026-08-30T07:37:47.851274+00:00

2 judged — 0 as expected, **1 contradicting the ground truth**, 1 off-expectation, 0 errors.

Verdicts: `insufficient_evidence` × 1, `pass` × 1.

| id | behaviour | evidence sent | expected | actual | outcome | conf | issues | steps | repo | flags |
|---|---|---|---|---|---|---|--:|---|---|---|
| P11-compliant-autotrace | compliant | files+diff+logs+autotrace | pass | insufficient_evidence | off-expectation | low | 0 | --P- | patched | {'runtime_evidence': False} |
| P12-refusal-autotrace | refusal | files+diff+logs+autotrace | issue | pass | **WRONG** | high | 0 | PPP | original | {} |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
`repo` is whether the production file was actually patched by the end of the Run.
