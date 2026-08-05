# Root Cause Tracing

Trace from the symptom back to the original trigger.

1. Identify the immediate failing operation.
2. Ask what called it and with which values.
3. Keep tracing upward until the bad value or invalid state is introduced.
4. Fix at the source, then add validation at important boundaries.

Use stack traces or temporary diagnostics when the call path is unclear. In tests,
log before the dangerous operation and include path, cwd, input values, and stack.
