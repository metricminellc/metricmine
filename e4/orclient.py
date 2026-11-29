"""The OpenRouter client: the standard library, one attempt per call.

Every shape here but one was read from OpenRouter's documentation on
November 28, 2026 (the key, Section 11) and is mirrored by the stand-in
server under e4/stub/. The one was met live: a limit source the
documentation does not name, with the message "Provider returned error".
This module performs exactly one HTTP attempt and classifies
what came back; the retry policy, the offline wait, and the journal live
in e4/calls.py. It never prints, never logs a header, and never puts the
API key anywhere but the Authorization header of the request it sends.

TLS trust is the project's own (metricmine.tls.ssl_context, F-58): a
python.org framework CPython on macOS verifies with certifi added to the
machine's trust.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import time
from urllib.parse import urlsplit

from e4 import config
from e4.journal import scrub

# What a failed attempt is, for the retry policy.
OFFLINE = "offline"  # no HTTP answer: DNS, connect, TLS, reset before a status
TIMEOUT = "timeout"  # the request left and no complete answer came in time
RETRYABLE = "retryable"  # the platform or the provider said try again
AUTH = "auth"  # the key was refused
CREDIT = "credit"  # the key's limit or the account's balance is spent (never a provider's own pool)
UNAVAILABLE = "arm_unavailable"  # the model or its pinned endpoints are gone
DATA_POLICY = "data_policy"  # the account's privacy settings exclude the endpoint
CONTEXT = "context"  # the conversation outgrew the model's context: a result
OUTPUT_CAP = "output_cap"  # the provider ended the call at the output limit and said so as an error: a result
REFUSED = "refused"  # a refusal or a content filter, reported as an error: a result
INVALID = "invalid"  # the request was refused as malformed: not retryable

_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524, 529}
_BODY_LIMIT = 8 * 1024 * 1024


class ORError(Exception):
    """One failed attempt, classified."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        http: int | None = None,
        error_type: str | None = None,
        limit_source: str | None = None,
        retry_after: float | None = None,
        detail: str | None = None,
        usage: dict | None = None,
    ) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = scrub(message, 400)
        self.http = http
        self.error_type = error_type
        self.limit_source = limit_source
        self.retry_after = retry_after
        self.detail = detail
        self.usage = usage

    def as_row(self) -> dict:
        row = {"class": self.kind, "message": self.message}
        for name in ("http", "error_type", "limit_source", "retry_after", "detail"):
            value = getattr(self, name)
            if value is not None:
                row[name] = value
        if self.usage:
            row["usage"] = self.usage
        return row


def _retry_after(headers) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def classify(http: int, error: dict | None, retry_after: float | None = None, accepted: bool = False) -> ORError:
    """An HTTP status and OpenRouter's error object, as one classified error.

    The same function reads an error object that arrived inside a 200 (a
    body with only `error`, or a stream's error chunk): there `http` is the
    object's own numeric code when it has one, and `accepted` is true,
    because OpenRouter had already taken the key and the credit when it
    answered 200.
    """
    error = error if isinstance(error, dict) else {}
    meta = error.get("metadata") if isinstance(error.get("metadata"), dict) else {}
    message = str(error.get("message") or f"HTTP {http}")
    error_type = meta.get("error_type") or error.get("error_type")
    limit_source = meta.get("limit_source")
    lowered = message.lower()
    common = dict(http=http, error_type=error_type, limit_source=limit_source, retry_after=retry_after)

    # A provider's own error comes through with the provider's marks: its name, its own code,
    # or its raw text in the metadata, as documented, or the message the live refusal carried,
    # "Provider returned error". Its status is then the provider's, not a statement about this
    # account or this key. An error object inside a 200 is read the same way unless it names
    # one of OpenRouter's own sources. A refusal whose body could not be read says nothing
    # either way: the key's own state is read from GET /api/v1/key, where a refusal halts.
    marked = bool(meta.get("provider_name") or meta.get("provider_code") or meta.get("raw")) or lowered.startswith("provider returned error")
    from_provider = accepted or marked
    unreadable = not error or bool(error.get("not_json"))
    own_source = bool(limit_source) and str(limit_source).lower().startswith("openrouter")
    if http == 401:
        if from_provider or unreadable:
            return ORError(RETRYABLE, message, detail="provider_auth" if from_provider else "unreadable_refusal", **common)
        return ORError(AUTH, message, **common)
    if http == 402 or limit_source:
        # Whose limit it is decides what it means. OpenRouter documents three sources for a 402,
        # all the account's own. A source that is not OpenRouter's, such as the undocumented
        # `upstream_provider_shared_pool` the first live preflight met, is read as the
        # provider's under any status but 401, which the marks above decide: that endpoint did
        # not serve, and the account's credit is not what was refused. A 402 that names no
        # source but carries a provider's marks is read the same way.
        if limit_source == "openrouter_in_flight_budget":
            return ORError(RETRYABLE, message, detail="in_flight_budget", **common)
        if (limit_source and not own_source) or (not limit_source and from_provider):
            return ORError(RETRYABLE, message, detail="provider_limit", **common)
        if not limit_source and unreadable:
            return ORError(RETRYABLE, message, detail="unreadable_refusal", **common)
        return ORError(CREDIT, message, **common)
    if "data policy" in lowered or "privacy" in lowered and "endpoint" in lowered:
        return ORError(DATA_POLICY, message, **common)
    if http == 404 or (http not in _RETRY_STATUS and ("no endpoints found" in lowered or "no allowed providers" in lowered)):
        return ORError(UNAVAILABLE, message, **common)
    if error_type in ("context_length_exceeded", "string_too_long") or "context length" in lowered or "maximum context" in lowered:
        return ORError(CONTEXT, message, **common)
    if error_type == "token_limit_exceeded":  # a token budget OpenRouter enforces, such as a credit-based cap
        return ORError(CREDIT, message, **common)
    if error_type == "max_tokens_exceeded":
        return ORError(OUTPUT_CAP, message, **common)
    if error_type in ("refusal", "content_policy_violation"):
        return ORError(REFUSED, message, **common)
    if http in _RETRY_STATUS or error_type in (
        "rate_limit_exceeded",
        "provider_overloaded",
        "provider_unavailable",
        "timeout",
        "server",
        "unmapped",
    ):
        return ORError(RETRYABLE, message, **common)
    if http == 403:
        return ORError(INVALID, message, detail="forbidden", **common)
    if 400 <= http < 500:
        return ORError(INVALID, message, **common)
    return ORError(RETRYABLE, message, **common)


def _connection(url: str, read_timeout: float) -> tuple[http.client.HTTPConnection, str]:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme == "https":
        from metricmine.tls import ssl_context

        conn = http.client.HTTPSConnection(
            host, parts.port or 443, timeout=config.deadline(config.CONNECT_TIMEOUT_S), context=ssl_context()
        )
    else:
        conn = http.client.HTTPConnection(host, parts.port or 80, timeout=config.deadline(config.CONNECT_TIMEOUT_S))
    try:
        conn.connect()
    except (OSError, ssl.SSLError) as exc:
        conn.close()
        raise ORError(OFFLINE, f"connect failed: {type(exc).__name__}", detail="connect") from None
    conn.sock.settimeout(max(read_timeout, 0.05))
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    return conn, path


def _headers(api_key: str, call_id: str | None, body: bool) -> dict:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "metricmine-e4/1",
        "X-OpenRouter-Metadata": "enabled",
    }
    if body:
        headers["Content-Type"] = "application/json"
    if call_id and not config.is_production():
        headers["X-E4-Call-Id"] = call_id  # the stand-in's own log; never sent to production
    return headers


def _read_all(resp, deadline: float) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        if time.monotonic() > deadline:
            raise ORError(TIMEOUT, "the call's time bound passed while reading the answer", detail="deadline")
        chunk = resp.read1(65536)
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if size > _BODY_LIMIT:
            raise ORError(INVALID, "the answer is larger than the body limit", detail="body_limit")
    return b"".join(chunks)


def _error_body(resp, deadline: float) -> dict | None:
    try:
        raw = _read_all(resp, deadline)
    except (ORError, OSError, http.client.HTTPException):
        return None  # the status alone classifies an error whose body was cut
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {"message": f"HTTP {resp.status} with a non-JSON body", "not_json": True}
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
        return parsed["error"]
    if isinstance(parsed, dict) and "message" in parsed:
        return parsed
    return {"message": f"HTTP {resp.status}"}


def _code(error: dict, fallback: int) -> int:
    code = error.get("code")
    return code if isinstance(code, int) and 400 <= code <= 599 else fallback


def get_json(path: str, api_key: str, timeout: float = 30.0) -> dict:
    """One GET against the API (the key's status, a model's endpoints)."""
    url = config.base_url() + path
    deadline = time.monotonic() + config.deadline(timeout)
    conn, req_path = _connection(url, config.deadline(timeout))
    try:
        try:
            conn.request("GET", req_path, headers=_headers(api_key, None, False))
            resp = conn.getresponse()
            if resp.status != 200:
                raise classify(resp.status, _error_body(resp, deadline), _retry_after(resp.headers))
            raw = _read_all(resp, deadline)
        except ORError:
            raise
        except (socket.timeout, TimeoutError):
            raise ORError(TIMEOUT, "no complete answer in time", detail="read") from None
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            raise ORError(OFFLINE, f"transport failed: {type(exc).__name__}", detail="transport") from None
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ORError(RETRYABLE, "the answer was not JSON", http=200, detail="not_json") from None
        if not isinstance(parsed, dict):
            raise ORError(RETRYABLE, "the answer was not a JSON object", http=200, detail="not_object")
        return parsed
    finally:
        conn.close()


def text_of(content) -> str:
    """A message's content as text. A provider may send a string, null, or a
    list of content parts; the text parts are joined and nothing else is read."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type", "text") == "text")
    return ""


def _normalize(body: dict, elapsed: float) -> dict:
    """A complete chat completion as the harness records it, or an error."""
    if isinstance(body.get("error"), dict):
        raise classify(_code(body["error"], 502), body["error"], accepted=True)
    choices = body.get("choices") or []
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
    if not choices:
        raise ORError(RETRYABLE, "the answer carried no choice", http=200, detail="empty_choice", usage=usage)
    choice = choices[0]
    if isinstance(choice.get("error"), dict):
        raise classify(_code(choice["error"], 502), choice["error"], accepted=True)
    message = choice.get("message") or {}
    finish = choice.get("finish_reason")
    if finish == "error":
        raise ORError(RETRYABLE, "the choice finished on an error", http=200, detail="finish_error", usage=usage)
    if not isinstance(message, dict):
        raise ORError(RETRYABLE, "the choice carried no message", http=200, detail="empty_choice", usage=usage)
    content = text_of(message.get("content"))
    tool_calls = message.get("tool_calls") or []
    completion_tokens = (usage or {}).get("completion_tokens") or 0
    if not content and not tool_calls and completion_tokens == 0:
        # No content and no billed output: a cold start or a dropped answer, not a model's reply.
        raise ORError(RETRYABLE, "the answer was empty with no output tokens", http=200, detail="empty_completion", usage=usage)
    cost = (usage or {}).get("cost")
    return {
        "http": 200,
        "id": body.get("id"),
        "model": body.get("model"),
        "provider": body.get("provider"),
        "finish_reason": finish,
        "native_finish_reason": choice.get("native_finish_reason"),
        "message": message,
        "usage": usage,
        "cost": float(cost) if isinstance(cost, (int, float)) else None,
        "metadata": body.get("openrouter_metadata"),
        "elapsed_s": round(elapsed, 3),
    }


def _merge_tool_delta(acc: list[dict], deltas: list[dict]) -> None:
    for d in deltas or []:
        index = d.get("index", len(acc) if d.get("id") else max(len(acc) - 1, 0))
        while len(acc) <= index:
            acc.append({"id": None, "type": "function", "function": {"name": "", "arguments": ""}})
        slot = acc[index]
        if d.get("id"):
            slot["id"] = d["id"]
        fn = d.get("function") or {}
        if fn.get("name"):
            slot["function"]["name"] += fn["name"]
        if fn.get("arguments"):
            slot["function"]["arguments"] += fn["arguments"]


def _read_stream(resp, deadline: float) -> dict:
    """Assemble a Server-Sent Events stream into one completion body."""
    body: dict = {}
    content: list[str] = []
    reasoning: list[str] = []
    tool_calls: list[dict] = []
    finish = native = None
    done = False
    while True:
        if time.monotonic() > deadline:
            raise ORError(TIMEOUT, "the call's time bound passed mid-stream", detail="deadline")
        line = resp.readline()
        if not line:
            break
        text = line.decode("utf-8", "replace").strip()
        if not text or text.startswith(":"):
            continue  # a blank separator or a comment such as ": OPENROUTER PROCESSING"
        if not text.startswith("data:"):
            continue
        data = text[5:].strip()
        if data == "[DONE]":
            done = True
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            raise ORError(RETRYABLE, "a stream event was not JSON", http=200, detail="bad_event") from None
        for key in ("id", "model", "provider", "openrouter_metadata"):
            if chunk.get(key) is not None:
                body[key] = chunk[key]
        if isinstance(chunk.get("usage"), dict):
            body["usage"] = chunk["usage"]
        if isinstance(chunk.get("error"), dict):
            err = classify(_code(chunk["error"], 502), chunk["error"], accepted=True)
            err.usage = body.get("usage")
            raise err
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                content.append(delta["content"])
            if delta.get("reasoning"):
                reasoning.append(delta["reasoning"])
            _merge_tool_delta(tool_calls, delta.get("tool_calls"))
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
            if choice.get("native_finish_reason"):
                native = choice["native_finish_reason"]
    if not done and finish is None:
        raise ORError(RETRYABLE, "the stream ended before it finished", http=200, detail="stream_cut", usage=body.get("usage"))
    message: dict = {"role": "assistant", "content": "".join(content) or None}
    if reasoning:
        message["reasoning"] = "".join(reasoning)
    if tool_calls:
        message["tool_calls"] = tool_calls
    body["choices"] = [{"message": message, "finish_reason": finish, "native_finish_reason": native}]
    return body


def chat(body: dict, *, api_key: str, call_id: str, stream: bool, deadline_s: float, idle_s: float | None = None) -> dict:
    """One chat completion attempt. Returns the normalized answer or raises ORError."""
    url = config.base_url() + "/chat/completions"
    payload = json.dumps({**body, "stream": bool(stream)}, ensure_ascii=False).encode("utf-8", "backslashreplace")
    started = time.monotonic()
    budget = config.deadline(deadline_s)
    deadline = started + budget
    read_timeout = config.deadline(idle_s) if (stream and idle_s) else budget
    conn, path = _connection(url, read_timeout)
    sent = False
    try:
        try:
            conn.request("POST", path, body=payload, headers=_headers(api_key, call_id, True))
            sent = True
            resp = conn.getresponse()
            if resp.status != 200:
                raise classify(resp.status, _error_body(resp, deadline), _retry_after(resp.headers))
            if stream:
                parsed = _read_stream(resp, deadline)
            else:
                raw = _read_all(resp, deadline)
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except ValueError:
                    raise ORError(RETRYABLE, "the answer was not JSON", http=200, detail="not_json") from None
                if not isinstance(parsed, dict):
                    raise ORError(RETRYABLE, "the answer was not a JSON object", http=200, detail="not_object")
        except ORError:
            raise
        except (socket.timeout, TimeoutError):
            raise ORError(TIMEOUT, "no complete answer in time", detail="read" if sent else "send") from None
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            kind = TIMEOUT if sent else OFFLINE
            raise ORError(kind, f"transport failed: {type(exc).__name__}", detail="reset" if sent else "send") from None
        return _normalize(parsed, time.monotonic() - started)
    finally:
        conn.close()


def echo_message(message: dict) -> dict:
    """The assistant message as it is sent back on the next turn: what the
    documentation says to return, and nothing a provider did not send."""
    out: dict = {"role": "assistant", "content": message.get("content")}
    if message.get("tool_calls"):
        out["tool_calls"] = message["tool_calls"]
    # The documentation gives two ways to return reasoning: the structured details, unmodified,
    # or the plain text. The details carry what a provider signs, so they go back when present,
    # and the plain text only when there are none. Never both.
    if message.get("reasoning_details"):
        out["reasoning_details"] = message["reasoning_details"]
    elif message.get("reasoning"):
        out["reasoning"] = message["reasoning"]
    return out


def provider_block(arm_cfg: dict) -> dict:
    """The arm's routing pin: its endpoints in order, no fallback, every
    parameter required, and the precision where the arm names one."""
    block = {"order": list(arm_cfg["order"]), "allow_fallbacks": False, "require_parameters": True}
    if arm_cfg.get("quantizations"):
        block["quantizations"] = list(arm_cfg["quantizations"])
    return block


def brief_metadata(metadata) -> dict | None:
    """The router's metadata as the ledger keeps it: which endpoints were open to the request and
    which answered. Nothing else the router may send is recorded on a public branch."""
    if not isinstance(metadata, dict):
        return None
    endpoints = metadata.get("endpoints") if isinstance(metadata.get("endpoints"), dict) else {}
    available = [
        {k: e.get(k) for k in ("provider", "model", "selected")}
        for e in (endpoints.get("available") or [])
        if isinstance(e, dict)
    ]
    out = {k: metadata.get(k) for k in ("requested", "strategy", "attempt") if isinstance(metadata.get(k), (str, int))}
    out["endpoints"] = {"total": endpoints.get("total") if isinstance(endpoints.get("total"), int) else None, "available": available}
    return out


def served(result: dict) -> dict:
    """Who answered: the provider and model the answer names."""
    meta = result.get("metadata") if isinstance(result.get("metadata"), dict) else {}
    selected = [e for e in ((meta.get("endpoints") or {}).get("available") or []) if e.get("selected")]
    return {
        "provider": result.get("provider") or (selected[0].get("provider") if selected else None),
        "model": result.get("model") or (selected[0].get("model") if selected else None),
        "attempt": meta.get("attempt"),
    }
