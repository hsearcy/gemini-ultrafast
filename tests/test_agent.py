"""Offline contracts for the Gemini Decision 1 + Flash-Lite browser agent. No paid APIs."""

import json
import time
from copy import deepcopy
from unittest.mock import Mock

import pytest

from gemini_ultrafast import agent as loop
from gemini_ultrafast import model
from gemini_ultrafast.browser import StalePage, browser_operation, fingerprint


def page():
    state = {
        "url": "https://example.test/",
        "title": "Search",
        "text": "Search",
        "scroll": {"y": 0},
        "actions": [
            {"id": "e1", "kind": "fill", "label": "Search", "role": "textbox", "value": "", "node": 10},
            {"id": "e2", "kind": "click", "label": "Open Search", "role": "textbox", "value": "", "node": 10},
            {"id": "e3", "kind": "click", "label": "Go", "role": "button", "value": "", "node": 20},
            {"id": "wait", "kind": "wait", "label": "Wait"},
        ],
    }
    state["fingerprint"] = fingerprint(state)
    return state


def two_field_page():
    state = page()
    state["actions"].insert(
        1,
        {"id": "e4", "kind": "fill", "label": "Destination", "role": "textbox", "value": "", "node": 15},
    )
    state["fingerprint"] = fingerprint(state)
    return state


def choice(ids, selected):
    return {"choice": selected, "confidence": 1.0, "probabilities": {i: float(i == selected) for i in ids}}


def decision(action="e1"):
    return {
        "choice": action,
        "operation": "TYPE_TEXT",
        "target": "1",
        "confidence": 1.0,
        "probabilities": {action: 1.0},
        "latency_ms": 10,
        "usage": {},
    }


def gemini_text_response(text, *, thought=None):
    parts = []
    if thought is not None:
        parts.append({"text": thought, "thought": True})
    parts.append({"text": text})
    return {
        "candidates": [{"content": {"parts": parts, "role": "model"}}],
        "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 6, "totalTokenCount": 56},
    }


@pytest.mark.parametrize("mutation", ["unknown", "nan", "missing", "negative", "non_max", "confidence"])
def test_invalid_choice_is_rejected(mutation):
    a = choice(["a", "b"], "a")
    if mutation == "unknown":
        a["choice"] = "invented"
    elif mutation == "nan":
        a["probabilities"]["a"] = float("nan")
    elif mutation == "missing":
        del a["probabilities"]["b"]
    elif mutation == "negative":
        a["probabilities"]["b"] = -1
    elif mutation == "non_max":
        a["choice"] = "b"
    else:
        a["confidence"] = 5
    with pytest.raises(ValueError, match="Invalid Gemini Decision"):
        model.validate_choice(a, {"a", "b"})


def test_one_index_per_node_with_operation_specific_targets():
    elements, targets, controls = model.action_space(page()["actions"])
    assert len(elements) == 2
    assert elements[0]["operations"] == ["TYPE_TEXT", "CLICK"]
    assert targets["TYPE_TEXT"]["1"]["id"] == "e1"
    assert targets["CLICK"]["1"]["id"] == "e2"
    assert targets["CLICK"]["2"]["id"] == "e3"
    assert "WAIT" in controls


def test_singleton_target_head_is_resolved_without_invalid_one_option_choice(monkeypatch):
    calls = []

    def post(url, key, body):
        calls.append((url, key, body))
        return {
            "answers": {
                "operation": choice(body["questions"]["operation"]["criteria"], "TYPE_TEXT"),
                "click_target": {"choice": "invented"},
            },
            "usage": {"total_input_tokens": 120, "total_output_tokens": 0},
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(model, "post_json", post)
    d = model.choose(page(), "Find a book", [])
    assert len(calls) == 1
    url, key, body = calls[0]
    assert url.endswith("/v1beta/decisions")
    assert key == "test-key"
    assert body["model"] == "gemini-decision-1"
    assert isinstance(body["input"], str)
    # Only 1 TYPE_TEXT field exists, so Gemini must not receive a 1-option choice question.
    assert set(body["questions"]) == {"operation", "click_target"}
    assert d["operation"] == "TYPE_TEXT" and d["target"] == "1" and d["choice"] == "e1"
    assert d["target_confidence"] == 1.0 and d["probabilities"] == {"e1": 1.0}


def test_all_multi_target_heads_are_one_request_and_only_matching_head_executes(monkeypatch):
    calls = []

    def post(_url, _key, body):
        calls.append(body)
        return {
            "answers": {
                "operation": choice(body["questions"]["operation"]["criteria"], "TYPE_TEXT"),
                "type_text_target": choice(body["questions"]["type_text_target"]["criteria"], "2"),
                "click_target": {"choice": "invented"},
            },
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(model, "post_json", post)
    d = model.choose(two_field_page(), "Find a flight to London", [])
    assert len(calls) == 1
    assert set(calls[0]["questions"]) == {"operation", "click_target", "type_text_target"}
    for q in calls[0]["questions"].values():
        assert isinstance(q["instructions"], str)
        assert all(isinstance(v, str) for v in q["criteria"].values())
        assert 2 <= len(q["criteria"]) <= 255
    assert d["operation"] == "TYPE_TEXT" and d["target"] == "2" and d["choice"] == "e4"


def test_click_cannot_consume_a_text_target(monkeypatch):
    def post(_url, _key, body):
        return {
            "answers": {
                "operation": choice(body["questions"]["operation"]["criteria"], "CLICK"),
                "click_target": choice(["1", "2", "999"], "999"),
            },
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(model, "post_json", post)
    with pytest.raises(ValueError, match="Invalid Gemini Decision"):
        model.choose(page(), "Find a book", [])


def test_target_head_receives_control_state_and_full_next_step_rules(monkeypatch):
    p = page()
    p["actions"].insert(
        0,
        {
            "id": "toggle",
            "kind": "click",
            "label": "Free cancellation",
            "node": 30,
            "role": "checkbox",
            "checked": "true",
            "selected": False,
        },
    )

    def post(_url, _key, body):
        questions = body["questions"]
        target = questions["click_target"]
        assert "checked=true" in target["criteria"]["1"]
        assert "selected=False" in target["criteria"]["1"]
        assert model.NEXT_ACTION in target["instructions"]
        return {
            "answers": {
                "operation": choice(questions["operation"]["criteria"], "CLICK"),
                "click_target": choice(target["criteria"], "3"),
            },
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(model, "post_json", post)
    d = model.choose(p, "Search with free cancellation", [])
    assert d["choice"] == "e3"


def test_quoted_task_text_still_uses_gemini_flash_lite(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_TEXT_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TEXT_THINKING", raising=False)
    post = Mock(return_value=gemini_text_response('{"text":"Zurich"}', thought="ignored"))
    monkeypatch.setattr(model, "post_json", post)
    context = model.field_context('Fly from "Zurich" to London', page()["actions"][0], page(), [])
    value, meta = model.field_text(context)
    assert value == "Zurich"
    assert meta["model"] == "gemini-3.5-flash-lite"
    assert post.call_count == 1
    url, key, body = post.call_args.args
    assert url.endswith("/v1beta/models/gemini-3.5-flash-lite:generateContent")
    assert key == "test-key"
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}
    sent = json.loads(body["contents"][0]["parts"][0]["text"])
    assert sent["goal"] == 'Fly from "Zurich" to London'


def test_gemini_25_text_model_uses_zero_thinking_budget(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_TEXT_MODEL", "gemini-2.5-flash")
    monkeypatch.delenv("GEMINI_TEXT_THINKING", raising=False)
    post = Mock(return_value=gemini_text_response('{"text":"London"}'))
    monkeypatch.setattr(model, "post_json", post)
    value, meta = model.field_text({"goal": "Fly to London"})
    assert value == "London"
    assert meta["model"] == "gemini-2.5-flash"
    body = post.call_args.args[2]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_missing_gemini_credential_stops_before_guessing(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        model.field_text({"goal": 'Enter "Zurich"'})
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        model.choose(page(), "Find a book", [])


@pytest.fixture
def runner():
    a = loop.Agent.__new__(loop.Agent)
    a.screenshots = False
    a.pending_text = None
    p = page()
    a.state = {
        "browser": Mock(fresh=Mock(return_value=True), observe=Mock(return_value=p)),
        "page": p,
        "decision": decision(),
        "goal": "Find a book",
        "history": [],
        "decisions": [],
        "status": "predicted",
        "started_at": time.perf_counter(),
        "record": False,
        "text_calls": [],
    }
    return a


def test_stale_decision_is_consumed_before_any_mutation(runner):
    runner.state["browser"].fresh.return_value = False
    with pytest.raises(StalePage):
        runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    runner.state["browser"].act.assert_not_called()
    assert runner.state["decision"] is None


def test_generated_text_reused_only_for_identical_retry_context(runner, monkeypatch):
    helper = Mock(return_value=("book", {"model": "gemini-2.5-flash-lite", "latency_ms": 10}))
    monkeypatch.setattr(loop, "field_text", helper)
    runner.state["browser"].act.side_effect = [StalePage("Changed before input"), None]
    with pytest.raises(StalePage):
        runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    runner.state["decision"] = decision()
    runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    assert helper.call_count == 1
    assert runner.state["browser"].act.call_count == 2  # The first call rejects before any browser input.
    assert runner.pending_text is None


def test_changed_field_context_does_not_reuse_generated_text(runner, monkeypatch):
    helper = Mock(return_value=("book", {"model": "gemini-2.5-flash-lite", "latency_ms": 10}))
    monkeypatch.setattr(loop, "field_text", helper)
    runner.state["browser"].act.side_effect = [StalePage("Changed before input"), None]
    with pytest.raises(StalePage):
        runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    runner.state["page"]["text"] = "Different page context"
    runner.state["decision"] = decision()
    runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    assert helper.call_count == 2


def test_loading_waits_do_not_trigger_no_progress_stop(runner):
    for _ in range(5):
        runner.state["decision"] = decision("wait")
        runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    assert len(runner.state["history"]) == 5 and runner.state["status"] == "ready"


def test_stale_observation_preserves_executed_action(runner):
    runner.state["decision"] = decision("e3")
    runner.state["browser"].observe.side_effect = StalePage("changed")
    with pytest.raises(StalePage):
        runner.command("act", {"fingerprint": runner.state["page"]["fingerprint"]})
    assert runner.state["history"][-1]["action"] == "Go"
    runner.state["browser"].act.assert_called_once()


def test_observation_is_one_atomic_browser_read(monkeypatch):
    import gemini_ultrafast.browser as browser

    p = page()
    cdp = Mock(return_value={"result": {"value": p}})
    monkeypatch.setattr(browser, "cdp", cdp)
    actual = browser_operation({"operation": "observe", "session": "test", "screenshot": False})
    assert actual["actions"] == p["actions"]
    assert cdp.call_count == 1
    assert cdp.call_args.args[0] == "Runtime.evaluate"


def test_executor_rejects_a_stale_page_before_browser_input(monkeypatch):
    import gemini_ultrafast.browser as browser

    b = browser.Browser.__new__(browser.Browser)
    b.fresh = Mock(return_value=False)
    operation = Mock()
    monkeypatch.setattr(browser, "browser_operation", operation)
    with pytest.raises(StalePage):
        b.act(page()["actions"][0], page(), "book")
    operation.assert_not_called()


@pytest.mark.parametrize("response", [{"exceptionDetails": {}}, {"result": {}}])
def test_interrupted_dropdown_mutation_cannot_be_retried_as_stale(monkeypatch, response):
    import gemini_ultrafast.browser as browser

    # A navigation can destroy the evaluation result after the change event already fired.
    if "exceptionDetails" in response:
        response["exceptionDetails"] = {"text": "Execution context destroyed"}
    cdp = Mock(return_value=response)
    monkeypatch.setattr(browser, "cdp", cdp)
    with pytest.raises(RuntimeError, match="Dropdown execution"):
        browser_operation(
            {
                "operation": "act",
                "session": "test",
                "action": {
                    "id": "e1",
                    "kind": "select",
                    "node": 1,
                    "value": "Design",
                },
            }
        )
    assert cdp.call_count == 1


def test_fingerprint_tracks_values_and_identity_not_screenshots():
    p = page()
    other = deepcopy(p)
    other["screenshot"] = "changed"
    assert fingerprint(p) == fingerprint(other)
    other["actions"][0]["node"] = 99
    assert fingerprint(p) != fingerprint(other)


@pytest.mark.parametrize("changed", ["Departure", "Where from?", "Where to?", "year"])
def test_flight_verification_rejects_wrong_trip(changed):
    from examples.flights import verify

    actual = {
        "url": "https://www.google.com/travel/flights/search?tfs=example",
        "text": "Track prices from Zürich to London departing 2027-03-20",
        "actions": [
            {"label": k, "value": v}
            for k, v in [
                ("Change ticket type. One way", "One way"),
                ("Where from?", "Zürich"),
                ("Where to?", "London"),
                ("Departure", "Sat, Mar 20"),
                ("Nonstop flight on Saturday, March 20. Select flight", ""),
            ]
        ],
    }
    assert verify(actual)["passed"]
    if changed == "year":
        actual["text"] = actual["text"].replace("2027", "2028")
    else:
        next(a for a in actual["actions"] if a["label"] == changed)["value"] = "wrong"
    assert not verify(actual)["passed"]


@pytest.mark.parametrize(
    "content", ["Thinking: Zurich", '{"text":null}', '{"text":"Zurich","extra":true}', '{"text":123}']
)
def test_text_helper_rejects_invalid_values(monkeypatch, content):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(model, "post_json", Mock(return_value=gemini_text_response(content)))
    with pytest.raises(ValueError, match="nothing typed"):
        model.field_text({"goal": "Find a flight"})


def test_navigation_during_prediction_reobserves_without_action(runner):
    runner.state["browser"].fresh.side_effect = StalePage("Document navigating")
    runner.command("tick")
    assert runner.state["status"] == "ready"
    assert runner.state["decision"] is None
    runner.state["browser"].act.assert_not_called()


def test_cli_run_json_and_keep_open_handoff(monkeypatch, capsys):
    from gemini_ultrafast import cli

    p = page()
    snap = {
        "status": "done",
        "page": p,
        "elapsed_ms": 1234,
        "history": [
            {
                "step": 1,
                "operation": "CLICK",
                "action": "Go",
                "text": None,
                "latency_ms": 220,
                "page_changed": True,
            }
        ],
        "decisions": [{"usage": {"total_input_tokens": 1000}}],
        "text_calls": [{"usage": {"promptTokenCount": 200, "candidatesTokenCount": 10}}],
    }

    class FakeAgent:
        closed = False

        def __init__(self, url, goal, *, max_steps=60):
            self.url = url
            self.goal = goal
            self.max_steps = max_steps
            self.browser = Mock(target="TARGET-123")

        def run(self):
            yield snap

        def snapshot(self):
            return snap

        def close(self):
            FakeAgent.closed = True

    monkeypatch.setattr(cli, "load_environment", lambda _f=None: None)
    monkeypatch.setattr(cli, "Agent", FakeAgent)
    code = cli.main(["run", "--url", "https://example.test", "--goal", "Click Go", "--keep-open", "--json"])
    assert code == 0
    assert FakeAgent.closed is False
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "done"
    assert out["target_id"] == "TARGET-123"
    assert out["kept_open"] is True
    assert out["actions_taken"] == 1
    assert out["usage"]["decision_input_tokens"] == 1000
    assert out["usage"]["text_output_tokens"] == 10


def test_cli_run_blocked_returns_exit_2_and_closes_tab(monkeypatch, capsys):
    from gemini_ultrafast import cli

    snap = {
        "status": "blocked",
        "page": page(),
        "elapsed_ms": 500,
        "history": [],
        "decisions": [],
        "text_calls": [],
    }

    class FakeAgent:
        closed = False

        def __init__(self, *_a, **_kw):
            self.browser = Mock(target="TARGET-456")

        def run(self):
            yield snap

        def snapshot(self):
            return snap

        def close(self):
            FakeAgent.closed = True

    monkeypatch.setattr(cli, "load_environment", lambda _f=None: None)
    monkeypatch.setattr(cli, "Agent", FakeAgent)
    code = cli.main(["run", "--url", "https://example.test", "--goal", "Blocked task", "--json"])
    assert code == 2
    assert FakeAgent.closed is True
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "blocked"
    assert out["target_id"] is None
    assert out["kept_open"] is False


def test_cli_run_error_emits_valid_json_and_returns_exit_1(monkeypatch, capsys):
    from gemini_ultrafast import cli

    def boom(*_a, **_kw):
        raise RuntimeError("Missing GEMINI_API_KEY")

    monkeypatch.setattr(cli, "load_environment", lambda _f=None: None)
    monkeypatch.setattr(cli, "Agent", boom)
    code = cli.main(["run", "--url", "https://example.test", "--goal", "Fail", "--json"])
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "error"
    assert "GEMINI_API_KEY" in out["error"]


def test_cli_defaults_to_ui(monkeypatch):
    from gemini_ultrafast import cli

    called = Mock()
    monkeypatch.setattr(cli, "ui_main", called)
    assert cli.main([]) == 0
    assert cli.main(["ui"]) == 0
    assert called.call_count == 2
