"""Hand work from HTTP threads to the editor game thread.

Pure Python (no `unreal` import), so it can be tested anywhere.

* HTTP threads call `call(fn, timeout)`: the item is queued and the thread blocks on
  an Event until the game thread has run it, or the timeout expires.
* The game thread calls `pump(budget)` from the Slate post-tick callback. It runs
  queued items until the time budget is used up (always at least one per tick).
* `post(fn)` queues fire-and-forget work, e.g. log lines produced on HTTP threads.
"""

import collections
import threading
import time
import traceback

_PENDING = 0
_RUNNING = 1
_DONE = 2
_CANCELLED = 3


class DispatchTimeout(Exception):
    """The game thread did not finish the work item in time."""

    def __init__(self, timeout, started):
        self.timeout = timeout
        self.started = started
        if started:
            msg = ("still running on the editor game thread after %.0f s; it will finish "
                   "in the background but its result is discarded" % timeout)
        else:
            msg = ("the editor game thread did not pick the call up within %.0f s "
                   "(modal dialog open, long blocking operation, or the editor is "
                   "throttled in the background); the call was cancelled and did not run"
                   % timeout)
        Exception.__init__(self, msg)


class DispatcherStopped(Exception):
    """The bridge is shutting down."""


class _WorkItem(object):
    __slots__ = ("fn", "event", "state", "result", "error")

    def __init__(self, fn, wait):
        self.fn = fn
        self.event = threading.Event() if wait else None
        self.state = _PENDING
        self.result = None
        self.error = None


class GameThreadDispatcher(object):
    def __init__(self, clock=None):
        self._clock = clock or time.perf_counter
        self._queue = collections.deque()
        self._lock = threading.Lock()
        self._stopped = False
        self._pumping = False  # only touched on the game thread

    # ---- any thread -------------------------------------------------------
    def call(self, fn, timeout):
        """Run fn() on the game thread and return its result (blocking)."""
        item = _WorkItem(fn, wait=True)
        with self._lock:
            if self._stopped:
                raise DispatcherStopped("the AgentKit bridge is stopping")
            self._queue.append(item)
        if not item.event.wait(timeout):
            with self._lock:
                if item.state == _PENDING:
                    item.state = _CANCELLED
                state = item.state
            if state != _DONE:
                raise DispatchTimeout(timeout, started=(state == _RUNNING))
        if item.error is not None:
            if isinstance(item.error, DispatcherStopped):
                raise item.error
            raise RuntimeError(item.error)
        return item.result

    def post(self, fn):
        """Queue fn() for the game thread without waiting. Dropped once stopped."""
        with self._lock:
            if self._stopped:
                return False
            self._queue.append(_WorkItem(fn, wait=False))
        return True

    def pending(self):
        with self._lock:
            return len(self._queue)

    def stop(self):
        """Refuse new work and fail everything still queued."""
        with self._lock:
            self._stopped = True
            items = list(self._queue)
            self._queue.clear()
        for item in items:
            item.state = _CANCELLED
            item.error = DispatcherStopped("the AgentKit bridge is stopping")
            if item.event is not None:
                item.event.set()

    @property
    def stopped(self):
        return self._stopped

    # ---- game thread only -------------------------------------------------
    def pump(self, budget_seconds=0.010):
        """Run queued items for up to budget_seconds. Returns how many ran.

        Re-entrant calls (a work item that pumps Slate, e.g. a slow-task dialog,
        ticks us again) return immediately so items never nest.
        """
        if self._pumping:
            return 0
        self._pumping = True
        ran = 0
        try:
            deadline = self._clock() + budget_seconds
            while True:
                with self._lock:
                    if not self._queue:
                        break
                    item = self._queue.popleft()
                    if item.state == _CANCELLED:
                        continue
                    item.state = _RUNNING
                try:
                    item.result = item.fn()
                except BaseException:  # never let anything escape into the engine tick
                    item.error = traceback.format_exc()
                with self._lock:
                    item.state = _DONE
                if item.event is not None:
                    item.event.set()
                ran += 1
                if self._clock() >= deadline:
                    break
        finally:
            self._pumping = False
        return ran
