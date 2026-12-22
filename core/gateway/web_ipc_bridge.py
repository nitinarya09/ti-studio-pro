# -*- coding: utf-8 -*-
"""
TI Studio Pro — Core Gateway: Web IPC Bridge
Provides real-time bi-directional event bridging between Python backend subsystem
threads and browser WebSockets for multi-user web environments.
"""
import json
import time
import asyncio
import threading
from typing import Any, Callable, Dict, Set, Optional


class WebIPCBridge:
    """Thread-safe WebSocket event dispatcher replacing pywebview window IPC."""

    def __init__(self, username: str = "auditor"):
        self.username = username
        self._connections: Set[Any] = set()
        self._conn_lock = threading.Lock()
        self._handlers: Dict[str, Callable] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._telemetry_enabled = False
        self._last_completion_events: Dict[str, Any] = {}

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        """Sets the active asyncio event loop for thread-safe websocket emission."""
        self._loop = loop

    def register_connection(self, websocket: Any):
        """Registers an active client WebSocket and replays any recent completion events."""
        with self._conn_lock:
            self._connections.add(websocket)
            pending_replays = list(self._last_completion_events.values())

        # Replay any recent completion/status events within last 60 seconds to avoid lost-event hangs
        now = time.time()
        for event_record in pending_replays:
            if now - event_record.get("timestamp", 0) <= 60.0:
                payload = event_record.get("payload")
                if payload:
                    msg_str = json.dumps(payload, default=str, ensure_ascii=False)
                    async def _replay(ws=websocket, text=msg_str):
                        try:
                            await ws.send_text(text)
                        except Exception:
                            pass
                    if self._loop and self._loop.is_running():
                        asyncio.run_coroutine_threadsafe(_replay(), self._loop)

    def unregister_connection(self, websocket: Any):
        """Unregisters a closed client WebSocket."""
        with self._conn_lock:
            self._connections.discard(websocket)

    @property
    def active_connection_count(self) -> int:
        """Returns the number of active live websocket connections for this user."""
        with self._conn_lock:
            return len(self._connections)

    def close_all_connections(self):
        """Forces immediate closure of all active websockets for this user."""
        with self._conn_lock:
            conns = list(self._connections)
            self._connections.clear()
        for ws in conns:
            try:
                if self._loop and self._loop.is_running():
                    asyncio.run_coroutine_threadsafe(ws.close(code=1000), self._loop)
            except Exception:
                pass

    def enable_telemetry(self, enabled: bool = True):
        self._telemetry_enabled = enabled

    def _broadcast_json(self, payload: dict):
        """Thread-safely schedules json text broadcast across all active user websockets."""
        with self._conn_lock:
            if not self._connections:
                return
            conns = list(self._connections)

        msg_str = json.dumps(payload, default=str, ensure_ascii=False)

        async def _send_all():
            dead_conns = []
            for ws in conns:
                try:
                    await ws.send_text(msg_str)
                except Exception:
                    dead_conns.append(ws)
            if dead_conns:
                with self._conn_lock:
                    for d in dead_conns:
                        self._connections.discard(d)

        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(_send_all(), self._loop)
        else:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.run_coroutine_threadsafe(_send_all(), loop)
            except Exception:
                pass

    @staticmethod
    def _split_js_args(raw_args: str) -> list:
        """Splits top-level comma-separated JS arguments, respecting quotes and nesting."""
        tokens = []
        buf = []
        in_quote = None
        escaped = False
        depth = 0
        for ch in raw_args:
            if escaped:
                buf.append(ch)
                escaped = False
                continue
            if ch == "\\" and in_quote:
                buf.append(ch)
                escaped = True
                continue
            if in_quote:
                buf.append(ch)
                if ch == in_quote:
                    in_quote = None
                continue
            if ch in ("'", '"'):
                in_quote = ch
                buf.append(ch)
            elif ch in ("(", "[", "{"):
                depth += 1
                buf.append(ch)
            elif ch in (")", "]", "}"):
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == "," and depth == 0:
                tok = "".join(buf).strip()
                if tok:
                    tokens.append(tok)
                buf = []
            else:
                buf.append(ch)
        tail = "".join(buf).strip()
        if tail:
            tokens.append(tail)
        return tokens

    @staticmethod
    def _quote_js_object_keys(js_expr: str) -> str:
        """Quotes unquoted object-literal keys outside string literals for JSON parsing."""
        import re
        out = []
        i = 0
        n = len(js_expr)
        in_quote = None
        while i < n:
            ch = js_expr[i]
            if in_quote:
                if ch == "\\" and i + 1 < n:
                    out.append(js_expr[i:i + 2])
                    i += 2
                    continue
                if ch == in_quote:
                    in_quote = None
                out.append('"' if ch == "'" else ch)
                i += 1
                continue
            if ch == "'":
                in_quote = "'"
                out.append('"')
                i += 1
                continue
            if ch == '"':
                in_quote = '"'
                out.append(ch)
                i += 1
                continue
            if ch in ("{", ","):
                out.append(ch)
                i += 1
                m = re.match(r"(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)", js_expr[i:])
                if m:
                    out.append(f'{m.group(1)}"{m.group(2)}"{m.group(3)}')
                    i += m.end()
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    @classmethod
    def _parse_js_arg(cls, raw_arg: str) -> Any:
        """Parses a single JS argument token into a Python value safely."""
        if not raw_arg:
            return None
        try:
            return json.loads(raw_arg)
        except Exception:
            pass
        if (raw_arg.startswith("'") and raw_arg.endswith("'")) or (raw_arg.startswith('"') and raw_arg.endswith('"')):
            try:
                import ast
                return ast.literal_eval(raw_arg)
            except Exception:
                return raw_arg[1:-1]
        low = raw_arg.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        if low in ("null", "undefined"):
            return None
        if raw_arg.startswith("{") or raw_arg.startswith("["):
            try:
                return json.loads(cls._quote_js_object_keys(raw_arg))
            except Exception:
                pass
        return raw_arg

    @staticmethod
    def _has_balanced_single_outer_parens(text: str, open_idx: int, close_idx: int) -> bool:
        """Returns True iff the paren opened at open_idx stays open until close_idx."""
        depth = 0
        in_quote = None
        escaped = False
        for i in range(open_idx, close_idx + 1):
            ch = text[i]
            if escaped:
                escaped = False
                continue
            if ch == "\\" and in_quote:
                escaped = True
                continue
            if in_quote:
                if ch == in_quote:
                    in_quote = None
                continue
            if ch in ("'", '"'):
                in_quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != close_idx:
                    return False
        return depth == 0

    def push_js(self, js_code: str):
        """
        Safely bridges legacy evaluate_js call strings into structured JSON 'call' events
        instead of transmitting raw executable JavaScript over WebSockets.
        """
        if not js_code or not isinstance(js_code, str):
            return
        import re
        text = js_code.strip()
        # Unwrap optional `if (typeof fn === 'function')` guard prefixes
        text = re.sub(
            r"^if\s*\(\s*typeof\s+[A-Za-z_][A-Za-z0-9_]*\s*===\s*['\"]function['\"]\s*\)\s*",
            "",
            text,
        ).strip()
        m = re.match(
            r"^(?:window\.)?([A-Za-z_][A-Za-z0-9_]*)\s*\(([\s\S]*)\)\s*;?\s*$",
            text,
        )
        if m:
            open_idx = text.find("(", len(m.group(1)))
            close_idx = text.rfind(")")
            if open_idx != -1 and close_idx != -1 and self._has_balanced_single_outer_parens(text, open_idx, close_idx):
                func_name = m.group(1)
                raw_args = m.group(2).strip()
                if not raw_args:
                    self.push_call(func_name, None, args=[])
                    return
                arg_tokens = self._split_js_args(raw_args)
                parsed_args = [self._parse_js_arg(tok) for tok in arg_tokens]
                primary = parsed_args[0] if parsed_args else None
                self.push_call(func_name, primary, args=parsed_args)
                return
        print(f"[WebIPCBridge] Blocked raw push_js payload without structured handler: {text[:80]}")

    def push_call(self, func_name: str, data: Any = None, args: Optional[list] = None):
        """Pushes structured RPC/event data directly to the client."""
        t0 = time.perf_counter()
        payload = {
            "type": "call",
            "func": func_name,
            "data": data
        }
        if args is not None:
            payload["args"] = args
        # Cache completion events so any reconnecting client immediately recovers
        if func_name in ("onMergeComplete", "onMergeError", "onAnalysisComplete", "onAnalysisError", "onProjectSwitched"):
            with self._conn_lock:
                self._last_completion_events[func_name] = {
                    "timestamp": time.time(),
                    "payload": payload
                }
        self._broadcast_json(payload)
        if self._telemetry_enabled:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            if dt_ms > 25.0:
                print(f"[WebIPCBridge.push_call] Slow dispatch for user {self.username}: {func_name} ({dt_ms:.1f}ms)")

    def register_handler(self, name: str, handler: Callable):
        self._handlers[name] = handler

    def dispatch(self, name: str, *args, **kwargs) -> Any:
        handler = self._handlers.get(name)
        if not handler:
            raise AttributeError(f"No handler registered for RPC method: {name}")
        return handler(*args, **kwargs)
