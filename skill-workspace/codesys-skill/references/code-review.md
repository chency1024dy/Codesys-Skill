# Code Review

Review extracted textual objects, not the binary `.project` file.

Heuristic focus areas:

- Direct I/O access inside reusable logic.
- Command/HMI one-shot logic without edge detection.
- Timer calls with constant `IN` values.
- Unbounded `WHILE` or `REPEAT` loops in cyclic tasks.
- Complex boolean chains that hide interlock behavior.
- Missing interlock, permit, inhibit, or safety naming around motion/output paths.
- Global variable coupling and unclear short names.
- Library dependency diagnostics that affect validation confidence.

Report format:

- Put findings first, ordered by risk.
- Include object path, line when known, severity, evidence, and mitigation.
- State when the review is heuristic and when library/noUI diagnostics limit confidence.
- Do not modify the project during review.
