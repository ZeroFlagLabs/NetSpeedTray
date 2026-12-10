"""Optional NVIDIA driver utilisation reader, with no extra Python dependencies.

NVML reports GPU busy time, the same metric as nvidia-smi utilization.gpu.
Use NVIDIA index 0, consistent with the existing first-row nvidia-smi sensors.
Never load a DLL from the application directory or PATH.
"""
import ctypes
import os
import time
from pathlib import Path
from typing import Optional


class _Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _load_nvml():
    if os.name != "nt":
        raise OSError("NVML Windows backend unavailable")
    candidates = (
        Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvml.dll",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "NVIDIA Corporation" / "NVSMI" / "nvml.dll",
    )
    for path in candidates:
        if path.is_file():
            # Search dependencies only in the DLL directory and System32.
            return ctypes.CDLL(str(path), winmode=0x00000900)
    raise OSError("NVIDIA driver NVML library not found")


class NvmlUtilization:
    """Own one NVML session on the existing statistics worker thread.

    No stale samples: a failed read immediately returns None to select PDH.
    Retry after a bounded cooldown (driver restart, sleep/resume, no NVIDIA GPU).
    Zero is a valid NVIDIA reading, not a fallback signal.
    """
    RETRY_SEC = 30.0

    def __init__(self):
        self._lib = None
        self._handle = None
        self._initialized = False
        self._retry_at = 0.0

    @staticmethod
    def _check(status):
        if status != 0:
            raise RuntimeError(f"NVML status {status}")

    def _open(self):
        lib = _load_nvml()
        signatures = (
            ("nvmlInit_v2", []),
            ("nvmlShutdown", []),
            ("nvmlDeviceGetCount_v2", [ctypes.POINTER(ctypes.c_uint)]),
            ("nvmlDeviceGetHandleByIndex_v2",
             [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]),
            ("nvmlDeviceGetUtilizationRates",
             [ctypes.c_void_p, ctypes.POINTER(_Utilization)]),
        )
        for name, args in signatures:
            fn = getattr(lib, name)
            fn.argtypes = args
            fn.restype = ctypes.c_int
        self._lib = lib
        self._check(lib.nvmlInit_v2())
        self._initialized = True
        count = ctypes.c_uint()
        self._check(lib.nvmlDeviceGetCount_v2(ctypes.byref(count)))
        if count.value < 1:
            raise RuntimeError("No NVIDIA device")
        handle = ctypes.c_void_p()
        self._check(lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)))
        if not handle.value:
            raise RuntimeError("NVML returned a null device handle")
        self._handle = handle

    def read(self) -> Optional[float]:
        if self._handle is None and time.monotonic() < self._retry_at:
            return None
        try:
            if self._handle is None:
                self._open()
            sample = _Utilization()
            self._check(self._lib.nvmlDeviceGetUtilizationRates(
                self._handle, ctypes.byref(sample)))
            if sample.gpu > 100:
                raise RuntimeError("Invalid NVML utilisation")
            return float(sample.gpu)
        except (OSError, AttributeError, RuntimeError, ValueError):
            self.close()
            self._retry_at = time.monotonic() + self.RETRY_SEC
            return None

    def close(self):
        """Balance successful init, including partial init/read failures."""
        try:
            if self._initialized and self._lib is not None:
                self._lib.nvmlShutdown()
        except (OSError, AttributeError, RuntimeError, ValueError):
            pass
        finally:
            self._initialized = False
            self._handle = None
            self._lib = None
            self._retry_at = 0.0
