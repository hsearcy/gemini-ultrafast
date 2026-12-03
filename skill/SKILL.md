---
name: gemini-ultrafast
description: >-
  Fast browser sub-agent powered by Gemini Decision 1 + Gemini Flash-Lite over
  browser-harness (CDP). Use for multi-step web UI navigation, search forms,
  date pickers, autocomplete dropdowns, and filter-and-open flows where you
  only need to reach the result state quickly without spending multiple frontier
  model turns driving browser-harness step by step.
---

# gemini-ultrafast (`gfast`)

Delegates multi-step UI navigation to a tight closed-set decision loop (`gemini-decision-1` + `gemini-3.5-flash-lite` over `browser-harness` CDP) in **one shell call** (~3–10 seconds, ~$0.003–$0.01 per task, zero AX-tree bloat in your context).

## Routing: `gfast` vs `browser-harness` vs `curl`

- **Use `curl` / HTTP fetch:** Public content readable without browser interaction or JS rendering.
- **Use `gfast run`:** Multi-step UI flows where you want the outcome fast—search forms, autocomplete dropdowns, date pickers, faceted filters, pagination/navigation, opening a specific listing or article.
- **Use `browser-harness` directly:** Single-page reads or JS extraction on a known URL, visual/screenshot inspection, shadow DOM, iframes, file uploads, pop-up tabs, canvas, keyboard-heavy editors, logins/MFA/passwords, or destructive/commit actions (sending, paying, deleting, booking).
- **Best pattern (handoff):** Let `gfast run --keep-open --json` complete the multi-step navigation, then inspect/verify or continue on the returned `target_id` in `browser-harness`.

## Command

```bash
gfast run \
  --url "https://example.com" \
  --goal "Find one-way flights from Zurich to London on March 20, 2027, for one adult in economy. Stop when matching flight options are visible. Do not select or book a flight." \
  --keep-open \
  --json
```

### Flags

- `--url <URL>`: Starting URL (required).
- `--goal "<text>"`: Clear, specific natural-language goal including stop condition (repeatable for ordered sub-goals). Explicitly state what NOT to do (e.g., `"Do not select or book"` / `"Do not submit payment"`).
- `--keep-open`: Keep the tab open after completion and include `target_id` in the JSON output for `browser-harness` verification or takeover. Always close the tab when finished.
- `--json`: Print a single structured JSON summary on stdout (`status`, `url`, `title`, `target_id`, `elapsed_ms`, `actions_taken`, `history`, `fields`, `text_excerpt`, `usage`, `error`).
- `--max-steps <N>`: Cap browser actions (default `60`; use `15`–`25` for bounded sub-tasks).
- `--verbose`: Stream step progress to stderr while keeping stdout clean JSON.

### Exit codes

- `0`: `status == "done"` (model reported goal satisfied — still verify independently).
- `2`: `status == "blocked"` (model could not progress; inspect `target_id` or take over with `browser-harness`).
- `1`: Runtime/API/browser error (details in JSON `"error"`).

## Verification & Handoff Pattern

`status: "done"` is a model claim, not proof. When accuracy matters:

1. Run `gfast run --url ... --goal ... --keep-open --json`.
2. Check `url`, `fields`, and `text_excerpt` in the returned JSON.
3. If you need deeper verification or further actions, attach to `target_id` in `browser-harness` (e.g., `switch_tab(target_id)` then `js(...)` or `capture_screenshot()`), and close the tab via `cdp("Target.closeTarget", targetId=target_id)` when done.
4. If `status == "blocked"`, take over on that same `target_id` with `browser-harness` instead of restarting from scratch.

## Interactive Inspector

For manual debugging or watching probability distributions live:

```bash
gfast ui
```

Opens the local loopback inspector at `http://127.0.0.1:8766`.

## Safety

- Never pass passwords, secrets, or sensitive personal data into `--goal`; page text is sent to the Gemini API.
- For sensitive/commit actions (purchase, send, delete), end `--goal` right before the commit step with `--keep-open`, verify the state, ask the user if needed, and complete the final step manually or via `browser-harness`.
