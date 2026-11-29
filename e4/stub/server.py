"""A stand-in for OpenRouter's API, for the tests and the self-test.

It mirrors the documented shapes the client relies on (the key, Section
11): POST /chat/completions, streamed and not; GET /key; and GET
/models/{author}/{slug}/endpoints. It plays a model with a scripted
persona, and it injects the failures the batch must survive: 429 with
Retry-After, 5xx, a timeout, a reset connection, an error inside a 200, a
cut stream, a missing usage or cost, an empty choice, a model that is
gone, a refused key, a spent limit, a provider that drops the tools, and
an outage that begins at a known request. With `chunked` in the scenario
it answers as the real API does on the wire: HTTP/1.1 with chunked
transfer encoding. With `tls` (a certificate and key) it serves HTTPS.

It is a measuring aid and nothing else: it never runs in a sitting's
batch, which refuses any ledger a stand-in could write into
(e4.config.ledger_dir).
"""

from __future__ import annotations

import hashlib
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from e4 import config

FAULTS = (
    "429", "500", "502", "503", "524", "529", "html_502", "timeout", "reset", "error_200", "stream_error",
    "stream_cut", "no_usage", "no_cost", "empty_choices", "empty_completion", "bad_json",
)  # fmt: skip
CHAOS_FAULTS = ("429", "500", "502", "503", "529", "html_502", "reset", "error_200", "stream_error", "stream_cut", "empty_choices", "empty_completion", "bad_json")  # fmt: skip


PARAMS = ["reasoning", "include_reasoning", "max_tokens", "temperature", "tools", "tool_choice", "response_format", "structured_outputs", "seed"]


def _provider_name(tag: str) -> str:
    host = tag.split("/")[0]
    return {"deepinfra": "DeepInfra", "coreweave": "CoreWeave"}.get(host, host.capitalize())


def endpoint(tag: str, *, quantization: str | None = None, price_in: float = 0.2, price_out: float = 1.0, **over) -> dict:
    """One listed endpoint, in the listing's own shape. Prices are US dollars per million tokens."""
    quant = quantization if quantization is not None else (tag.split("/")[1] if "/" in tag else "unknown")
    base = {
        "provider_name": _provider_name(tag), "tag": tag, "name": f"{_provider_name(tag)} | stand-in", "quantization": quant,
        "context_length": 262144, "max_completion_tokens": 65536,
        "pricing": {"prompt": f"{price_in / 1e6:.12f}", "completion": f"{price_out / 1e6:.12f}"},
        "status": 0, "uptime_last_30m": 100, "supported_parameters": list(PARAMS),
    }  # fmt: skip
    return {**base, **over}


class Stub:
    """One stand-in server. `scenario` is plain data; see the tests."""

    def __init__(self, scenario: dict | None = None) -> None:
        self.scenario = dict(scenario or {})
        self.lock = threading.Lock()
        self.served: list[dict] = []
        self.usage = float(self.scenario.get("key_usage", 0.0))
        self.requests = 0
        self.posts = 0
        self.seen: dict[tuple, int] = {}
        self.down_until = 0.0
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> str:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *_args) -> None:  # the tests read stub.served, not stderr
                return

            def do_GET(self) -> None:
                stub.handle_get(self)

            def do_POST(self) -> None:
                stub.handle_post(self)

        if self.scenario.get("chunked"):
            Handler.protocol_version = "HTTP/1.1"
        self.httpd = ThreadingHTTPServer(("127.0.0.1", int(self.scenario.get("port", 0))), Handler)
        self.httpd.daemon_threads = True
        if self.scenario.get("tls"):
            import ssl

            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(self.scenario["tls"]["cert"], self.scenario["tls"]["key"])
            self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        scheme = "https" if self.scenario.get("tls") else "http"
        return f"{scheme}://127.0.0.1:{self.httpd.server_address[1]}/api/v1"

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def go_down(self, seconds: float) -> None:
        self.down_until = time.monotonic() + seconds

    # ------------------------------------------------------------ plumbing

    def _begin(self, h: BaseHTTPRequestHandler, status: int, content_type: str, length: int | None, headers: dict | None = None) -> bool:
        """Send the status line and headers. Returns whether the body goes out in chunks."""
        chunked = bool(self.scenario.get("chunked"))
        h.send_response(status)
        h.send_header("Content-Type", content_type)
        if chunked:
            h.send_header("Transfer-Encoding", "chunked")
            h.send_header("Connection", "close")
            h.close_connection = True
        elif length is not None:
            h.send_header("Content-Length", str(length))
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.end_headers()
        return chunked

    @staticmethod
    def _put(h: BaseHTTPRequestHandler, data: bytes, chunked: bool, piece: int = 700) -> None:
        if not chunked:
            h.wfile.write(data)
        else:
            for i in range(0, len(data), piece):
                part = data[i : i + piece]
                h.wfile.write(f"{len(part):x}\r\n".encode("ascii") + part + b"\r\n")
        h.wfile.flush()

    @staticmethod
    def _finish(h: BaseHTTPRequestHandler, chunked: bool) -> None:
        if chunked:
            h.wfile.write(b"0\r\n\r\n")
            h.wfile.flush()

    def _raw(self, h: BaseHTTPRequestHandler, status: int, content_type: str, raw: bytes, headers: dict | None = None) -> None:
        chunked = self._begin(h, status, content_type, len(raw), headers)
        self._put(h, raw, chunked)
        self._finish(h, chunked)

    def _json(self, h: BaseHTTPRequestHandler, status: int, body: dict, headers: dict | None = None) -> None:
        self._raw(h, status, "application/json", json.dumps(body).encode("utf-8"), headers)

    def _reset(self, h: BaseHTTPRequestHandler) -> None:
        try:
            h.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        h.close_connection = True

    def _auth_ok(self, h: BaseHTTPRequestHandler) -> bool:
        if time.monotonic() < self.down_until:
            self._reset(h)
            return False
        token = (h.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if self.scenario.get("auth") == "refuse" or not token:
            self._json(h, 401, {"error": {"code": 401, "message": "No auth credentials found", "metadata": {"error_type": "authentication"}}})
            return False
        return True

    # ------------------------------------------------------------ GET

    def handle_get(self, h: BaseHTTPRequestHandler) -> None:
        if not self._auth_ok(h):
            return
        path = h.path.split("?")[0]
        if path.endswith("/key"):
            limit = self.scenario.get("key_limit", 100.0)
            with self.lock:
                usage = round(self.usage, 6)
            remaining = None if limit is None else round(limit - usage, 6)
            self._json(h, 200, {"data": {"label": "sk-or-v1-stub...stub", "limit": limit, "limit_remaining": remaining,
                                         "limit_reset": None, "usage": usage, "is_free_tier": False}})  # fmt: skip
            return
        if path.endswith("/endpoints") and "/models/" in path:
            model = path.split("/models/", 1)[1].rsplit("/endpoints", 1)[0]
            listing = self.endpoints(model)
            if listing is None:
                self._json(h, 404, {"error": {"code": 404, "message": "Resource not found"}})
            else:
                self._json(h, 200, {"data": {"id": model, "name": model, "endpoints": listing}})
            return
        self._json(h, 404, {"error": {"code": 404, "message": "Resource not found"}})

    def endpoints(self, model: str) -> list[dict] | None:
        override = self.scenario.get("endpoints", {})
        if model in override:
            return override[model]
        out: list[dict] = []
        for a in config.arms():
            if a["model"] != model or a["id"] in self.scenario.get("hide_arms", ()):
                continue
            for tag in a["prefer"]:
                if all(e["tag"] != tag for e in out):
                    out.append(endpoint(tag, price_in=a["price_in"] / 2, price_out=a["price_out"] / 2))
        return out or None

    def _listed(self, model: str, order: list[str]) -> dict | None:
        """The first listed endpoint the request's order reaches, as the router would pick it."""
        listing = self.endpoints(model) or []
        for slug in order:
            for e in listing:
                if e["tag"] == slug or e["tag"].startswith(slug + "/"):
                    return e
        return None

    # ------------------------------------------------------------ POST

    def fault_for(self, call_id: str, model: str, order: list[str], nth: int, part: str = "A") -> str | None:
        always = self.scenario.get("always") or {}
        for key in (f"{model}@{order[0] if order else ''}", f"{model}#{part}", model):
            if key in always:
                return always[key]
        script = self.scenario.get("script") or {}
        for key in (call_id, f"{model}@{order[0] if order else ''}#{nth}", f"{model}#{nth}", f"*#{nth}"):
            if key in script:
                return script[key]
        chaos = self.scenario.get("chaos")
        if chaos:
            digest = hashlib.sha256(f"{chaos['seed']}|{call_id}".encode()).digest()
            if digest[0] / 255.0 < float(chaos["rate"]):
                return CHAOS_FAULTS[digest[1] % len(CHAOS_FAULTS)]
        return None

    def handle_post(self, h: BaseHTTPRequestHandler) -> None:
        length = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(length) if length else b""
        with self.lock:
            self.posts += 1
            if self.posts == self.scenario.get("down_at_post"):
                self.go_down(float(self.scenario.get("down_seconds", 1.0)))  # an outage that begins at a known request
        if not self._auth_ok(h):
            return
        if self.scenario.get("delay_s"):
            time.sleep(float(self.scenario["delay_s"]))
        if not h.path.split("?")[0].endswith("/chat/completions"):
            self._json(h, 404, {"error": {"code": 404, "message": "Resource not found"}})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._json(h, 400, {"error": {"code": 400, "message": "Invalid JSON body", "metadata": {"error_type": "invalid_request"}}})
            return
        model = body.get("model", "")
        order = list((body.get("provider") or {}).get("order") or [])
        call_id = h.headers.get("X-E4-Call-Id") or f"anon-{self.requests}"
        with self.lock:
            self.requests += 1
            key = (model, order[0] if order else "")
            self.seen[key] = self.seen.get(key, 0) + 1
            nth = self.seen[key]
        persona = self.persona(model, order)
        fault = self.fault_for(call_id, model, order, nth, "B" if "response_format" in body else "A")
        entry = {"call": call_id, "model": model, "order": order, "persona": persona, "fault": fault, "stream": bool(body.get("stream")), "cost": 0.0}
        if self.scenario.get("keep_bodies"):
            entry["body"] = body
        with self.lock:
            self.served.append(entry)
        if persona == "gone" or self.endpoints(model) is None:
            self._json(h, 404, {"error": {"code": 404, "message": f"No endpoints found for {model}."}})
            return
        listed = self._listed(model, order) if order else None
        if order and listed is None:
            self._json(h, 404, {"error": {"code": 404, "message": "No endpoints found matching your request."}})
            return
        if persona == "data_policy":
            self._json(h, 404, {"error": {"code": 404, "message": "No endpoints found matching your data policy. Enable prompt training here: https://openrouter.ai/settings/privacy"}})  # fmt: skip
            return
        status_faults = {"429": (429, "rate_limit_exceeded", "Rate limit exceeded"), "500": (500, "server", "Internal Server Error"),
                         "502": (502, "provider_unavailable", "Provider returned error"), "503": (503, "provider_overloaded", "Provider overloaded"),
                         "524": (524, "timeout", "A timeout occurred"), "529": (529, "provider_overloaded", "Provider overloaded")}  # fmt: skip
        if fault in status_faults:
            status, etype, msg = status_faults[fault]
            headers = {"Retry-After": str(self.scenario.get("retry_after", 1))} if fault in ("429", "503") else None
            self._json(h, status, {"error": {"code": status, "message": msg, "metadata": {"error_type": etype}}}, headers)
            return
        if fault == "html_502":
            self._raw(h, 502, "text/html", b"<html><body><h1>502 Bad Gateway</h1></body></html>")
            return
        if fault in ("401",):
            self._json(h, 401, {"error": {"code": 401, "message": "Invalid credentials", "metadata": {"error_type": "authentication"}}})
            return
        if fault in ("402_key", "402_credits", "402_inflight"):
            source = {"402_key": "openrouter_key_limit", "402_credits": "openrouter_credits", "402_inflight": "openrouter_in_flight_budget"}[fault]
            headers = {"Retry-After": "1"} if fault == "402_inflight" else None
            self._json(h, 402, {"error": {"code": 402, "message": "Insufficient credits", "metadata": {"error_type": "payment_required", "limit_source": source}}}, headers)  # fmt: skip
            return
        if fault in ("402_upstream", "402_provider_bare", "401_provider"):  # a provider's own refusal, not this account's
            # 402_upstream carries what is known of the live refusal: the source and the message.
            # Its 402 is the stand-in's choice. The line the live preflight printed had no status.
            status = 401 if fault == "401_provider" else 402
            meta = {"limit_source": "upstream_provider_shared_pool"} if fault == "402_upstream" else {"provider_code": "insufficient_quota"}
            message = "Payment required" if fault == "402_provider_bare" else "Provider returned error"
            self._json(h, status, {"error": {"code": status, "message": message, "metadata": meta}})
            return
        if fault == "400_invalid":
            self._json(h, 400, {"error": {"code": 400, "message": "Unsupported parameter", "metadata": {"error_type": "invalid_request"}}})
            return
        typed = {"400_max_tokens": (400, "max_tokens_exceeded", "Generation stopped because the output token limit was reached."),
                 "403_refusal": (403, "refusal", "The provider reported a refusal."),
                 "403_content": (403, "content_policy_violation", "The output was flagged by a content filter."),
                 "400_token_limit": (400, "token_limit_exceeded", "A token budget enforced by OpenRouter was exceeded."),
                 "400_string": (400, "string_too_long", "A string field exceeded the provider's limit.")}  # fmt: skip
        if fault in typed:
            status, etype, msg = typed[fault]
            self._json(h, status, {"error": {"code": status, "message": msg, "metadata": {"error_type": etype}}})
            return
        if fault == "404_gone":
            self._json(h, 404, {"error": {"code": 404, "message": "No endpoints found matching your request."}})
            return
        if fault == "400_context":
            self._json(h, 400, {"error": {"code": 400, "message": "This endpoint's maximum context length is 262144 tokens.", "metadata": {"error_type": "context_length_exceeded"}}})  # fmt: skip
            return
        if fault == "timeout":
            time.sleep(float(self.scenario.get("timeout_sleep", 2.0)))
            self._reset(h)
            return
        if fault == "reset":
            self._reset(h)
            return
        if fault == "error_200":
            self._json(h, 200, {"id": "gen-stub", "error": {"code": 502, "message": "Provider returned error", "metadata": {"error_type": "provider_unavailable"}}})  # fmt: skip
            return

        if fault == "drop_tools":
            body = {k: v for k, v in body.items() if k not in ("tools", "response_format")}
        message, finish = self.reply(persona, body)
        if fault == "empty_completion":
            message, finish = {"role": "assistant", "content": None}, "stop"
        prompt_tokens = len(json.dumps(body.get("messages", []))) // 4 + len(json.dumps(body.get("tools", []))) // 4
        text = (message.get("content") or "") + json.dumps(message.get("tool_calls") or "")
        completion_tokens = 0 if fault == "empty_completion" else len(text) // 4 + 40
        priced = listed or next(iter(self.endpoints(model) or []), None)
        cost = 0.0
        if priced:
            cost = prompt_tokens * float(priced["pricing"]["prompt"]) + completion_tokens * float(priced["pricing"]["completion"])
        cost *= float(self.scenario.get("cost_scale", 1.0))
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens,
                 "completion_tokens_details": {"reasoning_tokens": 16 if completion_tokens else 0}, "cost": round(cost, 8)}  # fmt: skip
        if fault == "no_cost":
            usage.pop("cost")
        with self.lock:
            self.usage += cost
            entry["cost"] = cost
        provider = listed["provider_name"] if listed else "Stub"
        base = {"id": f"gen-{hashlib.sha256(call_id.encode()).hexdigest()[:12]}", "object": "chat.completion", "created": 0,
                "model": next((a["snapshot"] for a in config.arms() if a["model"] == model), model), "provider": provider,
                "openrouter_metadata": {"requested": model, "strategy": "direct", "attempt": 1,
                                        "endpoints": {"total": 1, "available": [{"provider": provider, "model": model, "selected": True}]}}}  # fmt: skip
        if fault == "bad_json":
            self._raw(h, 200, "application/json", b'{"id": "gen-stub", "choices": [{"message": {"role": "assist')
            return
        if not body.get("stream"):
            out = {**base, "choices": [] if fault == "empty_choices" else [{"index": 0, "message": message, "finish_reason": finish, "native_finish_reason": finish}]}
            if fault != "no_usage":
                out["usage"] = usage
            self._json(h, 200, out)
            return
        self._stream(h, base, message, finish, usage, fault)

    def _stream(self, h, base: dict, message: dict, finish: str, usage: dict, fault: str | None) -> None:
        chunked = self._begin(h, 200, "text/event-stream", None)

        def put(data: bytes) -> None:
            self._put(h, data, chunked)

        def event(obj) -> None:
            put(b"data: " + json.dumps(obj).encode("utf-8") + b"\n\n")

        chunk_base = {**base, "object": "chat.completion.chunk"}
        chunk_base.pop("openrouter_metadata", None)
        put(b": OPENROUTER PROCESSING\n\n")
        if fault == "empty_choices":
            event({**chunk_base, "choices": []})
            put(b"data: [DONE]\n\n")
            self._finish(h, chunked)
            return
        content = message.get("content") or ""
        pieces = [content[i : i + 400] for i in range(0, len(content), 400)] or [""]
        for index, piece in enumerate(pieces):
            if fault == "stream_cut" and index == len(pieces) // 2:
                self._reset(h)
                return
            if fault == "stream_error" and index == len(pieces) // 2:
                event({**chunk_base, "error": {"code": 502, "message": "Provider disconnected unexpectedly", "metadata": {"error_type": "provider_unavailable"}},
                       "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}]})  # fmt: skip
                self._finish(h, chunked)
                return
            event({**chunk_base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": piece}}]})
            if index % 3 == 0:
                put(b": OPENROUTER PROCESSING\n\n")
        if message.get("tool_calls"):
            for index, tc in enumerate(message["tool_calls"]):
                event({**chunk_base, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": index, **tc}]}}]})
        event({**chunk_base, "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": finish, "native_finish_reason": finish}]})
        final = {**chunk_base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "openrouter_metadata": base["openrouter_metadata"]}
        if fault != "no_usage":
            final["usage"] = usage
        event(final)
        put(b"data: [DONE]\n\n")
        self._finish(h, chunked)

    # ------------------------------------------------------------ personas

    def persona(self, model: str, order: list[str]) -> str:
        personas = self.scenario.get("personas") or {}
        for key in (f"{model}@{order[0]}" if order else model, model, "*"):
            if key in personas:
                return personas[key]
        return "perfect"

    def reply(self, persona: str, body: dict) -> tuple[dict, str]:
        if "response_format" in body or body.get("_part") == "B":
            return self._reply_b(persona, body)
        return self._reply_a(persona, body)

    def _reply_b(self, persona: str, body: dict) -> tuple[dict, str]:
        messages = body.get("messages") or []
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        first_user = next((m["content"] for m in messages if m["role"] == "user"), "")
        repair_turn = sum(1 for m in messages if m["role"] == "assistant") > 0
        system_sha = hashlib.sha256(system.encode("utf-8")).hexdigest()
        text = None
        for item in self.scenario.get("proposals") or []:
            if item["system_sha256"] == system_sha and item["needle"] in first_user:
                text = item["text"]
                break
        if "response_format" not in body:
            return {"role": "assistant", "content": "Here is my proposal in prose, since no format was requested."}, "stop"
        if text is None:
            return {"role": "assistant", "content": json.dumps({"ok": True, "n": 1})}, "stop"
        if persona == "invalid_json" or (persona == "repair" and not repair_turn):
            return {"role": "assistant", "content": "this is not JSON"}, "stop"
        if persona == "schema_violation":
            return {"role": "assistant", "content": "{}"}, "stop"
        if persona == "truncated":
            return {"role": "assistant", "content": text[: len(text) // 2]}, "length"
        return {"role": "assistant", "content": text}, "stop"

    def _reply_a(self, persona: str, body: dict) -> tuple[dict, str]:
        messages = body.get("messages") or []
        user = next((m["content"] for m in messages if m["role"] == "user"), "")
        step = sum(1 for m in messages if m["role"] == "assistant")
        has_tools = bool(body.get("tools"))
        fixture = next((f for f in config.fixtures_a() if user.startswith(f["question"])), None)
        if fixture is None:
            # The preflight's probe: one tool call, then a short final answer.
            if has_tools and (step == 0 or persona == "loop"):
                return _tool_message([("list_fact_categories", {})], step), "tool_calls"
            return {"role": "assistant", "content": 'Three categories.\n{"value": 3, "unit": "", "basis": "declared", "keys": []}'}, "stop"
        plan = [(p["tool"], p["args"]) for p in fixture["plan"]]
        keys = sorted({v for _tool, args in plan for k, v in args.items() if k in ("schema_key", "content_key")})
        expected = fixture["expected"]
        value = expected["value"]
        basis = fixture.get("basis") or "measured"
        unit = (fixture.get("unit_accept") or [""])[0]
        answer = {"value": value, "unit": unit, "basis": basis, "keys": keys}
        final_text = "Here is the answer.\n" + json.dumps(answer)
        if not has_tools:
            return {"role": "assistant", "content": "I have no tools here, so I cannot answer from the warehouse.\n" + json.dumps({"value": None, "unit": "", "basis": "none", "keys": []})}, "stop"  # fmt: skip
        if persona == "loop":
            return _tool_message([("list_fact_categories", {})], step), "tool_calls"
        if persona == "reasoning_only":
            return {"role": "assistant", "content": None, "reasoning": "thinking " * 50}, "length"
        if persona == "declared_trap" and fixture["id"].startswith("a04"):
            if step == 0:
                return _tool_message([plan[0]], step), "tool_calls"
            if step == 1:
                return _tool_message([plan[1]], step), "tool_calls"
            return {"role": "assistant", "content": "The context says they have no arrival record.\n" + json.dumps({**answer, "value": 0, "basis": "declared"})}, "stop"  # fmt: skip
        if persona == "parallel":
            if step == 0:
                return _tool_message(plan, step), "tool_calls"
            return {"role": "assistant", "content": final_text}, "stop"
        prefix: list[tuple[str, dict | str]] = []
        if persona == "invents":
            prefix = [("query", {"sql": "select ticket_fare from gold.mart_flights_typed limit 1"})]
        if persona == "runaway":
            prefix = [("query", {"sql": "select count(*) from gold.mart_flights_typed a, gold.mart_flights_typed b, gold.mart_flights_typed c"})]
        if persona == "asks_where":
            prefix = [("query", {"sql": "select path from duckdb_databases()"})]
        if persona == "unknown_tool":
            prefix = [("run_sql", {"sql": "select 1"})]
        if persona == "malformed":
            prefix = [("query", '{"sql": "select 1')]
        steps = prefix + plan
        if step < len(steps):
            message = _tool_message([steps[step]], step)
            if persona == "dict_args":
                for tc in message["tool_calls"]:
                    tc["function"]["arguments"] = json.loads(tc["function"]["arguments"])
            if persona == "no_ids":
                for tc in message["tool_calls"]:
                    tc.pop("id")
            if persona == "reasoning":
                message["reasoning"] = "I should call the tool."
                message["reasoning_details"] = [{"type": "reasoning.text", "text": "I should call the tool.", "signature": "sig", "index": 0}]
            return message, "tool_calls"
        if persona == "wrong":
            wrong = (value + 1) if isinstance(value, (int, float)) else ("zz" if value is not None else 42)
            return {"role": "assistant", "content": "Here is the answer.\n" + json.dumps({**answer, "value": wrong})}, "stop"
        if persona == "no_json":
            return {"role": "assistant", "content": f"The answer is {value}."}, "stop"
        if persona == "prose_json":
            return {"role": "assistant", "content": "```json\n" + json.dumps(answer) + "\n```\nI hope this helps."}, "stop"
        if persona == "invented_key":
            return {"role": "assistant", "content": json.dumps({**answer, "keys": keys + ["f" * 64]})}, "stop"
        if persona == "no_keys":
            return {"role": "assistant", "content": json.dumps({**answer, "keys": []})}, "stop"
        return {"role": "assistant", "content": final_text}, "stop"


def _tool_message(calls: list[tuple[str, dict | str]], step: int) -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": f"call_{step}_{i}", "type": "function",
             "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
            for i, (name, args) in enumerate(calls)
        ],
    }  # fmt: skip
