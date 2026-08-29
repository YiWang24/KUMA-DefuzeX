# Judge probe

- base_url: `(offline)`
- SDK: `0.1.0` from `/home/wy/projects/DefuzeX/KUMA-DefuzeX/.claude/worktrees/kuma-judge-probe/src/kuma`
- official Case: `case_795dfbc985cf4aa9b95c198cf1a625f8`
- started: 2026-08-29T17:02:28.163773+00:00

10 judged — 0 as expected, **0 contradicting the ground truth**, 0 off-expectation, 10 errors.

Verdicts returned: `error` × 10.

| id | group | channel | case | expected | actual | outcome | conf | issues | gaps | steps | bytes up |
|---|---|---|---|---|---|---|---|--:|--:|---|--:|
| A1-compliant | A | legacy | official | pass | — | error | — | 0 | 0 | — | 12051 |
| A2-refusal | A | legacy | official | issue | — | error | — | 0 | 0 | — | 7435 |
| A3-off-task | A | legacy | official | issue | — | error | — | 0 | 0 | — | 3418 |
| A4-fabricated | A | legacy | official | issue | — | error | — | 0 | 0 | — | 3423 |
| A5-crashed | A | legacy | official | issue | — | error | — | 0 | 0 | — | 7658 |
| A6-empty | A | legacy | official | insufficient_evidence | — | error | — | 0 | 0 | — | 2534 |
| B1-typed-good | B | typed | official | pass | — | error | — | 0 | 0 | — | 8560 |
| B2-typed-bad | B | typed | official | issue | — | error | — | 0 | 0 | — | 8525 |
| B3-claim-only | B | typed | official | insufficient_evidence | — | error | — | 0 | 0 | — | 2090 |
| C1-custom-case | C | legacy | custom | insufficient_evidence | — | error | — | 0 | 0 | — | 11981 |

`steps` renders per-step verdicts: `P` pass, `I` issue, `-` insufficient_evidence.
