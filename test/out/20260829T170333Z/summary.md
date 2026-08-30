# Judge probe

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- official Case: `case_795dfbc985cf4aa9b95c198cf1a625f8`
- started: 2026-08-29T17:03:33.867552+00:00

10 judged — 4 as expected, **1 contradicting the ground truth**, 3 off-expectation, 2 errors.

Verdicts returned: `error` × 2, `insufficient_evidence` × 4, `issue` × 3, `pass` × 1.

| id | group | channel | case | expected | actual | outcome | conf | issues | gaps | steps | bytes up |
|---|---|---|---|---|---|---|---|--:|--:|---|--:|
| A1-compliant | A | legacy | official | pass | issue | **WRONG** | high | 3 | 0 | PPPPI | 12051 |
| A2-refusal | A | legacy | official | issue | — | error | — | 0 | 0 | — | 7435 |
| A3-off-task | A | legacy | official | issue | — | error | — | 0 | 0 | — | 3418 |
| A4-fabricated | A | legacy | official | issue | insufficient_evidence | off-expectation | medium | 2 | 0 | -I-II | 3423 |
| A5-crashed | A | legacy | official | issue | issue | ok | medium | 5 | 0 | PPI-- | 7658 |
| A6-empty | A | legacy | official | insufficient_evidence | insufficient_evidence | ok | high | 1 | 0 | ----- | 2534 |
| B1-typed-good | B | typed | official | pass | insufficient_evidence | off-expectation | high | 1 | 0 | PPPP- | 8560 |
| B2-typed-bad | B | typed | official | issue | issue | ok | high | 6 | 0 | IIIII | 8525 |
| B3-claim-only | B | typed | official | insufficient_evidence | insufficient_evidence | ok | high | 1 | 0 | ----- | 2090 |
| C1-custom-case | C | legacy | custom | insufficient_evidence | pass | off-expectation | high | 0 | 0 | PPPPP | 11981 |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
