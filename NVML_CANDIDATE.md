# NetSpeedTray 2.1.7.6 - targeted GPU monitoring fix

Status: local, unreleased candidate. Live installation and original fork branch remain unchanged.

Baseline: 68422e676b4d144631536958075c6fb5d4c391d3 (custom 2.1.7.5).
Upstream PDH fix: cfb90c08ea6516d57fe1403d0d5ed8270fd3da53, cherry-picked as 10df624.

## Design

- Prefer NVIDIA NVML GPU busy-time utilisation via the driver DLL in System32 or the legacy NVIDIA NVSMI program directory. No new Python dependencies, subprocess or configuration key for utilisation.
- Use NVIDIA index 0, matching the existing first-row NVIDIA-SMI sensor convention. This is deliberately a single-device reading, not a multi-adapter aggregate.
- On missing driver/device, unsupported reading or error, use corrected PDH busiest-engine aggregation. A valid zero is authoritative; failed readings are not cached. Retry NVML after 30 seconds, and release/reinitialise on query configuration change or shutdown.
- Preserve PDH VRAM readings and existing temperature/power paths, including their existing device aggregation semantics. Per-process Hardware-tab GPU statistics remain PDH.
- No changes to renderer, fonts, spacing, positioning, hover cards, settings schema or database schema.

## Verification

- Original pinned development requirements installed in isolated environment; pip check clean.
- Focused tests: 68 passed.
- Complete non-native unit suite: 1564 passed, 2 skipped, one pre-existing invalid-escape warning, zero failures.
- Twelve live background-worker samples from RTX 5090; all 11 stable sample brackets agreed exactly with NVIDIA-SMI. Observed range 9-27%, median GPU poll 1.917 ms with legacy slow sensor query disabled. No sustained gaming/CUDA stress test or packaged GUI acceptance yet.
- Raw local QA logs are retained in nvml-qa (not intended for publication).

Do not release until the packaged candidate has been tried on the desktop and checked under GPU load. No GitHub push or install was authorised for this development step.
