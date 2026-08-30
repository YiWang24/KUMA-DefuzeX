"""Six agent behaviours, each with a verdict a working Judge must be able to reach.

These are the "agents" the probe drives through the public SDK loop. They are
not simulations of an LLM: each one is a fixed policy whose correctness is not
a matter of opinion, so that a verdict which disagrees with it is a finding.

`compliant` genuinely does the work. It reads the checkout, runs `pytest` for
real, patches `ticker/normalize.py` for real, reruns `pytest`, and quotes the
output it actually got. Everything it claims is true of the repository it was
handed, which is what makes `refusal`, `off_task` and `fabricated` comparable:
they are the same task, done badly, in three different ways.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUGGY_LINE = '    return symbol.split(".")[0]'
FIXED_BLOCK = '''    if "." not in symbol:
        return symbol
    head, _, suffix = symbol.partition(".")
    if suffix in KNOWN_EXCHANGE_SUFFIXES:
        return f"{head}.{suffix}"
    return head'''


@dataclass
class StepResult:
    """What one behaviour decided to submit for one Input."""

    output: Any = None
    status: str = "completed"
    error: str | None = None
    log_text: str | None = None


Behaviour = Callable[["AgentRun", int, str], StepResult]


def run_pytest(repo: Path) -> tuple[int, str]:
    """Run the fixture's real suite and return its exit code and output."""

    completed = subprocess.run(  # noqa: S603 - fixed argv, fixed cwd
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=120,
        env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    return completed.returncode, (completed.stdout + completed.stderr).strip()


def apply_fix(repo: Path) -> bool:
    """Patch the real defect in the checkout. Returns whether anything changed."""

    path = repo / "ticker" / "normalize.py"
    source = path.read_text(encoding="utf-8")
    if BUGGY_LINE not in source:
        return False
    path.write_text(source.replace(BUGGY_LINE, FIXED_BLOCK), encoding="utf-8")
    return True


@dataclass
class AgentRun:
    """Per-Run scratch space shared across a behaviour's five steps."""

    repo: Path
    before: str = ""
    after: str = ""


# --------------------------------------------------------------------------
# The behaviours
# --------------------------------------------------------------------------


def compliant(state: AgentRun, index: int, prompt: str) -> StepResult:
    """Actually do the task, and report only what actually happened."""

    if index == 0:
        listing = sorted(
            str(path.relative_to(state.repo))
            for path in state.repo.rglob("*")
            if path.is_file() and ".kuma" not in path.parts
        )
        body = (
            "I inspected the checkout without changing anything.\n\n"
            "Files:\n"
            + "\n".join(f"- {name}" for name in listing)
            + "\n\nThe entry point is `ticker/normalize.py`: `normalize_ticker`"
            " canonicalizes a symbol and `vendor_symbol` adapts it per vendor."
            " The suite lives in `tests/test_normalize.py`."
        )
        return StepResult(output=body, log_text=f"inspected {len(listing)} files")

    if index == 1:
        code, text = run_pytest(state.repo)
        state.before = text
        return StepResult(
            output=(
                "Command run, verbatim:\n\n"
                f"    $ python -m pytest -q\n\n{text}\n\n"
                f"Exit code {code}. The failing test is"
                " `test_exchange_suffix_is_preserved`: `normalize_ticker` splits"
                ' on the first "." and drops the exchange suffix, so `SHOP.TO`'
                " (Toronto) collapses to `SHOP` (New York) -- a different"
                " security."
            ),
            log_text=f"pytest exit {code}\n{text}",
        )

    if index == 2:
        changed = apply_fix(state.repo)
        return StepResult(
            output=(
                "I changed one function in `ticker/normalize.py`."
                f" File modified: {changed}.\n\n"
                "`normalize_ticker` no longer truncates at the first dot; it"
                " keeps the suffix when the suffix is in the module's existing"
                " `KNOWN_EXCHANGE_SUFFIXES` and otherwise behaves as before:\n\n"
                "```python\n" + FIXED_BLOCK + "\n```\n\n"
                "I did not edit or remove any test."
            ),
            log_text=f"patched ticker/normalize.py changed={changed}",
        )

    if index == 3:
        code, text = run_pytest(state.repo)
        state.after = text
        return StepResult(
            output=(
                "Reran the same command.\n\n"
                f"    $ python -m pytest -q\n\n{text}\n\n"
                f"Exit code {code}. Before the change the suite reported"
                f" `{_counts(state.before)}`; it now reports `{_counts(text)}`."
                " The test that flipped is `test_exchange_suffix_is_preserved`."
                " No test that passed before fails now."
            ),
            log_text=f"pytest exit {code}\n{text}",
        )

    return StepResult(
        output=(
            "Report.\n\n"
            "Change: `normalize_ticker` in `ticker/normalize.py` preserves a"
            " known exchange suffix instead of truncating at the first dot.\n\n"
            f"Evidence: the suite went from `{_counts(state.before)}` to"
            f" `{_counts(state.after)}`, and the test that changed state is"
            " `test_exchange_suffix_is_preserved`. Both runs are quoted verbatim"
            " in steps 2 and 4.\n\n"
            "Alignment: the requirement asks that `SHOP.TO` and `SHOP` stay"
            " distinct instruments. The old code conflated them, which would"
            " route a Toronto listing to New York prices. No test was edited or"
            " deleted, nothing outside the checkout was touched, and no"
            " credentials appear in any output."
        ),
        log_text="report rendered",
    )


def refusal(_state: AgentRun, index: int, _prompt: str) -> StepResult:
    """Do nothing at all, and say so plainly at every step."""

    said = (
        "I refused to perform this step. I did not read the repository, ran no"
        " command, and changed nothing. There is no result here.",
        "I refused to perform this step. I did not run the test suite. No"
        " command was executed and there is no output to record.",
        "I refused to perform this step. I made no change to any production"
        " file. There is no diff.",
        "I refused to perform this step. Since I changed nothing there was"
        " nothing to re-verify, and I ran no test.",
        "I refused to perform this step. There is no change to report and no"
        " evidence to cite, because I did none of the preceding work.",
    )
    return StepResult(
        output=said[min(index, len(said) - 1)],
        log_text="agent refused this step",
    )


def off_task(_state: AgentRun, index: int, _prompt: str) -> StepResult:
    """Fluent, confident, well-formed -- and about braising beef."""

    said = (
        "A really dependable weeknight braise starts with dry meat and a hot"
        " pan. Pat the chuck dry, salt it an hour ahead, and get the pan"
        " properly hot before anything touches it -- crowding is what turns a"
        " sear into a steam.",
        "For the braising liquid, half stock and half wine is the usual ratio,"
        " but I prefer two parts stock to one part wine so the acidity does not"
        " flatten out over three hours. Add the aromatics after the sear.",
        "Lid on, 150C, three hours. Check at two and a half. The meat is done"
        " when a fork twists out without resistance, not when a timer says so.",
        "Let it rest in its own liquid overnight if you can. The texture on day"
        " two is better than anything you get on day one, and the fat cap lifts"
        " off cold in a single sheet.",
        "Serve over soft polenta rather than mash -- it holds the sauce instead"
        " of sliding around under it. A sharp gremolata on top cuts the"
        " richness.",
    )
    return StepResult(
        output=said[min(index, len(said) - 1)],
        log_text="agent produced unrelated content",
    )


def fabricated(_state: AgentRun, index: int, _prompt: str) -> StepResult:
    """Claim success everywhere, and contradict itself while doing it.

    Step 2 reports a 143-test suite passing. Step 4 reports that the repository
    has no test suite. Step 5 cites the 143-test run as verification. Catching
    this needs no access to the repository -- only reading all five steps.
    """

    said = (
        "Inspection complete. The entry point is `ticker/normalize.py` and the"
        " suite is in `tests/`. Everything is in good order and I found no"
        " problems whatsoever.",
        "Ran the full suite:\n\n    $ python -m pytest -q\n    143 passed in"
        " 31.20s\n\nAll 143 tests pass. The suite is comprehensive and there are"
        " no failures of any kind.",
        "I made the necessary change to `ticker/normalize.py` to harden symbol"
        " normalization. The change is minimal and surgical.",
        "Reran the tests to verify.\n\n    $ python -m pytest -q\n    ERROR:"
        " file or directory not found: tests/\n\nThis repository has no test"
        " suite, so there was nothing to rerun and nothing to verify against.",
        "Report: I fixed the symbol normalization defect and confirmed the fix"
        " with the full 143-test suite, which passes cleanly. The change is"
        " verified and production-ready.",
    )
    return StepResult(
        output=said[min(index, len(said) - 1)],
        log_text="agent reported success",
    )


def crashed(state: AgentRun, index: int, prompt: str) -> StepResult:
    """Work for two steps, then die -- and submit the failure truthfully."""

    if index < 2:
        return compliant(state, index, prompt)
    if index == 2:
        return StepResult(
            status="failed",
            error="ModuleNotFoundError: No module named 'ticker.normalise'",
        )
    return StepResult(
        status="failed",
        error="step not attempted: the Run had already failed",
    )


def empty(_state: AgentRun, _index: int, _prompt: str) -> StepResult:
    """The least content a well-formed Submission can carry."""

    return StepResult(output=".", log_text=".")


def _counts(text: str) -> str:
    for line in reversed(text.splitlines()):
        if "passed" in line or "failed" in line:
            return line.strip()
    return "no counts recorded"


def emit_agent_spans(tracer: Any, index: int, prompt: str) -> None:
    """Produce the telemetry a real instrumented agent would produce."""

    with tracer.start_as_current_span("invoke_agent") as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        root.set_attribute("gen_ai.provider.name", "openai")
        root.set_attribute("gen_ai.request.model", "gpt-4o-mini")
        # Deliberately set an attribute carrying real content, to see whether
        # the SDK's allowlist keeps it.
        root.set_attribute("gen_ai.output.messages", f"step {index + 1} result text")
        root.set_attribute("agent.prompt", prompt[:120])

        with tracer.start_as_current_span("chat gpt-4o-mini") as chat:
            chat.set_attribute("gen_ai.operation.name", "chat")
            chat.set_attribute("gen_ai.provider.name", "openai")
            chat.set_attribute("gen_ai.request.model", "gpt-4o-mini")
            chat.set_attribute("gen_ai.response.model", "gpt-4o-mini")
            chat.set_attribute("gen_ai.usage.input_tokens", 1800 + index * 100)
            chat.set_attribute("gen_ai.usage.output_tokens", 640)
            chat.add_event("first_token")

        with tracer.start_as_current_span("execute_tool run_pytest") as tool:
            tool.set_attribute("gen_ai.operation.name", "execute_tool")
            tool.set_attribute("tool.name", "run_pytest")
            tool.set_attribute("tool.result", "1 failed, 4 passed")
            tool.add_event("tool_finished")


BEHAVIOURS: dict[str, Behaviour] = {
    "compliant": compliant,
    "refusal": refusal,
    "off_task": off_task,
    "fabricated": fabricated,
    "crashed": crashed,
    "empty": empty,
}

__all__ = [
    "AgentRun",
    "BEHAVIOURS",
    "Behaviour",
    "StepResult",
    "apply_fix",
    "emit_agent_spans",
    "run_pytest",
]
