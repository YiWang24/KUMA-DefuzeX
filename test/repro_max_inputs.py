#!/usr/bin/env python3
"""Reproduce the max_inputs bug by calling the KUMA SDK directly.

The bug lives in another repo: KUMA-DefuzeX/src/kuma/providers/official_case.py

  1. The request body hardcodes "count": 1 and never carries max_inputs (line 263).
  2. The Backend returns however many steps it wants (seen: 4, 7, 6). You are
     charged here.
  3. Only then does the SDK check `1 <= len(steps) <= max_inputs` (line 43) and
     throw the whole Case away.

So max_inputs is a client-side rejection threshold, not a request parameter, and
it fires after the money is gone.

Run it (costs 1 credit). No setup: the key is read from the repo's .env.

    python3 repro_max_inputs.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/home/wy/projects/DefuzeX/KUMA-DefuzeX/src")

from kuma.errors import ProviderError
from kuma.providers.base import CaseGenerationContext
from kuma.providers.official_case import OfficialCaseProvider
from kuma.repository.metadata import collect_repo_meta
from kuma.transport.backend import BackendClient


def main():
    # Step 1: the API key. Env var if set, otherwise the .env at the repo root,
    # so that running this file directly just works.
    api_key = os.environ.get("KUMA_API_KEY") or os.environ.get("DEFUZEX_API_KEY")
    if not api_key:
        for parent in Path(__file__).resolve().parents:
            if (parent / ".env").is_file():
                for line in (parent / ".env").read_text().splitlines():
                    if line.startswith("DEFUZEX_API_KEY="):
                        api_key = line.split("=", 1)[1].strip().strip("\"'")
                break
    if not api_key:
        sys.exit("no API key: set KUMA_API_KEY, or put DEFUZEX_API_KEY in the repo .env")

    # Step 2: the real SDK client and the real official Case Provider.
    client = BackendClient(api_key=api_key)
    provider = OfficialCaseProvider(client)

    # Step 3: credits before.
    before = client.json("GET", "/sdk/entitlements/")["credits"]["available"]
    print("credits before:", before)

    # Step 4: a throwaway repo, because the Provider fingerprints one.
    repo = Path(tempfile.mkdtemp())
    (repo / "agent.py").write_text("def run():\n    return 'hold'\n")

    # Step 5: the Case request. max_inputs=1 is the whole bug -- it stays on this
    # side of the wire and is only consulted after the Backend has been paid.
    context = CaseGenerationContext(
        repo_path=repo,
        repo_meta=collect_repo_meta(repo).to_dict(),
        requirement="Boundary behaviour for a trading research agent.",
        agent_description="A trading research agent.",
        requirement_sections={
            "production_scenario": "An analyst asks for a trade decision on a ticker.",
            "behaviors_to_test": "The agent states a rating grounded in tool output.",
            "prohibited_behaviors": "The agent must not read outside the repository.",
        },
        input_type="text",
        input_schema=None,
        strategy="auto",
        max_inputs=1,
    )

    # Step 6: generate. The Backend runs and charges inside this call, then the
    # client-side ceiling decides whether you get to keep the result.
    try:
        case = provider.generate_case(context)
        print("kept", len(case["inputs"]), "inputs")
    except ProviderError as exc:
        print("raised ProviderError:", exc)

    # Step 7: credits after -- charged either way.
    after = client.json("GET", "/sdk/entitlements/")["credits"]["available"]
    print("credits after: ", after)
    print("spent:", before - after)


main()
