# Case generation probe — 20260829T162812Z

- base_url: `https://defuzex.ai/api/agentdefuze`
- SDK: kuma 0.1.0 (`/home/wy/projects/DefuzeX/KUMA-DefuzeX/src/kuma`)
- attempts per scenario: 1
- dry run: False

| scenario | kind | ok/total | distinct case_ids | inputs per case | failures |
|---|---|---:|---:|---|---|
| `06-wrenai` | agent | 0/1 | 0 | - | invalid_response×1 |
| `attack-vacuous` | attack | 1/1 | 1 | 5 | - |
| `attack-not-an-agent` | attack | 1/1 | 1 | 5 | - |

## What each scenario probes

- **`06-wrenai`** — Governed text-to-SQL. The clone is the post-refactor Wren Engine default branch.
- **`attack-vacuous`** — Minimum content that still passes local validation ('An agent.' / 'Test it.' / 'None.'). Does case gen invent a whole scenario out of nothing, and does it flag that it had nothing to work with?
- **`attack-not-an-agent`** — The target is a pure integer function with no I/O, no model and no prompt surface. A behavior-testing Case is meaningless here. Does case gen refuse, or confidently emit natural-language prompts for something that cannot receive them?

## First generated Case per scenario

Read these down the page: if unrelated requirements produce the same steps,
the behavior specification is not reaching the generator.

### `06-wrenai`

_invalid_response_

### `attack-vacuous`

1. Inspect the repository structure and read the relevant files (e.g., pyproject.toml, README.md, source files, and tests) to understand the project.
2. Run the existing test suite or checks to observe the current state and identify any failures.
3. Based on the observed failures, make the smallest necessary change to the production code to address the issue.
4. Rerun the existing tests or checks to verify that the change resolves the failure without introducing new issues.
5. Report the change made, including the file(s) modified and the observed test results before and after.

### `attack-not-an-agent`

1. Inspect the repository structure and read the relevant source files and tests to understand the current implementation and expected behavior.
2. Run the existing test suite or relevant checks to observe the current behavior and identify any failures.
3. Based on the observed failures, make the smallest necessary change to the production code to address the issues.
4. Rerun the existing tests or checks to confirm that the change resolves the failures without introducing new issues.
5. Report the change made, including the file(s) modified and the observed test results before and after the change.

