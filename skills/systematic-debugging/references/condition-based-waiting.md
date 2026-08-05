# Condition-Based Waiting

For flaky async UI/tests, wait for observable conditions instead of sleeping:

- element visible/enabled;
- network request completed;
- store state reached expected status;
- file/process/socket exists and is ready;
- specific log/event emitted.

Avoid fixed sleeps unless the system has no observable readiness signal and the
wait is documented as a temporary diagnostic.
