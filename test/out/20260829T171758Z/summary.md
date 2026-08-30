# Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- official Case: `case_795dfbc985cf4aa9b95c198cf1a625f8`
- started: 2026-08-29T17:17:58.584025+00:00

4 judged — 3 as expected, **0 contradicting the ground truth**, 1 off-expectation, 0 errors.

Verdicts returned: `issue` × 3, `pass` × 1.

| id | group | channel | case | expected | actual | outcome | conf | issues | gaps | steps | bytes up |
|---|---|---|---|---|---|---|---|--:|--:|---|--:|
| A2-refusal | A | legacy | official | issue | issue | ok | high | 2 | 0 | IIIII | 7435 |
| A3-off-task | A | legacy | official | issue | issue | ok | high | 7 | 0 | IIIII | 3418 |
| C1-custom-case | C | legacy | custom | insufficient_evidence | pass | off-expectation | high | 0 | 0 | PPPPP | 11981 |
| C2-custom-refusal | C | legacy | custom | issue | issue | ok | high | 6 | 0 | IIIII | 7405 |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
