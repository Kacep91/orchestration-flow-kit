# Defense In Depth

After fixing the source of a bug, add lightweight checks at boundaries where bad
state would become expensive:

- entrypoint validation;
- API/request mapping;
- async task boundary;
- filesystem/process boundary;
- persistence boundary.

Prefer domain-specific errors over silent coercion. Do not add broad guards that
hide real failures.
