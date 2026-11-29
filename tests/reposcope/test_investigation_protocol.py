import hashlib
import json

import httpx
import pytest

from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.events import estimate_cost, export_otlp
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import InvestigationProvider, conservative_tokens, wire_request
from reposcope.llm.token_budget import TokenBudget


@pytest.fixture
def provider_env(monkeypatch):
    for name in ("CONFIG", "THINKING", "TOKENIZER_CONFIG", "EXPECTED_BASE_URL", "EXPECTED_MODEL"):
        monkeypatch.delenv("REPOSCOPE_LLM_" + name, raising=False)
    monkeypatch.setenv("REPOSCOPE_LLM_BASE_URL", "https://provider.example/v1")
    monkeypatch.setenv("REPOSCOPE_LLM_MODEL", "fixture-model")
    monkeypatch.setenv("REPOSCOPE_LLM_API_KEY", "fixture-private-key")


def mock_transport(monkeypatch, message, *, usage=True):
    requests = []
    original = httpx.Client

    def handle(request):
        requests.append(json.loads(request.content))
        body = {"choices": [{"finish_reason": "stop", "message": message}]}
        if usage:
            body["usage"] = {"prompt_tokens": 10, "completion_tokens": 20}
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    return requests


def test_native_calls_are_structured_and_reasoning_is_not_persisted(provider_env, monkeypatch):
    message = {
        "content": None,
        "reasoning_content": "private chain must not be stored",
        "tool_calls": [
            {
                "id": "provider-call",
                "type": "function",
                "function": {"name": "read_evidence", "arguments": '{"evidence_id":"id"}'},
            }
        ],
    }
    mock_transport(monkeypatch, message)
    provider = InvestigationProvider("native")
    decision = provider.decide_wire(provider.prepare({}, {"read_evidence": {"type": "object"}}, [], 600))
    assert decision.tool == "read_evidence" and decision.arguments == {"evidence_id": "id"}
    assert provider.last_receipt["provider_call_id"] == "provider-call"
    assert "private chain" not in json.dumps(provider.last_receipt)
    assert "fixture-private-key" not in json.dumps(provider.last_receipt)


def test_parallel_native_calls_are_not_partially_executed(provider_env, monkeypatch):
    call = {"id": "call", "type": "function", "function": {"name": "run_tests", "arguments": "{}"}}
    mock_transport(monkeypatch, {"tool_calls": [call, call]})
    provider = InvestigationProvider("native")
    with pytest.raises(RepoScopeError, match="Exactly one"):
        provider.decide_wire(provider.prepare({}, {}, [], 600))
    assert provider.last_receipt["diagnostic"]["tool_call_count"] == 2
    assert "decision" not in provider.last_receipt


def test_json_final_answer_has_no_ambiguous_outer_summary(provider_env, monkeypatch):
    answer = {
        "summary": "Unknown due to missing evidence",
        "unknowns": ["No source evidence"],
        "completeness": "inconclusive",
    }
    observed = mock_transport(monkeypatch, {"content": json.dumps(answer)})
    provider = InvestigationProvider("json")
    wire = provider.prepare({}, {"finish": AgentAnswer.model_json_schema()}, [], 600)
    decision = provider.decide_wire(wire)
    assert decision.tool == "finish" and decision.arguments == answer
    assert "_response_kind" not in observed[0]


def test_json_action_narration_is_optional_but_tool_identity_is_not(provider_env, monkeypatch):
    mock_transport(monkeypatch, {"content": '{"tool":"read_evidence","arguments":{"evidence_id":"id"}}'})
    provider = InvestigationProvider("json")
    assert provider.decide_wire(provider.prepare({}, {}, [], 600)).summary == "Selected read_evidence"
    mock_transport(monkeypatch, {"content": '{"arguments":{}}'})
    with pytest.raises(RepoScopeError, match="structured"):
        InvestigationProvider("json").decide_wire(wire_request({}, {}, [], "json", 600))


def test_missing_usage_is_not_zero_cost(provider_env, monkeypatch):
    mock_transport(monkeypatch, {"content": '{"tool":"finish","arguments":{}}'}, usage=False)
    provider = InvestigationProvider("json")
    provider.decide_wire(provider.prepare({}, {}, [], 600))
    assert provider.last_receipt["usage"] is None
    result = estimate_cost(
        {"unknown_usage": 1},
        "fixture-model",
        {"currency": "USD", "models": {"fixture-model": {"input_per_million": 1, "output_per_million": 2}}},
    )
    assert result["amount"] is None


def test_price_configuration_and_export_failure_do_not_echo_secrets(monkeypatch):
    assert estimate_cost({}, "none", None)["amount"] is None
    with pytest.raises(RepoScopeError):
        estimate_cost({}, "m", {"currency": "USD", "models": {"m": {"input_per_million": -1}}})
    original = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(
            transport=httpx.MockTransport(lambda request: httpx.Response(401, text="a-secret")), **kwargs
        ),
    )
    result = export_otlp({"resourceSpans": []}, "https://collector.example/v1/traces", {"Authorization": "a-secret"})
    assert result["status"] == "export_failed" and result["report_unchanged"]
    assert "a-secret" not in json.dumps(result)


def test_pinned_tokenizer_identity_and_byte_fallback(tmp_path, monkeypatch):
    tokenizers = pytest.importorskip("tokenizers")
    monkeypatch.delenv("REPOSCOPE_LLM_TOKENIZER_CONFIG", raising=False)
    wire = wire_request({"question": "hello hello hello"}, {}, [], "json", 600)
    assert TokenBudget("fixture-model").bound(wire) == conservative_tokens(wire)
    tokenizer = tokenizers.Tokenizer(tokenizers.models.WordLevel({"[UNK]": 0, "hello": 1}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = tokenizers.pre_tokenizers.Whitespace()
    path = tmp_path / "tokenizer.json"
    tokenizer.save(str(path))
    manifest = tmp_path / "tokenizer-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "model": "fixture-model",
                "revision": "test-v1",
                "tokenizer_file": "tokenizer.json",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    )
    monkeypatch.setenv("REPOSCOPE_LLM_TOKENIZER_CONFIG", str(manifest))
    counter = TokenBudget("fixture-model")
    assert counter.bound(wire) < conservative_tokens(wire)
    with pytest.raises(RepoScopeError):
        TokenBudget("different-model")
    path.write_text("changed")
    with pytest.raises(RepoScopeError):
        TokenBudget("fixture-model")
