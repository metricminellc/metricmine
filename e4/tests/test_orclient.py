"""The client against the stand-in: every documented shape, every fault."""

from __future__ import annotations

import pytest

from e4 import config, orclient

BODY = {
    "model": "qwen/qwen3.8-27b",
    "messages": [{"role": "user", "content": "hello"}],
    "tools": [{"type": "function", "function": {"name": "list_fact_categories", "description": "d", "parameters": {"type": "object", "properties": {}}}}],
    "provider": {"order": ["parasail/fp8"]},
}


def chat(stream: bool = False, body: dict | None = None):
    return orclient.chat(body or BODY, api_key="k", call_id="t/c01/t1", stream=stream, deadline_s=600, idle_s=300)


@pytest.mark.parametrize("stream", [False, True])
def test_a_complete_answer_is_normalized(stand_in, stream):
    stand_in()
    res = chat(stream)
    assert res["http"] == 200 and res["finish_reason"] == "tool_calls"
    call = res["message"]["tool_calls"][0]
    assert call["function"]["name"] == "list_fact_categories" and call["function"]["arguments"] == "{}"
    assert res["provider"] == "Parasail" and res["model"] == "qwen/qwen3.8-27b-20260814"
    assert res["usage"]["prompt_tokens"] > 0 and res["cost"] > 0
    assert orclient.served(res)["provider"] == "Parasail"


@pytest.mark.parametrize(
    "fault,kind,detail",
    [
        ("429", orclient.RETRYABLE, None),
        ("500", orclient.RETRYABLE, None),
        ("502", orclient.RETRYABLE, None),
        ("503", orclient.RETRYABLE, None),
        ("524", orclient.RETRYABLE, None),
        ("529", orclient.RETRYABLE, None),
        ("html_502", orclient.RETRYABLE, None),
        ("error_200", orclient.RETRYABLE, None),
        ("empty_choices", orclient.RETRYABLE, "empty_choice"),
        ("empty_completion", orclient.RETRYABLE, "empty_completion"),
        ("bad_json", orclient.RETRYABLE, "not_json"),
        ("reset", orclient.TIMEOUT, "reset"),
        ("401", orclient.AUTH, None),
        ("402_key", orclient.CREDIT, None),
        ("402_credits", orclient.CREDIT, None),
        ("402_inflight", orclient.RETRYABLE, "in_flight_budget"),
        ("402_upstream", orclient.RETRYABLE, "provider_limit"),
        ("402_provider_bare", orclient.RETRYABLE, "provider_limit"),
        ("401_provider", orclient.RETRYABLE, "provider_auth"),
        ("400_invalid", orclient.INVALID, None),
        ("400_context", orclient.CONTEXT, None),
    ],
)
def test_each_fault_is_classified(stand_in, fault, kind, detail):
    stand_in({"script": {"*#1": fault}})
    with pytest.raises(orclient.ORError) as caught:
        chat(False)
    assert caught.value.kind == kind
    if detail:
        assert caught.value.detail == detail


@pytest.mark.parametrize("fault,detail", [("stream_error", None), ("stream_cut", "stream_cut"), ("empty_choices", "empty_choice")])
def test_stream_faults_are_retryable(stand_in, fault, detail, recorded_proposals):
    stand_in({"script": {"*#1": fault}, "proposals": recorded_proposals})
    body = {**BODY, "messages": [{"role": "user", "content": "x" * 3000}]}
    body.pop("tools")
    with pytest.raises(orclient.ORError) as caught:
        chat(True, {**body, "_part": "B", "response_format": {"type": "json_schema", "json_schema": {"name": "p", "schema": {}}}})
    assert caught.value.kind == orclient.RETRYABLE


def test_a_stream_is_assembled_whole(stand_in):
    stand_in()
    body = {**BODY, "response_format": {"type": "json_schema", "json_schema": {"name": "p", "schema": {}}}}
    res = chat(True, body)
    assert res["message"]["content"] == '{"ok": true, "n": 1}' and res["finish_reason"] == "stop"
    assert res["usage"]["completion_tokens"] > 0 and res["metadata"]["endpoints"]["available"][0]["selected"] is True


def test_retry_after_is_read(stand_in):
    stand_in({"script": {"*#1": "429"}, "retry_after": 7})
    with pytest.raises(orclient.ORError) as caught:
        chat()
    assert caught.value.retry_after == 7.0 and caught.value.error_type == "rate_limit_exceeded"


def test_a_missing_cost_or_usage_is_not_an_error(stand_in):
    stand_in({"script": {"*#1": "no_cost", "*#2": "no_usage"}})
    first, second = chat(), chat()
    assert first["cost"] is None and first["usage"]["prompt_tokens"] > 0
    assert second["usage"] is None and second["cost"] is None


def test_a_timeout_is_a_timeout(stand_in, monkeypatch):
    stand_in({"script": {"*#1": "timeout"}, "timeout_sleep": 3.0})
    monkeypatch.setenv("E4_TEST_DEADLINE_S", "1.0")
    with pytest.raises(orclient.ORError) as caught:
        chat()
    assert caught.value.kind == orclient.TIMEOUT


def test_no_server_is_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("E4_BASE_URL", "http://127.0.0.1:9/api/v1")
    monkeypatch.setenv("E4_LEDGER_DIR", str(tmp_path))
    with pytest.raises(orclient.ORError) as caught:
        chat()
    assert caught.value.kind == orclient.OFFLINE


def test_the_key_and_the_listing(stand_in):
    stand_in({"key_usage": 1.25})
    key = orclient.get_json("/key", "k")["data"]
    assert key["limit"] == 100.0 and key["usage"] == 1.25 and key["limit_remaining"] == 98.75
    listing = orclient.get_json("/models/qwen/qwen3.8-27b/endpoints", "k")["data"]["endpoints"]
    assert {e["tag"] for e in listing} == {"parasail/fp8", "coreweave/fp8", "darkbloom/fp4"}
    with pytest.raises(orclient.ORError) as caught:
        orclient.get_json("/models/nobody/nothing/endpoints", "k")
    assert caught.value.kind == orclient.UNAVAILABLE


def test_classify_reads_what_the_documentation_names():
    c = orclient.classify
    assert c(404, {"message": "No endpoints found matching your data policy"}).kind == orclient.DATA_POLICY
    assert c(404, {"message": "No endpoints found for x"}).kind == orclient.UNAVAILABLE
    assert c(403, {"message": "limit", "metadata": {"limit_source": "openrouter_key_limit"}}).kind == orclient.CREDIT
    assert c(403, {"message": "Request blocked"}).kind == orclient.INVALID
    assert c(400, {"message": "x", "metadata": {"error_type": "context_length_exceeded"}}).kind == orclient.CONTEXT
    assert c(422, {"message": "x"}).kind == orclient.INVALID
    assert c(502, {"message": "x"}).kind == orclient.RETRYABLE
    typed = lambda status, error_type: c(status, {"message": "m", "metadata": {"error_type": error_type}}).kind  # noqa: E731
    assert typed(400, "max_tokens_exceeded") == orclient.OUTPUT_CAP and typed(403, "refusal") == orclient.REFUSED
    assert typed(403, "content_policy_violation") == orclient.REFUSED and typed(400, "token_limit_exceeded") == orclient.CREDIT
    assert typed(400, "string_too_long") == orclient.CONTEXT and typed(400, "invalid_prompt") == orclient.INVALID
    assert typed(403, "permission_denied") == orclient.INVALID and typed(503, "provider_overloaded") == orclient.RETRYABLE
    assert c(503, {"message": "There is no available model provider that meets your routing requirements."}).kind == orclient.RETRYABLE


def test_the_routing_pin_and_the_echo():
    arm = config.arm("qwen3.8-27b-fp4")
    assert orclient.provider_block(arm) == {"order": ["darkbloom/fp4"], "allow_fallbacks": False, "require_parameters": True, "quantizations": ["fp4"]}
    assert "quantizations" not in orclient.provider_block(config.arm("sonnet-5.5"))
    message = {"role": "assistant", "content": None, "tool_calls": [{"id": "a"}], "reasoning": "r", "reasoning_details": [{"type": "reasoning.text"}], "refusal": None}
    assert orclient.echo_message(message) == {"role": "assistant", "content": None, "tool_calls": [{"id": "a"}], "reasoning_details": [{"type": "reasoning.text"}]}
    plain = {"role": "assistant", "content": "x", "reasoning": "r", "reasoning_details": None}
    assert orclient.echo_message(plain) == {"role": "assistant", "content": "x", "reasoning": "r"}  # the details when there are any, else the text, never both
    assert orclient.echo_message({"content": "x"}) == {"role": "assistant", "content": "x"}


def test_content_is_read_as_text_whatever_shape_a_provider_sends():
    assert orclient.text_of("plain") == "plain" and orclient.text_of(None) == "" and orclient.text_of(42) == ""
    parts = [{"type": "text", "text": "one "}, {"type": "image_url", "image_url": {"url": "x"}}, {"text": "two"}, "stray"]
    assert orclient.text_of(parts) == "one two"
    body = {"choices": [{"message": {"role": "assistant", "content": parts}, "finish_reason": "stop"}], "usage": {"completion_tokens": 3}}
    assert orclient._normalize(body, 0.1)["message"]["content"] == parts  # the message is kept as it was sent
    empty = {"choices": [{"message": {"role": "assistant", "content": []}, "finish_reason": "stop"}], "usage": {"completion_tokens": 0}}
    with pytest.raises(orclient.ORError) as caught:
        orclient._normalize(empty, 0.1)
    assert caught.value.detail == "empty_completion"
    with pytest.raises(orclient.ORError) as caught:
        orclient._normalize({"choices": [{"message": None, "finish_reason": "stop"}]}, 0.1)
    assert caught.value.detail == "empty_completion"
    with pytest.raises(orclient.ORError) as caught:
        orclient._normalize({"choices": [{"message": "not an object", "finish_reason": "stop"}]}, 0.1)
    assert caught.value.detail == "empty_choice"


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("fault", [None, "429", "error_200", "stream_error", "stream_cut", "empty_choices", "bad_json", "html_502", "no_usage"])
def test_the_wire_form_of_the_real_api_reads_the_same(stand_in, stream, fault):
    """HTTP/1.1 with chunked transfer encoding, as the real API answers: every shape
    reads as it does on the stand-in's plain form."""
    outcomes = []
    for wire in ({}, {"chunked": True}):
        stub = stand_in({"script": {"*#1": fault} if fault else {}, **wire})
        try:
            res = chat(stream)
            outcomes.append(("ok", res["finish_reason"], res["message"].get("tool_calls", [{}])[0].get("function"), bool(res["usage"])))
        except orclient.ORError as err:
            outcomes.append((err.kind, err.detail, err.http))
        assert len(stub.served) == 1
    assert outcomes[0] == outcomes[1], outcomes


def test_the_routers_metadata_is_kept_to_what_the_ledger_needs():
    raw = {"requested": "m", "strategy": "direct", "attempt": 1, "user": "u-123", "trace": {"id": "t"},
           "endpoints": {"total": 2, "available": [{"provider": "P", "model": "m", "selected": True, "account": "x"}, "odd"]}}  # fmt: skip
    kept = orclient.brief_metadata(raw)
    assert kept == {"requested": "m", "strategy": "direct", "attempt": 1, "endpoints": {"total": 2, "available": [{"provider": "P", "model": "m", "selected": True}]}}
    assert orclient.brief_metadata(None) is None and orclient.brief_metadata("x") is None


def test_a_lone_surrogate_a_provider_sent_never_stops_a_row_a_digest_or_a_request(tmp_path):
    from e4.journal import Journal

    odd = "half an emoji \ud83d here"
    journal = Journal(tmp_path / "r01.a1.jsonl")
    journal.append("result", message={"content": odd})
    assert Journal(journal.path).rows[0]["message"]["content"] == odd, "the row reloads identical"
    assert len(config.sha256_text(config.canonical_json({"content": odd}))) == 64


LIVE = {"message": "Provider returned error", "metadata": {"limit_source": "upstream_provider_shared_pool"}}  # as far as the live body is known


@pytest.mark.parametrize(
    "http,error,accepted,kind,detail",
    [
        # the account's own: these halt
        (402, {"message": "Insufficient credits", "metadata": {"limit_source": "openrouter_credits"}}, False, orclient.CREDIT, None),
        (402, {"message": "Key limit", "metadata": {"limit_source": "openrouter_key_limit"}}, False, orclient.CREDIT, None),
        (403, {"message": "Budget", "metadata": {"limit_source": "openrouter_key_limit"}}, False, orclient.CREDIT, None),
        (402, {"message": "New", "metadata": {"limit_source": "openrouter_something_new"}}, False, orclient.CREDIT, None),
        (402, {"message": "Case", "metadata": {"limit_source": "OpenRouter_Credits"}}, False, orclient.CREDIT, None),
        (402, {"message": "Insufficient credits"}, False, orclient.CREDIT, None),
        (402, {"message": "Insufficient credits", "metadata": {"provider_name": None}}, False, orclient.CREDIT, None),
        (402, {"message": "Insufficient credits", "metadata": {"limit_source": "openrouter_credits"}}, True, orclient.CREDIT, None),
        (401, {"message": "No auth credentials found"}, False, orclient.AUTH, None),
        (401, {"message": "User not found", "metadata": {"provider_name": None}}, False, orclient.AUTH, None),
        # the account's own, transient
        (402, {"message": "Budget in flight", "metadata": {"limit_source": "openrouter_in_flight_budget"}}, False, orclient.RETRYABLE, "in_flight_budget"),
        # a provider's own: that endpoint's failure, never a halt
        (402, LIVE, False, orclient.RETRYABLE, "provider_limit"),
        (429, LIVE, False, orclient.RETRYABLE, "provider_limit"),
        (402, {"message": "Payment required", "metadata": {"provider_code": "insufficient_quota"}}, False, orclient.RETRYABLE, "provider_limit"),
        (402, {"message": "Payment required", "metadata": {"provider_name": "A host"}}, False, orclient.RETRYABLE, "provider_limit"),
        (402, {"message": "Payment required", "metadata": {"raw": "quota"}}, False, orclient.RETRYABLE, "provider_limit"),
        (402, {"message": "Provider returned error"}, False, orclient.RETRYABLE, "provider_limit"),
        (401, {"message": "Provider returned error"}, False, orclient.RETRYABLE, "provider_auth"),
        (401, {"message": "Unauthorized", "metadata": {"provider_code": "invalid_api_key"}}, False, orclient.RETRYABLE, "provider_auth"),
        # inside a 200 the key and the credit were already taken
        (401, {"message": "Unauthorized"}, True, orclient.RETRYABLE, "provider_auth"),
        (402, {"message": "Payment required"}, True, orclient.RETRYABLE, "provider_limit"),
        # a refusal whose body could not be read says nothing either way
        (401, None, False, orclient.RETRYABLE, "unreadable_refusal"),
        (402, {"message": "HTTP 402 with a non-JSON body", "not_json": True}, False, orclient.RETRYABLE, "unreadable_refusal"),
    ],
)
def test_whose_refusal_it_is_decides_the_reading(http, error, accepted, kind, detail):
    """The first live preflight halted on a refusal whose limit source is not OpenRouter's. Only
    the account's own limits and a refusal of the key itself halt. Everything a provider says
    about its own money or its own credentials is that endpoint's failure."""
    err = orclient.classify(http, error, accepted=accepted)
    assert (err.kind, err.detail) == (kind, detail), (err.kind, err.detail)
