"""Static per-decode planning. Never change affinity or global library settings."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os


def available_cpus() -> int:
    # process_cpu_count was added in Python 3.13. Older Linux builds can
    # still see the service's CPU affinity, including on Raspberry Pi.
    count = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    if hasattr(os, "sched_getaffinity"):
        try:
            count = min(count, len(os.sched_getaffinity(0)))
        except OSError:
            pass
    return max(1, count)


def validate_budget(memory_mb: int | None, cpu_percent: float | None) -> None:
    if memory_mb is not None and (type(memory_mb) is not int or memory_mb < 1):
        raise ValueError("memory_budget_mb must be a positive integer in MiB")
    if cpu_percent is not None and (
        type(cpu_percent) not in (int, float) or not 0 < cpu_percent <= 100
    ):
        raise ValueError("cpu_budget_percent must be greater than 0 and at most 100")


# Full 48 kHz diagnostic decodes on the Mac reached 395 MiB peak RSS with
# one worker. Reserve space for the interpreter, state and input windows
# before allocating additional workers. Short clips can use much less.
# Each concurrent 4096-component range includes filter and correlation scratch.
_BASE_MIB = 384
_RANGE_MIB = 16


@dataclass(frozen=True)
class DecodeBudget:
    available_cpus: int
    cpu_worker_limit: int
    picture_workers: int
    estimated_memory_mib: int
    below_memory_estimate: bool
    below_one_cpu: bool


def plan_decode(memory_mb: int | None, cpu_percent: float | None) -> DecodeBudget:
    validate_budget(memory_mb, cpu_percent)
    cpus = available_cpus()
    share = cpus * (cpu_percent if cpu_percent is not None else 100) / 100
    cpu_limit = max(1, math.floor(share))
    # Two ranges scaled efficiently on the 4-core Pi. On the M1 Pro the
    # gain from six to eight was within the observed timing variation.
    workers = min(cpu_limit, 2 if cpus <= 4 else 6)
    if memory_mb is not None:
        workers = min(workers, max(1, (memory_mb - _BASE_MIB) // _RANGE_MIB))
    estimate = _BASE_MIB + workers * _RANGE_MIB
    return DecodeBudget(
        cpus, cpu_limit, workers, estimate,
        memory_mb is not None and memory_mb < estimate, share < 1,
    )
