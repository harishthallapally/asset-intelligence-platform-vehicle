"""
Shared memory-reclamation helper - used both by ai/demo/orchestration.py
(after each /demo/reset pipeline stage) and backend/main.py (a periodic
background trim while the app is just serving ordinary GET traffic, not
resetting anything).

Why a periodic trim is needed at all, not just a post-reset one: gc.collect()
frees Python OBJECTS, but the underlying memory PAGES are freed back to
glibc's malloc, not necessarily the OS - and glibc keeps freed pandas/numpy
allocations "reserved" per-arena for reuse rather than munmap/brk-ing them
back. On a multi-core container, glibc's default per-thread arena limit
(up to 8x the core count on 64-bit) means MANY requests worth of allocation
churn can spread across several arenas, each independently holding onto
freed memory the OTHERS can't reuse - so resident memory can drift upward
over sustained ordinary traffic even though no Python object is actually
leaked (confirmed: no unbounded module-level state anywhere in this
codebase - grepped for it before writing this). See the Dockerfile's
MALLOC_ARENA_MAX=1 for the complementary fix (cap glibc to a single arena
in the first place, so there's nothing to fragment across); this trim is
the second line of defense for whatever still accumulates within that one
arena.

A SEPARATE gap on top of glibc's own arenas, found investigating a
multi-loop memory climb on Railway that this glibc-only trim didn't fix:
every pd.read_parquet() call (this codebase's dominant source of
allocation - dozens of calls per background live-update cycle, see
ai/datastore.py) goes through PyArrow, whose default memory pool is
mimalloc, NOT glibc's malloc - confirmed via
`pyarrow.default_memory_pool().backend_name`. malloc_trim() has zero
effect on it; it needs its own release call.
"""

from __future__ import annotations

import ctypes
import gc
import sys


def release_memory_to_os() -> None:
    """gc.collect(), then release PyArrow's own memory pool (a separate
    allocator from glibc - see the module note above), then on Linux/glibc
    only, ctypes into malloc_trim(0) to force any arena's unused-but-
    reserved pages back to the OS. The malloc_trim step is a no-op
    everywhere else (macOS's allocator has no equivalent) - part of why
    that class of issue never surfaced in local dev; the PyArrow release
    runs on every platform PyArrow is installed on, local dev included."""
    gc.collect()

    try:
        import pyarrow as pa

        pa.default_memory_pool().release_unused()
    except ImportError:
        pass  # PyArrow always installed in this codebase, but don't hard-require it here

    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass  # best-effort - a missing/incompatible libc shouldn't break the caller
