import os
import threading
import time

import psutil

from app.services.clothing_vision_service import (
    _decode_and_orient_image,
    _get_rembg_session,
    _remove_background_to_white_sync,
)

process = psutil.Process(os.getpid())


def log_memory(stage: str):
    memory_mb = process.memory_info().rss / (1024 * 1024)

    print(f"[MEMORY] {stage}: {memory_mb:.2f} MB", flush=True)


peak_memory = 0
monitoring = False


def monitor_peak_memory():
    global peak_memory

    while monitoring:
        current_memory = process.memory_info().rss / (1024 * 1024)
        peak_memory = max(peak_memory, current_memory)
        time.sleep(0.01)


def start_memory_monitor():
    global peak_memory, monitoring

    peak_memory = process.memory_info().rss / (1024 * 1024)
    monitoring = True

    thread = threading.Thread(target=monitor_peak_memory)
    thread.start()

    return thread


def stop_memory_monitor(thread):
    global monitoring

    monitoring = False
    thread.join()

    print(f"\n[MEMORY] Peak RAM: {peak_memory:.2f} MB", flush=True)
    
from pathlib import Path
from PIL import Image

image_path = Path(input("Enter image path: "))

log_memory("Before image processing")

raw_bytes = image_path.read_bytes()
image = _decode_and_orient_image(raw_bytes)

del raw_bytes
log_memory("After image decoding")

thread = start_memory_monitor()

try:
    log_memory("Before model loading")

    _get_rembg_session()
    log_memory("After model loading")

    result = _remove_background_to_white_sync(image)
    log_memory("After background removal")

finally:
    stop_memory_monitor(thread)

result.save("memory_test_output.png")
print("Output saved as memory_test_output.png")
