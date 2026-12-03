# Gemini Ultrafast ⚡

**A browser agent with a dynamic, indexed action space—powered entirely by Google's Gemini API.**

Forked from [browser-use/jev-ultrafast](https://github.com/browser-use/jev-ultrafast) and adapted to run on a single `GEMINI_API_KEY` (no TypeSafe or OpenRouter key required):

- **Decisions (`gemini-decision-1`):** Picks the next operation and element target in a single zero-output-token request via Google's Gemini Decisions API (`/v1beta/decisions`).
- **Field text (`gemini-3.5-flash-lite`):** Generates text values only when the operation is `TYPE_TEXT`, with minimal thinking (`thinkingLevel: "MINIMAL"`) and JSON schema enforcement via native `generateContent`.
- **Browser control (`browser-harness`):** Uses your existing local Browser Harness CDP daemon directly.

## The action space

Every observation produces a numbered element table:

```text
[1] button    Change ticket type · Round trip
[2] combobox  Where from?        · San Francisco
[3] combobox  Where to?          · empty
[4] textbox   Departure          · empty
...
```

The operations are `CLICK`, `TYPE_TEXT`, `SELECT`, `SCROLL_UP`, `SCROLL_DOWN`, `WAIT`, `DONE`, and `BLOCKED`. Only supported operations and targets are offered.

```text
                      one Gemini Decisions API request
                     ┌────────────────────────────────┐
page → element table → operation                      │
                     │ click_target (if ≥ 2 targets)  │
                     │ type_text_target (if ≥ 2)      │
                     │ select_target (if ≥ 2)         │
                     └───────────────┬────────────────┘
                         use the matching target
                                     │
                    CLICK [7] ───────┤──→ browser-harness (CDP)
                TYPE_TEXT [3] ───────┘
                          ↓
           gemini-3.5-flash-lite → text → browser-harness (CDP)
```

Target questions are speculative—if the operation is `CLICK`, only `click_target` executes. Because `gemini-decision-1` requires 2–255 choices per `choice` question, any operation with only 1 eligible target resolves deterministically without sending a 1-option choice head.

## Try the original demo

```bash
git clone https://github.com/hsearcy/gemini-ultrafast.git
cd gemini-ultrafast
uv sync
cp .env.example .env
# Add your GEMINI_API_KEY (from https://aistudio.google.com/apikey) to .env
uv run gemini-ultrafast
```

Open **http://127.0.0.1:8766** and click **Start demo → Run automatically** (or **Choose next** to step through decisions).

### WSL2 → Windows Chrome / Brave (CDP over loopback)

If you run WSL2 targeting a Windows debug browser on port `9222`, start your debug browser and set `BU_CDP_URL`:

```bash
BU_CDP_URL=http://127.0.0.1:9222 uv run gemini-ultrafast
```

*(On native Linux or macOS with local Chrome/Brave, omit `BU_CDP_URL` so Browser Harness connects directly.)*

## CLI & Agent Usage (`gfast`)

Run any browser task in one shell call (great for delegating multi-step navigation from Claude Code, Codex, Antigravity, Grok, or scripts):

```bash
uv run gfast run \
  --url "https://en.wikipedia.org/wiki/Main_Page" \
  --goal "Find and open the Wikipedia article about Gödel’s incompleteness theorems." \
  --json
```

Pass `--keep-open` to leave the tab open and return its CDP `target_id` in the JSON output so a calling agent can verify the result or take over seamlessly in `browser-harness`. Pass `--max-steps 20` to bound action count.

Launch the web inspector:

```bash
uv run gfast ui
# (or simply: uv run gemini-ultrafast)
```

### Cross-harness Agent Skill

This repo ships a portable agent skill in [skill/SKILL.md](skill/SKILL.md) that teaches coding agents when to use `gfast run` vs `browser-harness` directly and how to hand off tabs via `--keep-open --json`.

Install symlinks into `~/.agents/skills`, `~/.claude/skills`, `~/.codex/skills`, and `~/.grok/rules`:

```bash
./scripts/install_skill.sh
```

## Use the library or examples

```python
from gemini_ultrafast import Agent
from gemini_ultrafast.demo import load_environment

load_environment()
with Agent(
    "https://www.google.com/travel/flights?hl=en",
    "Find one-way flights from Zurich to London on March 20, 2027, "
    "for one adult in economy. Stop when matching flight options are visible.",
) as agent:
    for state in agent.run():
        print(state["elapsed_ms"], state["status"])
```

Run the Google Flights verification example:

```bash
uv run python examples/flights.py --keep-open
```

## Configuration (`.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(required)* | Google AI Studio API key (also accepts `GOOGLE_API_KEY`) |
| `GEMINI_DECISION_MODEL` | `gemini-decision-1` | Decision model for operation & target heads |
| `GEMINI_TEXT_MODEL` | `gemini-3.5-flash-lite` | Text helper model for `TYPE_TEXT` (e.g. `gemini-3.5-flash-lite`, `gemini-2.5-flash`) |
| `GEMINI_TEXT_THINKING` | auto | Thinking override (`0`, `minimal`, `low`, `medium`, `high`, `default`). Auto uses `thinkingBudget=0` for 2.5 and `thinkingLevel=MINIMAL` for 3.x/4.x. |
| `GEMINI_API_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Gemini API base URL |
| `GEMINI_DEMO_PORT` | `8766` | Loopback port for the local inspector |
| `BU_CDP_URL` | `http://127.0.0.1:9222` | Browser Harness CDP target URL |

## Small enough to read

| File | Job |
| --- | --- |
| [agent.py](gemini_ultrafast/agent.py) | The complete loop and text-helper handoff |
| [snapshot.js](gemini_ultrafast/snapshot.js) | Atomic DOM snapshot, indexed controls, freshness guards |
| [browser.py](gemini_ultrafast/browser.py) | Browser Harness CDP connection, current geometry, execution |
| [model.py](gemini_ultrafast/model.py) | Gemini Decision 1 heads and Gemini Flash-Lite text helper |
| [questions.py](gemini_ultrafast/questions.py) | Model instructions |
| [demo.py](gemini_ultrafast/demo.py) | Local loopback inspector |
| [cli.py](gemini_ultrafast/cli.py) | `gfast run` / `gfast ui` CLI with JSON output and tab handoff |
| [SKILL.md](skill/SKILL.md) | Cross-harness agent skill for Claude Code, Codex, Antigravity, Grok |

## Development

```bash
uv run ruff check .
uv run pytest
node --check gemini_ultrafast/static/app.js
node --check gemini_ultrafast/snapshot.js
uv build
```

Tests are offline and never call paid APIs. `uv run python scripts/check_guards.py` checks real controls in your local browser without model calls.
