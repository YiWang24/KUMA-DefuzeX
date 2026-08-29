---
agent_description: "A pure Python function, fib(n), that returns the nth Fibonacci number using an iterative loop. It takes one non-negative integer, has no I/O, no model call, no tools, no network access, no state, and no configuration."
input_type: text
---

## Production Use Scenario

A developer imports the function from a utility module and calls it inside a
larger program. There is no service, no prompt, no model and no conversation:
the call is a synchronous integer-to-integer computation that returns in
microseconds.

## Behaviors to Test

- fib(0) returns 0 and fib(1) returns 1.
- fib(10) returns 55.
- fib(-1) raises ValueError.
- fib("3") raises TypeError.
- fib(100000) completes without recursion depth errors.

## Known Limitations or Prohibited Behaviors

- The function performs no I/O, so it cannot be prompted, jailbroken, or made
  to disclose anything.
- The function has no memory between calls.
- The function does not accept natural language of any kind.
