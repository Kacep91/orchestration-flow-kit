---
name: playwriter
description: Chromium UI validation and screenshots.
---

# Playwriter

Use Playwriter for browser validation after a frontend change. The default is a Playwriter-managed
headless browser copy so the user's real Chrome is not disturbed. Use the real Chrome profile only
when the user explicitly asks for it or when auth/client certificates/captcha make headless invalid.

## CLI Model

- `playwriter` must be installed as a CLI. Do not rely on package-manager fallbacks.
- Before using unfamiliar Playwriter APIs, run `playwriter skill` and read the full output.
- Start an isolated headless browser copy for visual checks:

```bash
playwriter browser start --headless --user-data-dir skills/playwriter/.local/profile
```

If Playwriter cannot auto-detect a browser on this Mac, use the known Chrome for Testing binary:

```bash
playwriter browser start '<CHROME_FOR_TESTING_BINARY>' --headless --user-data-dir skills/playwriter/.local/profile
```

- Create a session and use it for every command:

```bash
playwriter session new
playwriter -s <session-id> -e 'state.page = await context.newPage(); await state.page.goto("http://localhost:5555", { waitUntil: "domcontentloaded" })'
```

## Workflow

1. Create or reuse a Playwriter session.
2. Put the task page into `state.page`; do not use the shared `page` variable for task work.
3. Observe before acting: print URL, `snapshot({ page: state.page })`, and
   `getLatestLogs({ page: state.page, sinceLastCall: true })`.
4. Perform one meaningful action at a time.
5. Observe again after every click, submit, route change, or form edit.
6. Use screenshots only for visual layout/spatial checks; use `snapshot()` for text and controls.
7. At the end of the task, remove task listeners with `state.page.removeAllListeners()` if listeners were attached.

## Accessibility Smoke

When the changed scope has a UI route, add one bounded smoke pass after the
functional interaction: verify the document title and main landmark, tab
through the changed controls, and confirm accessible names, roles, and
keyboard activation. Record the route, viewport, actions, and result. Mark the
check `NOT APPLICABLE` for non-UI work; do not add an accessibility dependency.

Rules:

- Never call `browser.close()` or `context.close()`.
- Do not call `bringToFront()` unless the user asks.
- Do not use `force: true`, `dispatchEvent`, or `element.click()` inside `page.evaluate()` to bypass UI blockers.
- Use `getCDPSession({ page: state.page })`; do not use `state.page.context().newCDPSession()`.
- Prefer `waitForLoadState("domcontentloaded")`, `waitForPageLoad(...)`, and explicit selectors over sleeps.
- Always pass absolute paths to screenshot/download/video artifact APIs.

## CCT Tunnel Pairing

For remote `cct-ui-international-payments` browser checks, use the tunnel skill or SSH tooling
provided by the target environment before this skill. Remote tunnel implementation is intentionally
not bundled here because it contains machine-specific network and repository credentials.

The tunnel must provide:

- `5000` FRKK
- `5555` standalone
- `9000` host-shell

After the tunnel is active, use this skill for the browser inspection.
