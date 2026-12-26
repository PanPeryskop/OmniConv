import ctypes
import functools
import logging
import os
import subprocess

logger = logging.getLogger(__name__)

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
EXTENDED_LIMITS = 9
KILL_ON_CLOSE = 0x2000
PROCESS_MEMORY = 0x100


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64), ('flags', ctypes.c_uint32), ('smallest_set', ctypes.c_size_t),
        ('largest_set', ctypes.c_size_t), ('most_processes', ctypes.c_uint32), ('affinity', ctypes.c_size_t), ('priority', ctypes.c_uint32),
        ('scheduling', ctypes.c_uint32),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ('basic', BasicLimits), ('counters', ctypes.c_uint64 * 6), ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
        ('most_process_memory', ctypes.c_size_t), ('most_job_memory', ctypes.c_size_t),
    ]


@functools.lru_cache(maxsize=1)
def windows_calls():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    return kernel


def limited_group(flags, memory=0):
    kernel = windows_calls()
    group = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits(process_memory=memory)
    limits.basic.flags = flags
    if not group or not kernel.SetInformationJobObject(group, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)):
        logger.warning('Helper programs may outlive a crash: %s', ctypes.WinError(ctypes.get_last_error()))
        return None
    return group


@functools.lru_cache(maxsize=1)
def children_group():
    return limited_group(KILL_ON_CLOSE)


@functools.lru_cache(maxsize=4)
def memory_group(size):
    return limited_group(PROCESS_MEMORY, size)


def limit_memory(process, size):
    if os.name == 'nt':
        group = memory_group(size)
        if group:
            windows_calls().AssignProcessToJobObject(group, int(process._handle))


def start_child(command, **options):
    process = subprocess.Popen(command, **options)
    if os.name == 'nt':
        group = children_group()
        if group and not windows_calls().AssignProcessToJobObject(group, int(process._handle)) and process.poll() is None:
            logger.warning('A helper program may outlive a crash: %s', ctypes.WinError(ctypes.get_last_error()))
    return process


def stop_tree(process):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(
            ['taskkill', '/PID', str(process.pid), '/T', '/F'], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, check=False,
        )
    if process.poll() is None:
        process.kill()
    process.wait()
