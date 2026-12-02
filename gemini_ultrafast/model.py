"""Gemini Decision 1 makes choices; Gemini Flash-Lite writes field values when TYPE_TEXT is selected."""

import json
import math
import os
import time

import httpx

from .questions import NEXT_ACTION, TARGET, TEXT_VALUE

CLIENT = httpx.Client(http2=True, timeout=25)
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_DECISION_MODEL = "gemini-decision-1"
DEFAULT_TEXT_MODEL = "gemini-3.5-flash-lite"
MAX_CHOICES = 255


def api_key():
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        raise ValueError("Missing GEMINI_API_KEY; set GEMINI_API_KEY in .env or your environment.")
    return key


def base_url():
    return os.environ.get("GEMINI_API_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def post_json(url, key, body):
    for attempt in range(3):
        try:
            response = CLIENT.post(
                url,
                json=body,
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            )
        except httpx.HTTPError:
            raise RuntimeError("Gemini API connection failed; no action executed.") from None
        if response.status_code in {429, 529, 503} and attempt < 2:
            time.sleep(0.5 * 2**attempt)
            continue
        if response.is_error:
            detail = ""
            try:
                msg = response.json().get("error", {}).get("message")
                if isinstance(msg, str) and msg.strip():
                    detail = f" ({msg.strip()[:200]})"
            except ValueError:
                pass
            raise RuntimeError(f"Gemini API returned HTTP {response.status_code}{detail}; no action executed.")
        return response.json()
    raise RuntimeError("Gemini API unavailable")


def validate_choice(answer, ids):
    try:
        probabilities = answer["probabilities"]
        numbers = [*probabilities.values(), answer["confidence"]]
        valid = (
            answer["choice"] in ids
            and set(probabilities) == set(ids)
            and all(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1 for n in numbers)
            and abs(sum(probabilities.values()) - 1) < 0.02
            and probabilities[answer["choice"]] >= max(probabilities.values()) - 1e-6
        )
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("Invalid Gemini Decision response; no action executed.")
    return answer


def action_space(actions):
    """One index per observed element; each operation has its own valid target choices."""
    elements, indices, targets, controls = [], {}, {}, {}
    operations = {"click": "CLICK", "fill": "TYPE_TEXT", "select": "SELECT"}
    for action in actions:
        kind = action["kind"]
        if kind not in operations:
            controls[action["id"].upper()] = action
            continue
        node = action["node"]
        if node not in indices:
            index = str(len(elements) + 1)
            indices[node] = index
            element = {k: action[k] for k in ("role", "value", "checked", "selected", "expanded") if k in action}
            element.update(index=index, label=action["label"].split(" → ")[0], operations=[])
            if kind == "select":
                element["value"] = action.get("current_value", "")
                element["options"] = []
            elements.append(element)
        index = indices[node]
        operation = operations[kind]
        group = targets.setdefault(operation, {})
        element = elements[int(index) - 1]
        if operation not in element["operations"]:
            element["operations"].append(operation)
        target = index
        if kind == "select":
            target = f"{index}:{len(element['options']) + 1}"
            element["options"].append({"index": target, "label": action["label"], "value": action["value"]})
        group[target] = action
    return elements, targets, controls


def format_candidate(index, action):
    """Format a candidate element as a concise string for Gemini Decision 1 choice criteria."""
    parts = [f"[{index}] {action['label']}"]
    if "role" in action:
        parts.append(f"role={action['role']}")
    current_value = action.get("current_value", action.get("value", ""))
    if current_value != "":
        parts.append(f"value={json.dumps(current_value)}")
    for attr in ("checked", "selected", "expanded"):
        if attr in action:
            parts.append(f"{attr}={action[attr]}")
    return " · ".join(parts)


def choose(state, goal, history):
    key = api_key()
    elements, targets, controls = action_space(state["actions"])
    labels = {
        "CLICK": "Click an element, button, menu option, autocomplete suggestion, or calendar day.",
        "TYPE_TEXT": "Enter or replace text in an editable field. A Gemini text model will supply the value.",
        "SELECT": "Select an observed dropdown value.",
    }
    operations = {k: labels[k] for k in targets}
    operations.update({k: v["label"] for k, v in controls.items()})
    operations.update(DONE="Every requirement is visibly satisfied.", BLOCKED="No supported operation can progress.")

    questions = {
        "operation": {
            "type": "choice",
            "instructions": f"Goal: {goal}\n\n{NEXT_ACTION}",
            "criteria": operations,
        }
    }
    singleton_targets = {}
    capped_targets = {}
    for operation, candidates in targets.items():
        # Gemini Decision 1 choice questions require 2..255 options.
        # If an operation has only one candidate, resolve it deterministically without an invalid 1-way choice.
        limited = dict(list(candidates.items())[:MAX_CHOICES])
        capped_targets[operation] = limited
        if len(limited) == 1:
            singleton_targets[operation] = next(iter(limited))
            continue
        questions[operation.lower() + "_target"] = {
            "type": "choice",
            "instructions": f"Goal: {goal}\nSelected operation: {operation}\n\n{NEXT_ACTION}\n\n{TARGET}",
            "criteria": {index: format_candidate(index, action) for index, action in limited.items()},
        }

    observed_state = {
        "page": {k: state[k] for k in ("url", "title", "text")},
        "elements": elements,
        "recent_actions": [
            {k: h.get(k) for k in ("action", "kind", "text", "page_changed")} for h in history[-10:]
        ],
    }
    decision_model = os.environ.get("GEMINI_DECISION_MODEL", DEFAULT_DECISION_MODEL)
    body = {
        "model": decision_model,
        "input": json.dumps(observed_state, separators=(",", ":")),
        "questions": questions,
    }
    started = time.perf_counter()
    result = post_json(f"{base_url()}/decisions", key, body)
    answers = result.get("answers", {})
    operation_answer = validate_choice(answers.get("operation", {}), operations)
    operation = operation_answer["choice"]
    target = None
    target_answer = None
    probabilities = {}
    if operation in capped_targets:
        if operation in singleton_targets:
            only = singleton_targets[operation]
            target_answer = {"choice": only, "probabilities": {only: 1.0}, "confidence": 1.0}
        else:
            # Unused target heads cannot cause an action. Validate only the head selected by the operation.
            target_answer = validate_choice(answers.get(operation.lower() + "_target", {}), capped_targets[operation])
        target = target_answer["choice"]
        choice = capped_targets[operation][target]["id"]
        probabilities = {a["id"]: target_answer["probabilities"][idx] for idx, a in capped_targets[operation].items()}
    else:
        choice = controls[operation]["id"] if operation in controls else operation
        probabilities[choice] = operation_answer["probabilities"][operation]
    usage = result.get("usage") or result.get("usage_metadata") or result.get("usageMetadata") or {}
    return {
        "choice": choice,
        "operation": operation,
        "target": target,
        "confidence": operation_answer["confidence"],
        "probabilities": probabilities,
        "operation_probabilities": operation_answer["probabilities"],
        "target_probabilities": target_answer["probabilities"] if target_answer else {},
        "target_confidence": target_answer["confidence"] if target_answer else None,
        "raw_answers": answers,
        "model": result.get("model", decision_model),
        "usage": usage,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "request": {**body, "parsed_input": observed_state},
    }


def field_context(goal, action, page, history):
    return {
        "goal": goal,
        "field": {k: action.get(k) for k in ("label", "role", "value")},
        "page": {"title": page["title"], "text": page["text"][:6000]},
        "recent_actions": [{k: h.get(k) for k in ("action", "text")} for h in history[-6:]],
    }


def thinking_config(model_name):
    override = os.environ.get("GEMINI_TEXT_THINKING", "").strip().lower()
    if override == "default":
        return None
    if override in {"minimal", "low", "medium", "high"}:
        return {"thinkingLevel": override.upper()}
    if override.isdigit():
        return {"thinkingBudget": int(override)}
    lower = model_name.lower()
    if "gemini-2.5" in lower:
        return {"thinkingBudget": 0}
    if lower.startswith(("gemini-3", "gemini-4")):
        return {"thinkingLevel": "MINIMAL"}
    return None


def field_text(context):
    key = api_key()
    model = os.environ.get("GEMINI_TEXT_MODEL", DEFAULT_TEXT_MODEL)
    generation_config = {
        "temperature": 0,
        "maxOutputTokens": 256,
        "responseMimeType": "application/json",
        "responseSchema": {
            "type": "OBJECT",
            "properties": {"text": {"type": "STRING", "nullable": True}},
            "required": ["text"],
        },
    }
    thinking = thinking_config(model)
    if thinking is not None:
        generation_config["thinkingConfig"] = thinking

    body = {
        "systemInstruction": {"parts": [{"text": TEXT_VALUE}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(context)}]}],
        "generationConfig": generation_config,
    }
    started = time.perf_counter()
    result = post_json(f"{base_url()}/models/{model}:generateContent", key, body)
    try:
        parts = result["candidates"][0]["content"]["parts"]
        raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        output = json.loads(raw)
        value = output["text"]
        if set(output) != {"text"} or not isinstance(value, str) or not value.strip() or len(value) > 2000:
            raise ValueError()
    except (ValueError, KeyError, TypeError, IndexError):
        raise ValueError("Gemini text helper returned no valid field value; nothing typed.") from None
    return value, {
        "model": model,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "usage": result.get("usageMetadata", {}),
    }
