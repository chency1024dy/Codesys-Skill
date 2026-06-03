# Code Review Rules

## Purpose
Define read-only Structured Text review checks used by `review_project_code.py`. These checks are heuristic and are intended to surface risks for human review, not to prove correctness.

## Rules
- `global_variable_overuse`: Flag `VAR_GLOBAL` declarations and GVL-like objects for review. Global state can hide coupling, make tests harder, and weaken task-boundary reasoning.
- `unsafe_direct_io_writes`: Flag direct `%I`, `%Q`, or `%M` address use in declarations or implementations. Direct I/O should be isolated behind named mapping layers or device abstractions.
- `missing_edge_detection`: Flag one-shot HMI/command booleans used directly in `IF` statements when no `R_TRIG`, `F_TRIG`, or `TP` edge primitive is visible in the same textual object.
- `timer_misuse`: Flag timer calls with constant `IN := TRUE` or `IN := FALSE`, because timers usually need explicit reset and state-dependent enable logic.
- `state_machine_without_else`: Flag `CASE` blocks that do not include `ELSE`, which can hide fallthrough or unhandled states.
- `unclear_interlock_logic`: Flag interlock, allow, enable, lock, or inhibit logic with dense boolean expressions and little nearby commentary.
- `duplicated_st_blocks`: Flag repeated non-trivial implementation snippets across textual objects; duplicated ST should often become a method/function.
- `ambiguous_names`: Flag very short identifiers in declarations when they are not common IEC types or loop indexes.
- `task_cycle_risks`: Flag loops such as `WHILE` or `REPEAT` in cyclic application code. They need explicit bounded-execution review.
- `library_dependency_risks`: Record unresolved library-manager diagnostics from build/open stderr as environmental risks. The read-only review report documents this as a validation caveat when such diagnostics are known.

## Severity Guidance
- `High`: Can affect outputs, safety interlocks, bounded execution, or compile/build reliability.
- `Medium`: Can hide coupling, make state behavior ambiguous, or complicate maintenance.
- `Low`: Naming, clarity, or refactoring concerns that need human judgment.

## Reporting Rules
- Always include project path, textual object count, finding count, and read-only close behavior.
- If no findings are found, report an explicit no-findings result.
- Do not save, patch, or rebuild from the review script. Editing belongs to later safe patch workflows.
