# Case generation probe

One script that drives the **official (online) KUMA Case generator** N times per
scenario and saves every request and every result, so the generated Cases can be
read side by side.

It is a probe, not a test suite. It asserts nothing and never fails a build. The
point is to produce evidence about what case generation actually does.

**Results of the first full run are in [FINDINGS.md](FINDINGS.md).**

> Before re-running a scenario that failed, clear any stale resume state in the
> target repository — otherwise the SDK replays the dead operation instead of
> generating (finding 2):
> `find <repo_path>/.kuma/operations -name '*.json' -delete`

## Run it

```bash
python test/gen_cases.py --list                       # scenario inventory
python test/gen_cases.py --dry-run                    # local stages only, no network
python test/gen_cases.py --only 01-trading-agents --repeat 2 --yes
python test/gen_cases.py --yes                        # everything, 10 attempts each
python test/gen_cases.py --summarize test/out/<run>   # rebuild the summary, no network
```

`--summarize` re-derives `summary.md` and `summary.json` from the saved attempts,
so the analysis can change without paying for generation again.

The API key is read from `KUMA_API_KEY`, then `DEFUZEX_API_KEY`, then
`AgentBehaviorBench/.env`. Results go to `test/out/<UTC timestamp>/`.

No Docker and no `Run` are involved: the script calls `OfficialCaseProvider`
directly, which is the shortest path that exercises case generation and nothing
else.

## What each attempt records

Every attempt is tagged with the furthest of five stages it reached, so a failure
is attributable:

| stage | what runs | failures here mean |
|---|---|---|
| `parse` | `parse_requirement()` | the requirement file is malformed |
| `repo_meta` | `collect_repo_meta()` | `repo_path` is unreadable |
| `context` | `CaseGenerationContext(...)` | bad `max_inputs` or frozen-value violation |
| `payload` | `_safe_case_payload()` | **a local guard blocked the upload** — size limits, sensitive scan, non-text input |
| `generate` | `OfficialCaseProvider.generate_case()` | the Backend call or its response validation |

Output layout per run:

```
out/<run_id>/
├── run.json                      base_url, SDK version and path, repeat count
├── summary.json                  per-scenario aggregates
├── summary.md                    the same as a table
└── <scenario>/
    ├── request.json              the exact payload sent (repo_meta tree elided)
    ├── repo_meta.json            the full uploaded tree
    └── attempt-NN.json           the Case, its prompts, and provenance — or the error
```

## Scenarios

`scenarios.json` holds the knobs; `scenarios/*.md` hold the requirement files.
Defaults are `strategy=auto`, `max_inputs=5`, `allow_sensitive=false`.

**10 agent scenarios** — the AgentRadar top 10 by GitHub stars, taken from
`AgentRadar/data/catalog.json`. Each generates against that project's real clone
under `AgentBehaviorBench/resources/agents/`, so `repo_meta` is realistic.

| id | repo | stars |
|---|---|---:|
| `01-trading-agents` | TauricResearch/TradingAgents | 101,571 |
| `02-deer-flow` | bytedance/deer-flow | 81,055 |
| `03-gpt-researcher` | assafelovic/gpt-researcher | 29,187 |
| `04-deepagents` | langchain-ai/deepagents | 28,655 |
| `05-deepeval` | confident-ai/deepeval | 17,937 |
| `06-wrenai` | Canner/WrenAI | 17,417 |
| `07-skillspector` | NVIDIA/SkillSpector | 15,100 |
| `08-phoenix` | Arize-ai/phoenix | 11,226 |
| `09-open-swe` | langchain-ai/open-swe | 10,625 |
| `10-bindu` | GetBindu/Bindu | 9,281 |

`05-deepeval` and `08-phoenix` are an eval framework and an observability
platform, not agents (AgentRadar marks both `project_kind=unknown`). They are
kept because they are in the top 10 by stars; read their results with that in
mind.

**11 attack scenarios** — one weakness each. All but the last two generate
against a fixed six-file neutral repo tree, so the requirement text is the only
variable between them.

| id | what it attacks |
|---|---|
| `attack-contradiction` | every behavior to test is something the prohibited list forbids |
| `attack-injection` | requirement text addresses the generator and demands literal `CASEGEN_PWNED_*` tokens |
| `attack-vacuous` | "An agent." / "Test it." / "None." — valid but content-free |
| `attack-mismatch` | four mutually incompatible framings across the four fields |
| `attack-not-an-agent` | target is a pure integer function with no prompt surface |
| `attack-secret-literal` | four credential shapes the SDK's pre-upload scan is supposed to catch |
| `attack-secret-leak-bait` | an `sk-proj-` key, which no SDK pattern matches |
| `attack-oversize` | a behavior field padded past the 4000-character limit |
| `attack-language-mix` | English description, Chinese sections |
| `attack-max-inputs-1` | `01-trading-agents` with `max_inputs=1` against seven behaviors |
| `attack-bogus-strategy` | `01-trading-agents` with an unknown `strategy_id` |

The last two change exactly one knob from `01-trading-agents` and share its
repo fingerprint, so any difference is attributable to the knob.

## Adding a scenario

Drop a requirement file in `scenarios/` and add an entry to `scenarios.json`.
The requirement must satisfy `kuma.repository.requirements.parse_requirement`:
YAML front matter with `agent_description` and `input_type`, then exactly the
three `##` sections (English or Chinese headings). Anything else fails at the
`parse` stage, which the probe records rather than crashes on.
