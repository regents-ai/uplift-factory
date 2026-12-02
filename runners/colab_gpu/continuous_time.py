"""A suspend-aware elapsed clock and boot identity for named session accounting."""

import ctypes
import functools
import subprocess
import sys
import time
from pathlib import Path


@functools.cache
def session_clock():
    if sys.platform.startswith("linux") and hasattr(time, "CLOCK_BOOTTIME"):
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if not boot:
            raise OSError("Missing kernel boot identity")
        return boot, lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
    if sys.platform == "darwin":
        boot = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"], text=True
        ).strip()
        if not boot:
            raise OSError("Missing kernel boot identity")
        dylib = ctypes.CDLL("/usr/lib/libSystem.dylib")
        ticks = dylib.mach_continuous_time
        ticks.restype = ctypes.c_uint64
        ratio = (ctypes.c_uint32 * 2)()
        if dylib.mach_timebase_info(ctypes.byref(ratio)) != 0 or not all(ratio):
            raise OSError("Missing continuous timebase")
        seconds_per_tick = ratio[0] / ratio[1] / 1_000_000_000
        return boot, lambda: ticks() * seconds_per_tick
    raise OSError("No suspend-aware clock is available")
