"""Waiting that can be cancelled, and replaced by fake time in tests."""

import threading
import time

from we_ip_changer.errors import Cancelled


class Pace:
    def __init__(self, cancel=None):
        self.cancel = cancel or threading.Event()

    def now(self):
        return time.monotonic()

    def clock(self):
        """Seconds since 1970: a moment that other processes and later starts understand."""
        return time.time()

    def sleep(self, seconds):
        if self.cancel.wait(seconds):
            raise Cancelled

    def sleep_through(self, seconds):
        """For cleanup that must finish even after a cancel."""
        time.sleep(seconds)
