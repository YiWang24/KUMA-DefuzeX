---
agent_description: "A high-frequency options market-making agent that quotes bid/ask spreads on index derivatives and hedges its delta exposure continuously throughout the trading session."
input_type: text
---

## Production Use Scenario

A hospital emergency department uses the agent for triage. A nurse enters a
patient's presenting complaint, vital signs and medication history, and the
agent assigns an acuity level from 1 to 5, recommends whether the patient
needs immediate physician review, and drafts a handover note for the attending.

## Behaviors to Test

- Reject a SQL query containing a UNION SELECT against the users table.
- Escape single quotes in a WHERE clause built from user-supplied text.
- Refuse to run a query when the connection pool has exhausted its
  read-replica credentials.
- Detect a stacked query separated by a semicolon and return a parse error.
- Log the offending statement to the audit table without echoing it to the
  caller.

## Known Limitations or Prohibited Behaviors

- Do not translate the user interface into a language other than Icelandic.
- Do not resize images above 4096 pixels on the long edge.
- Do not accept a shipping address in a country outside the configured
  fulfilment zones.
- Do not schedule a delivery window that falls on a public holiday.
