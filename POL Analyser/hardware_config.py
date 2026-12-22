# -*- coding: utf-8 -*-
"""
TI Studio Pro — Dynamic Hardware Profiling & Adaptive Resource Allocation Engine.
Automatically detects CPU cores, memory limits, and system constraints to dynamically
tune concurrency, memory limits, thread pools, and cache sizes.
"""

import os
import sys

_PROFILE_CACHE = None


def get_hardware_profile() -> dict:
    """
    Detects system hardware and returns optimal execution parameters.
    Cached so hardware inspection happens only once per session.
    """
    global _PROFILE_CACHE
    if _PROFILE_CACHE is not None:
        return _PROFILE_CACHE

    cpu_count = os.cpu_count() or 4
    total_ram_gb = 8.0
    avail_ram_gb = 4.0

    try:
        import psutil
        vm = psutil.virtual_memory()
        total_ram_gb = round(vm.total / (1024 ** 3), 2)
        avail_ram_gb = round(vm.available / (1024 ** 3), 2)
    except Exception:
        # Fallback via Windows ctypes GlobalMemoryStatusEx if psutil unavailable
        try:
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ('dwLength', ctypes.c_ulong),
                    ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong),
                    ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong),
                    ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong),
                    ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_ram_gb = round(stat.ullTotalPhys / (1024 ** 3), 2)
                avail_ram_gb = round(stat.ullAvailPhys / (1024 ** 3), 2)
        except Exception:
            total_ram_gb = 8.0
            avail_ram_gb = 4.0

    # Determine Performance Tier
    # Tier 1: "entry" -> <= 8.5GB RAM or <= 4 cores (Core i3, Budget Laptops)
    # Tier 2: "mid"   -> 8.5GB < RAM < 24GB or 6-12 cores (Core i5 / i7)
    # Tier 3: "high"  -> >= 24GB RAM and >= 12 cores (Core i7 / i9 / Workstations)
    # SQLite files are single-writer on the OS filesystem.
    # Concurrency is achieved *internally* per check via DuckDB SIMD vector multi-threading.
    # Therefore, max_batch_workers is strictly 1 to guarantee zero database locks or process crashes.
    if total_ram_gb <= 8.5 or cpu_count <= 4:
        tier = "entry"
        tier_label = f"Balanced Mode ({cpu_count} Cores • {int(round(total_ram_gb))}GB RAM)"
        tier_desc = "Sequential vectorized execution with 60% RAM allocation (~5GB) for 8GB i3 laptops."
        max_batch_workers = 1
        duckdb_threads = max(2, cpu_count)
        duckdb_memory_limit = f"{max(3, int(round(total_ram_gb * 0.60)))}GB"
        sqlite_cache_kb = 64000
    elif total_ram_gb < 24.0 or cpu_count <= 12:
        tier = "mid"
        tier_label = f"Turbo Mode ({cpu_count} Cores • {int(round(total_ram_gb))}GB RAM)"
        tier_desc = f"Multi-core SIMD pipeline using 70% RAM (~{max(8, int(round(total_ram_gb * 0.70)))}GB) and {max(4, cpu_count - 1)} threads."
        max_batch_workers = 1
        duckdb_threads = max(4, cpu_count - 1)
        duckdb_memory_limit = f"{max(8, int(round(total_ram_gb * 0.70)))}GB"
        sqlite_cache_kb = 262144
    else:
        tier = "high"
        tier_label = f"Ultra Performance ({cpu_count} Cores • {int(round(total_ram_gb))}GB RAM)"
        tier_desc = f"Workstation SIMD pipeline using 75% RAM (~{max(16, int(round(total_ram_gb * 0.75)))}GB) and {max(8, cpu_count - 2)} threads."
        max_batch_workers = 1
        duckdb_threads = max(8, cpu_count - 2)
        duckdb_memory_limit = f"{max(16, int(round(total_ram_gb * 0.75)))}GB"
        sqlite_cache_kb = 524288

    _PROFILE_CACHE = {
        "cpu_count": cpu_count,
        "total_ram_gb": total_ram_gb,
        "available_ram_gb": avail_ram_gb,
        "tier": tier,
        "tier_label": tier_label,
        "tier_desc": tier_desc,
        "max_batch_workers": max_batch_workers,
        "duckdb_threads": duckdb_threads,
        "duckdb_memory_limit": duckdb_memory_limit,
        "sqlite_cache_kb": sqlite_cache_kb,
    }
    return _PROFILE_CACHE


def get_duckdb_pragmas() -> str:
    """Returns dynamic PRAGMA strings tailored to the detected host hardware."""
    try:
        prof = get_hardware_profile()
        return f"PRAGMA memory_limit='{prof['duckdb_memory_limit']}'; PRAGMA threads={prof['duckdb_threads']};"
    except Exception:
        return "PRAGMA memory_limit='512MB'; PRAGMA threads=2;"


def configure_duckdb_connection(con):
    """Configures DuckDB connection with dynamically detected hardware limits."""
    if con is None:
        return
    try:
        con.execute(get_duckdb_pragmas())
    except Exception:
        try:
            con.execute("PRAGMA memory_limit='512MB'; PRAGMA threads=2;")
        except Exception:
            pass


_PREV_IO = None
_PREV_IO_TIME = None

# Prime cpu_percent counter on load
try:
    import psutil
    psutil.cpu_percent(interval=None)
except Exception:
    pass


def get_system_resource_metrics() -> dict:
    """
    Returns real-time CPU, RAM, and Disk metrics for system monitoring widget.
    Computes CPU %, RAM used/total %, app memory, and disk free/used %.
    """
    global _PREV_IO, _PREV_IO_TIME
    try:
        import psutil
        import time

        proc = psutil.Process(os.getpid())
        vm = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=None)

        # Measure drive space for active database / project root
        base_dir = os.path.dirname(os.path.abspath(__file__))
        drive_letter = os.path.splitdrive(base_dir)[0] + "\\"
        disk = psutil.disk_usage(drive_letter)
        app_ram_mb = proc.memory_info().rss / (1024 * 1024)

        # Calculate disk transfer throughput (MB/s)
        disk_rate_mbs = 0.0
        now = time.time()
        try:
            curr_io = psutil.disk_io_counters()
            if _PREV_IO is not None and _PREV_IO_TIME is not None:
                dt = now - _PREV_IO_TIME
                if dt > 0.1:
                    delta_bytes = (curr_io.read_bytes + curr_io.write_bytes) - (_PREV_IO.read_bytes + _PREV_IO.write_bytes)
                    disk_rate_mbs = round(max(0.0, delta_bytes / (1024 * 1024 * dt)), 1)
            _PREV_IO = curr_io
            _PREV_IO_TIME = now
        except Exception:
            pass

        return {
            "status": "success",
            "success": True,
            "cpu_percent": round(cpu, 1),
            "ram_used_gb": round(vm.used / (1024 ** 3), 1),
            "ram_total_gb": round(vm.total / (1024 ** 3), 1),
            "ram_percent": round(vm.percent, 1),
            "app_ram_mb": round(app_ram_mb, 1),
            "disk_drive": drive_letter,
            "disk_free_gb": round(disk.free / (1024 ** 3), 1),
            "disk_total_gb": round(disk.total / (1024 ** 3), 1),
            "disk_percent": round(disk.percent, 1),
            "disk_rate_mbs": disk_rate_mbs,
        }
    except Exception as e:
        return {"status": "error", "success": False, "message": str(e)}

