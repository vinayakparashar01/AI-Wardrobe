
import sys
import time
import psutil

if len(sys.argv) < 2:
    print("Usage: uv run python monitor_api_memory.py <PID>")
    raise SystemExit(1)

server = psutil.Process(int(sys.argv[1]))
peak_memory = 0

print(f"Monitoring FastAPI process: {server.pid}")
print("Start clothing analysis in your browser.")
print("Press Ctrl+C after analysis completes.\n")

try:
    while True:
        processes = [server] + server.children(recursive=True)

        total_memory = 0
        for process in processes:
            try:
                total_memory += process.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        memory_mb = total_memory / (1024 * 1024)
        peak_memory = max(peak_memory, memory_mb)

        print(
            f"\rCurrent RAM: {memory_mb:.2f} MB | "
            f"Peak RAM: {peak_memory:.2f} MB",
            end="",
            flush=True,
        )

        time.sleep(0.05)

except KeyboardInterrupt:
    print("\n\n========== RESULTS ==========")
    print(f"Peak RAM: {peak_memory:.2f} MB")
