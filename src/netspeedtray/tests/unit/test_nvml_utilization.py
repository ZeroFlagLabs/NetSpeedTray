"""Driver-independent regression coverage for the optional NVIDIA backend."""
import ctypes
from unittest.mock import MagicMock, patch

import pytest

from netspeedtray.core import nvml_utilization as nvml
from netspeedtray.core.monitor_thread import StatsMonitorThread


def driver(value=42, count=1):
    lib = MagicMock()
    lib.nvmlInit_v2.return_value = 0
    lib.nvmlShutdown.return_value = 0

    def device_count(ptr):
        ptr._obj.value = count
        return 0

    def handle(index, ptr):
        assert index == 0
        ptr._obj.value = 123
        return 0

    def read(handle, ptr):
        assert handle.value == 123
        ptr._obj.gpu = value
        return 0

    lib.nvmlDeviceGetCount_v2.side_effect = device_count
    lib.nvmlDeviceGetHandleByIndex_v2.side_effect = handle
    lib.nvmlDeviceGetUtilizationRates.side_effect = read
    return lib


@pytest.mark.parametrize("value", [0, 1, 42, 100])
def test_native_read_and_balanced_close(monkeypatch, value):
    lib = driver(value)
    monkeypatch.setattr(nvml, "_load_nvml", lambda: lib)
    reader = nvml.NvmlUtilization()
    assert reader.read() == value
    assert reader.read() == value
    lib.nvmlInit_v2.assert_called_once()
    assert lib.nvmlDeviceGetUtilizationRates.call_count == 2
    reader.close()
    reader.close()
    lib.nvmlShutdown.assert_called_once()


def test_failed_read_falls_back_and_reconnects(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(nvml.time, "monotonic", lambda: clock[0])
    first, second = driver(66), driver(27)
    loader = MagicMock(side_effect=[first, second])
    monkeypatch.setattr(nvml, "_load_nvml", loader)
    reader = nvml.NvmlUtilization()
    assert reader.read() == 66
    first.nvmlDeviceGetUtilizationRates.side_effect = None
    first.nvmlDeviceGetUtilizationRates.return_value = 15
    assert reader.read() is None
    assert reader.read() is None
    loader.assert_called_once()
    first.nvmlShutdown.assert_called_once()
    clock[0] += reader.RETRY_SEC
    assert reader.read() == 27
    reader.close()
    second.nvmlShutdown.assert_called_once()


@pytest.mark.parametrize("lib", [driver(count=0), driver(value=101)])
def test_invalid_device_or_value(monkeypatch, lib):
    monkeypatch.setattr(nvml, "_load_nvml", lambda: lib)
    reader = nvml.NvmlUtilization()
    assert reader.read() is None
    lib.nvmlShutdown.assert_called_once()


def test_init_failure_does_not_shutdown_uninitialized_driver(monkeypatch):
    lib = driver()
    lib.nvmlInit_v2.return_value = 9
    monkeypatch.setattr(nvml, "_load_nvml", lambda: lib)
    reader = nvml.NvmlUtilization()
    assert reader.read() is None
    lib.nvmlShutdown.assert_not_called()


def test_missing_dll_is_not_retried_every_poll(monkeypatch):
    loader = MagicMock(side_effect=OSError("missing"))
    monkeypatch.setattr(nvml, "_load_nvml", loader)
    reader = nvml.NvmlUtilization()
    assert reader.read() is None
    assert reader.read() is None
    loader.assert_called_once()


@pytest.fixture
def monitor(q_app):
    t = StatsMonitorThread(interval=0.1)
    t._gpu_query = 123
    t._gpu_util_counter = 1
    t._gpu_vram_counter = 2
    t._nvidia_smi_path = None
    t._wmi_ohm = False
    return t


@pytest.mark.parametrize("native,expected", [(0, 0), (23, 23), (100, 100), (None, 78)])
def test_preferred_source_and_pdh_fallback_preserve_vram(monitor, native, expected):
    arrays = [
        {"pid_1_luid_0x0_0xA_phys_0_eng_0_engtype_3D": 44,
         "pid_2_luid_0x0_0xA_phys_0_eng_0_engtype_3D": 34,
         "pid_3_luid_0x0_0xB_phys_0_eng_0_engtype_3D": 50},
        {"luid_0x0_0xA_phys_0": 1073741824},
    ]
    with patch.object(monitor._nvml_utilization, "read", return_value=native), \
         patch("win32pdh.CollectQueryData"), \
         patch("win32pdh.GetFormattedCounterArray", side_effect=arrays):
        result = monitor._poll_gpu_hybrid(False, False)
    assert result.util == expected
    assert result.vram_used == 1024
    assert result.present is True


def test_nvml_available_without_pdh(monitor):
    monitor._gpu_query = None
    with patch.object(monitor, "_init_gpu_query", return_value=False), \
         patch.object(monitor._nvml_utilization, "read", return_value=0.0):
        result = monitor._poll_gpu_hybrid(False, False)
    assert result.util == 0
    assert result.present is True


def test_no_gpu_without_either_source(monitor):
    monitor._gpu_query = None
    with patch.object(monitor, "_init_gpu_query", return_value=False), \
         patch.object(monitor._nvml_utilization, "read", return_value=None):
        result = monitor._poll_gpu_hybrid(False, False)
    assert result.present is False
