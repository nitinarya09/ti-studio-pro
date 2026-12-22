# -*- coding: utf-8 -*-
"""
TI Studio Pro — Core Gateway: Concurrency & Resource Governor
Prevents host PC CPU and RAM thrashing in multi-user web environments by managing
concurrency slots for heavy operations (POL data merges and multi-flag batch executions).
"""
import time
import threading
import contextlib
from typing import Optional, Any, Dict


class ConcurrencyGovernor:
    """Server-wide resource governor managing concurrency for heavy analytical workloads."""

    _instance = None
    _singleton_lock = threading.Lock()

    def __init__(self, max_concurrent_heavy_jobs: int = 2):
        self.max_jobs = max_concurrent_heavy_jobs
        self._semaphore = threading.Semaphore(self.max_jobs)
        self._active_jobs = 0
        self._waiting_jobs = 0
        self._lock = threading.Lock()

    @classmethod
    def get_instance(cls, max_concurrent_heavy_jobs: int = 2):
        with cls._singleton_lock:
            if cls._instance is None:
                cls._instance = ConcurrencyGovernor(max_concurrent_heavy_jobs)
            return cls._instance

    @contextlib.contextmanager
    def job_slot(self, job_name: str, user_api: Optional[Any] = None, timeout: float = 300.0):
        """
        Context manager that safely acquires a concurrency slot.
        Notifies waiting client browser via WebSocket if queued.
        """
        needs_wait = False
        with self._lock:
            if self._active_jobs >= self.max_jobs:
                needs_wait = True
                self._waiting_jobs += 1

        if needs_wait and user_api and hasattr(user_api, "_push_call"):
            try:
                user_api._push_call("onQueueWaiting", {
                    "job": job_name,
                    "waiting_ahead": self._waiting_jobs,
                    "message": f"Server is busy with other audit tasks. Your {job_name} will start automatically..."
                })
            except Exception:
                pass

        acquired = self._semaphore.acquire(timeout=timeout)
        if not acquired:
            with self._lock:
                if needs_wait:
                    self._waiting_jobs = max(0, self._waiting_jobs - 1)
            raise TimeoutError(f"Server busy timeout: Could not acquire execution slot for {job_name} within {timeout}s.")

        with self._lock:
            if needs_wait:
                self._waiting_jobs = max(0, self._waiting_jobs - 1)
            self._active_jobs += 1

        if needs_wait and user_api and hasattr(user_api, "_push_call"):
            try:
                user_api._push_call("onQueueStarted", {
                    "job": job_name,
                    "message": f"Execution slot acquired. Starting {job_name}..."
                })
            except Exception:
                pass

        try:
            yield
        finally:
            with self._lock:
                self._active_jobs = max(0, self._active_jobs - 1)
            self._semaphore.release()

            # Automatic OS working set trimming after heavy analytical jobs
            try:
                import gc
                gc.collect()
                from infrastructure.db_manager import trim_process_memory
                trim_process_memory()
            except Exception:
                pass

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active_heavy_jobs": self._active_jobs,
                "waiting_jobs": self._waiting_jobs,
                "max_concurrency": self.max_jobs
            }
