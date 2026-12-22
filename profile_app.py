import subprocess
import sys
import time
import os
import psutil

def get_tree_memory_mb(parent_pid):
    total_rss = 0
    try:
        parent = psutil.Process(parent_pid)
        total_rss += parent.memory_info().rss
        for child in parent.children(recursive=True):
            try:
                total_rss += child.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return 0
    return total_rss / (1024 * 1024)

def run_live_testbench():
    print("=" * 60)
    print("   TI STUDIO PRO — LIVE BENCHMARK & RAM PROFILER")
    print("=" * 60)
    print("Launching app.py... Perform your normal audit tasks in the UI.")
    print("Close the application window when done to see final stats.\n")

    start_time = time.perf_counter()
    proc = subprocess.Popen([sys.executable, "app.py"])

    peak_ram = 0.0
    time.sleep(1.0)

    try:
        while proc.poll() is None:
            current_ram = get_tree_memory_mb(proc.pid)
            if current_ram > peak_ram:
                peak_ram = current_ram

            print(f"\r[Live Monitor] Active RAM: {current_ram:7.2f} MB | Peak RAM: {peak_ram:7.2f} MB", end="", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        proc.terminate()

    elapsed = time.perf_counter() - start_time
    print("\n\n" + "=" * 60)
    print("                  BENCHMARK RESULTS")
    print("=" * 60)
    print(f"Total Session Duration : {elapsed:.2f} seconds ({elapsed / 60:.2f} minutes)")
    print(f"Peak Total Memory Used : {peak_ram:.2f} MB ({peak_ram / 1024:.2f} GB)")
    print("=" * 60)

if __name__ == "__main__":
    run_live_testbench()