"""The machine a profile was measured on, and a fixed calibration workload to compare machines.

The calibration runs the same small workloads everywhere (a NumPy matrix product, a pure-Python loop and a small
tree-model prediction). Running it on another device (``smartagri edge calibrate``) and dividing gives a measured
slowdown factor for that device, instead of a guessed one.
"""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import sys
import time
from typing import Any

import numpy as np

CALIBRATION_VERSION = 1


def total_ram_mb() -> float | None:
    try:
        if sys.platform == "win32":

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = MemoryStatus()
            st.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))  # type: ignore[attr-defined]
            return st.ullTotalPhys / 2**20
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)  # noqa: S603, S607
            return int(out.stdout.strip()) / 2**20
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**20
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def _cpu_name() -> str:
    name = platform.processor()
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.lower().startswith(("model name", "hardware")):
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return name or platform.machine()


def host_info() -> dict[str, Any]:
    import sklearn

    ram = total_ram_mb()
    return {
        "system": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "cpu": _cpu_name(),
        "logical_cpus": os.cpu_count(),
        "ram_mb": round(ram) if ram else None,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scikit_learn": sklearn.__version__,
    }


def _median_ms(fn, repeats: int) -> float:
    fn()  # warm-up
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    return float(np.median(times))


def calibrate(repeats: int = 7) -> dict[str, Any]:
    """Median times (ms) of three fixed workloads. Deterministic inputs (seed 0); only the timings vary."""
    from sklearn.tree import DecisionTreeClassifier

    rng = np.random.default_rng(0)
    a = rng.standard_normal((256, 256))
    b = rng.standard_normal((256, 256))

    def matmul() -> None:
        for _ in range(20):
            a @ b

    def loop() -> None:
        s = 0
        for i in range(300_000):
            s += i * i % 7

    X = rng.standard_normal((2000, 20))
    y = (X[:, 0] + X[:, 1] > 0).astype(int)
    tree = DecisionTreeClassifier(max_depth=8, random_state=0).fit(X, y)
    row = X[:1]

    def predict() -> None:
        for _ in range(200):
            tree.predict(row)

    return {
        "version": CALIBRATION_VERSION,
        "numpy_matmul_ms": round(_median_ms(matmul, repeats), 3),
        "python_loop_ms": round(_median_ms(loop, repeats), 3),
        "sklearn_predict_ms": round(_median_ms(predict, repeats), 3),
        "note": (
            "20 products of 256×256 matrices; a 300,000-step Python loop; 200 single-row predictions of a depth-8 "
            "decision tree. Run `smartagri edge calibrate` on another device and divide its sklearn_predict_ms by "
            "this machine's to get a measured slowdown factor for single-row prediction."
        ),
    }
