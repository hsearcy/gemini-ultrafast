# Gemini Ultrafast

Fork of `browser-use/jev-ultrafast` using Google's Gemini Decision 1 + Gemini Flash-Lite on a single `GEMINI_API_KEY`.
Read README.md before editing. Keep the loop small: page -> indexed elements -> operation + target -> execution.

- The input is one natural-language goal. Do not add site-specific plans or hardcoded field values.
- Gemini Decision 1 chooses an operation and operation-specific target heads in one request. Consume only the selected operation's target.
- Gemini Decision 1 `choice` questions require 2..255 options; single-candidate target heads resolve deterministically without sending a 1-option choice question.
- Targets must map to observed elements and supported operations. Never let the model emit selectors or executable code.
- TYPE_TEXT invokes the Gemini text helper (default `gemini-3.5-flash-lite` via `GEMINI_API_KEY`, no OpenRouter). Cache a stale retry's value only while its entire helper input is identical.
- Never retry a browser mutation. Log execution before observing its result.
- Screenshots are optional; the model does not consume them.
- Keep credentials server-side and .env ignored. Tests must not call paid APIs.
- Verify actual final outcomes independently. A DONE choice is not proof of success.
- Do not commit or push unless the user requests it.

Checks: uv run ruff check ., uv run pytest, node --check gemini_ultrafast/static/app.js, node --check gemini_ultrafast/snapshot.js, uv build.
