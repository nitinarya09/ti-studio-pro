# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Core Gateway: IPC Bridge
Provides robust, thread-safe Inter-Process Communication (IPC) between Python backend
services and pywebview JavaScript frontend, with execution telemetry and safe JSON serialization.
"""
import json
import threading
import time
from typing import Any, Callable, Dict, Optional


class IPCBridge:
    """Pure pywebview RPC dispatcher and thread-safe event bridge."""

    def __init__(self, window=None):
        self._window = window
        self._js_lock = threading.Lock()
        self._handlers: Dict[str, Callable] = {}
        self._telemetry_enabled = False

    def set_window(self, window):
        """Bind the pywebview window instance."""
        self._window = window

    def enable_telemetry(self, enabled: bool = True):
        """Enable latency telemetry for audit inspection."""
        self._telemetry_enabled = enabled

    def push_js(self, js_code: str):
        """Execute arbitrary JS code in the webview thread safely."""
        with self._js_lock:
            try:
                if self._window:
                    self._window.evaluate_js(js_code)
            except Exception as err:
                if self._telemetry_enabled:
                    print(f"[IPCBridge] push_js error: {err}")

    def push_call(self, func_name: str, data: Any):
        """Push a structured function call with JSON-serialized arguments to frontend."""
        try:
            t0 = time.perf_counter()
            json_str = json.dumps(data, default=str, ensure_ascii=False)
            self.push_js(f"{func_name}({json_str})")
            if self._telemetry_enabled:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if dt_ms > 25.0:
                    print(f"[IPCBridge.push_call] Slow dispatch: {func_name} ({dt_ms:.1f}ms, {len(json_str)} bytes)")
        except Exception as err:
            print(f"[IPCBridge] push_call error in {func_name}: {err}")

    def register_handler(self, name: str, handler: Callable):
        """Register an RPC method name to a backend callable."""
        self._handlers[name] = handler

    def dispatch(self, name: str, *args, **kwargs) -> Any:
        """Dispatch a registered RPC method with execution timing."""
        handler = self._handlers.get(name)
        if not handler:
            raise AttributeError(f"No handler registered for RPC method: {name}")

        t0 = time.perf_counter()
        try:
            result = handler(*args, **kwargs)
            return result
        finally:
            if self._telemetry_enabled:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if dt_ms > 50.0:
                    print(f"[IPCBridge.dispatch] RPC {name} executed in {dt_ms:.1f}ms")
