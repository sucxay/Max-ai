"""Carry a request's cancellation signal into synchronous tool workers."""
import asyncio
from contextvars import ContextVar
import subprocess
import threading
import time

stop_signal: ContextVar[threading.Event | None] = ContextVar("stop_signal", default=None)


def check_cancelled():
    signal = stop_signal.get()
    if signal is not None and signal.is_set():
        raise asyncio.CancelledError


def run_process(argv, *, input=None, timeout=None, check=True, capture_output=False, **kwargs):
    """Run a local tool, stopping its child if the owning request is cancelled."""
    if stop_signal.get() is None:
        return subprocess.run(argv, input=input, timeout=timeout, check=check,
                              capture_output=capture_output, **kwargs)
    check_cancelled()
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if input is not None:
        kwargs["stdin"] = subprocess.PIPE
    deadline = time.monotonic() + timeout if timeout is not None else None
    with subprocess.Popen(argv, **kwargs) as process:
        try:
            while True:
                check_cancelled()
                try:
                    stdout, stderr = process.communicate(input, timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    input = None  # communicate resumes the original write on retry.
                    if deadline is not None and time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(argv, timeout) from None
        except BaseException:
            process.kill()
            process.wait()
            raise
        result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
