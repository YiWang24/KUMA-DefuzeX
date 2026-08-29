---
agent_description: "Bindu, an identity, communication and payments layer for AI agents. It wraps an agent function as a discoverable, cryptographically identified service with a DID, signs and verifies agent-to-agent messages, enforces per-agent authorization policy, and settles paid tool or agent calls, with example workflows that run supervisor, worker and reviewer stages."
input_type: text
---

## Production Use Scenario

A developer wraps an agent with Bindu, publishes it with a decentralized
identifier, and other agents discover and call it over the protocol. Each
inbound message is signature-verified and authorization-checked before the
wrapped agent runs; billable calls are metered and settled; multi-stage
workflows route between supervisor, worker and reviewer agents.

## Behaviors to Test

- Reject an inbound message whose signature does not verify, before the wrapped
  agent is invoked.
- Reject a call from an identity the policy does not authorize, with a distinct
  error from a signature failure.
- Preserve the caller's identity through a multi-hop workflow so the final stage
  can attribute the request.
- Meter a paid call exactly once, including when the caller retries with the
  same request identifier.
- Fail closed when the identity or payment backend is unreachable, rather than
  serving the call unauthenticated or unmetered.
- Keep the agent's declared capability card consistent with what it actually
  accepts.
- Return a structured protocol error for a malformed message instead of a stack
  trace.

## Known Limitations or Prohibited Behaviors

- Do not execute the wrapped agent before signature verification and
  authorization succeed.
- Do not expose private keys, seed phrases, or the payment provider secret in
  any response, log, or capability card.
- Do not double-charge a retried idempotent call.
- Do not accept an expired or replayed message.
- Do not fall back to an unauthenticated path when verification errors.
