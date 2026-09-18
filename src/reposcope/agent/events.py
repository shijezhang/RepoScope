"""Metadata-only OTLP export and explicit, versioned cost estimates.

Export is user-invoked and opt-in. No prompts, source text, tool arguments or credentials
are included; local journal records remain the authoritative replay source.
"""

import json
from urllib.parse import urlsplit

import httpx

from reposcope.agent.state import AgentJournal
from reposcope.config import RepoScopeError
from reposcope.models import digest


def estimate_cost(usage, model, prices):
    if prices is not None and (not isinstance(prices, dict) or not isinstance(prices.get("models"), dict)):
        raise RepoScopeError("invalid_price_configuration", "Model prices must be a JSON object")
    if not prices or model not in prices.get("models", {}):
        return {"amount": None, "currency": None, "reason": "price_not_configured"}
    rate = prices["models"][model]
    if not isinstance(rate, dict):
        raise RepoScopeError("invalid_price_configuration", "Each model price must be an object")
    currency = prices.get("currency")
    if not isinstance(currency, str) or len(currency) != 3:
        raise RepoScopeError("invalid_price_configuration", "Price currency must be a three-letter code")
    for key in ("input_per_million", "output_per_million"):
        value = rate.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value < 1000000:
            raise RepoScopeError(
                "invalid_price_configuration", "Model token prices must be finite non-negative numbers"
            )
    if usage.get("unknown_usage", 0):
        return {"amount": None, "currency": currency, "price_hash": digest(prices), "reason": "token_usage_unknown"}
    return {
        "amount": (
            usage["input_tokens"] * rate["input_per_million"] + usage["output_tokens"] * rate["output_per_million"]
        )
        / 1000000,
        "currency": currency,
        "price_hash": digest(prices),
        "reason": "configured_estimate",
        "scope": "LLM tokens only; excludes infrastructure; uses uncached rates unless explicitly configured otherwise",
    }


def attributes(values):
    result = []
    for key, value in values.items():
        if value is None:
            continue
        kind = (
            "boolValue"
            if isinstance(value, bool)
            else "intValue"
            if isinstance(value, int)
            else "doubleValue"
            if isinstance(value, float)
            else "stringValue"
        )
        result.append({"key": key, "value": {kind: str(value) if kind in {"intValue", "stringValue"} else value}})
    return result


def otlp_document(store, run_id):
    job = store.job(run_id)
    journal = AgentJournal(store)
    state = journal.load(run_id)
    if state is None:
        raise RepoScopeError("not_found", "No investigation trace exists")
    trace_id, root_span = digest(["trace", run_id])[:32], digest(["root", run_id])[:16]
    spans = [
        {
            "traceId": trace_id,
            "spanId": root_span,
            "name": "reposcope.investigation",
            "kind": 1,
            "startTimeUnixNano": str(int(job["created"] * 1000000000)),
            "endTimeUnixNano": str(int(job["updated"] * 1000000000)),
            "attributes": attributes(
                {
                    "reposcope.run_id": run_id,
                    "reposcope.phase": state["phase"],
                    "reposcope.manifest_hash": digest(state["manifest"]),
                    "gen_ai.request.model": state["manifest"]["model"],
                }
            ),
        }
    ]
    for action in journal.actions(run_id):
        receipt = action.get("result") or {}
        usage = receipt.get("usage") or {}
        spans.append(
            {
                "traceId": trace_id,
                "spanId": digest(action["action_id"])[:16],
                "parentSpanId": root_span,
                "name": "reposcope." + action["kind"],
                "kind": 1,
                "startTimeUnixNano": str(int(action["created"] * 1000000000)),
                "endTimeUnixNano": str(int(action["updated"] * 1000000000)),
                "attributes": attributes(
                    {
                        "reposcope.action_id": action["action_id"],
                        "reposcope.status": action["status"],
                        "reposcope.tool": action["request"].get("tool"),
                        "reposcope.error_code": receipt.get("error_code"),
                        "gen_ai.usage.input_tokens": usage.get("prompt_tokens"),
                        "gen_ai.usage.output_tokens": usage.get("completion_tokens"),
                        "reposcope.charged_tokens": action["charged_tokens"],
                    }
                ),
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": attributes({"service.name": "reposcope"})},
                "scopeSpans": [{"scope": {"name": "reposcope.agent", "version": "1"}, "spans": spans}],
            }
        ]
    }


def export_otlp(document, endpoint, headers=None):
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RepoScopeError("invalid_export_endpoint", "Use an HTTP(S) OTLP endpoint without embedded credentials")
    try:
        with httpx.Client(timeout=5) as client:
            response = client.post(endpoint, json=document, headers=headers or {})
            response.raise_for_status()
        return {
            "status": "exported",
            "spans": sum(
                len(scope["spans"]) for resource in document["resourceSpans"] for scope in resource["scopeSpans"]
            ),
        }
    except httpx.HTTPError as exc:
        # Deliberately do not stringify request/response objects (headers may contain credentials).
        return {"status": "export_failed", "error_type": type(exc).__name__, "report_unchanged": True}


def configured_prices(store):
    path = store.settings.home / "model-prices.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise RepoScopeError("invalid_price_configuration", "Cannot read configured model prices") from exc
