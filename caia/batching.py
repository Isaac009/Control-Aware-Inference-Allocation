"""Reference scheduler for one nonpreemptive GPU and compatible pending calls.

Times are integer nanoseconds on one clock. The caller supplies the frozen
service profile, includes any scoring budget in GPU availability, and converts
predicted GPU finishes to each robot's own command boundaries separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator, Mapping, Sequence


@dataclass(frozen=True)
class Request:
    """Visible at ready_ns, with inclusive latest GPU finish deadline_ns.

    Deduct return, decoding and latch margins before setting the deadline.
    Already overdue requests stay in the queue for overload accounting.
    """

    request_id: str
    ready_ns: int
    deadline_ns: int

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id.strip():
            raise ValueError("Missing request ID")
        if type(self.ready_ns) is not int or type(self.deadline_ns) is not int:
            raise ValueError("Request timestamps must be integer nanoseconds")


@dataclass(frozen=True)
class Batch:
    requests: tuple[Request, ...]
    start_ns: int
    finish_ns: int

    @property
    def on_time(self) -> bool:
        return all(self.finish_ns <= r.deadline_ns for r in self.requests)


def _partition(queue: list[Request], start: int, profile: Mapping[int, int]) -> list[int]:
    """Fastest feasible partition of an earliest-deadline-first queue.

    For each prefix, its earliest feasible finish dominates any later finish.
    During overload preserve the longest on-time EDF prefix, then minimize
    finish time as a deterministic fallback. No request is dropped.
    """
    n = len(queue)
    # Minimize negative on-time prefix length, finish, negative first size,
    # then last size. The sentinel -n means no deadlines have been missed.
    best = [(-n, start, 0, 0)]
    for end in range(1, n + 1):
        options = []
        for size, duration in profile.items():
            begin = end - size
            if begin < 0:
                continue
            prefix, prev_finish, first, _ = best[begin]
            finish = prev_finish + duration
            if finish > queue[begin].deadline_ns:
                prefix = max(prefix, -begin)
            options.append((prefix, finish, first or -size, size))
        best.append(min(options))

    sizes = []
    while n:
        size = best[n][-1]
        sizes.append(size)
        n -= size
    return sizes[::-1]


def plan_batches(pending: Iterable[Request], *, now_ns: int,
                 duration_ns: Mapping[int, int], max_wait_ns: int = 0,
                 gpu_free_ns: int = 0) -> tuple[Batch, ...]:
    """Plan a snapshot using measured durations by batch size, including 1.

    Only pending requests are visible. Dispatch the first batch at its start,
    replanning on new arrivals or completions. An underfilled single batch can
    wait for more work if a larger measured size fits the earliest deadline.
    The oldest enqueue time bounds voluntary waiting, including across replans.
    """
    if any(type(t) is not int for t in (now_ns, gpu_free_ns, max_wait_ns)) or max_wait_ns < 0:
        raise ValueError("Expected integer clocks and a nonnegative wait budget")
    if 1 not in duration_ns or any(type(v) is not int or v <= 0
                                   for row in duration_ns.items() for v in row):
        raise ValueError("Expected positive integer sizes and durations including size 1")
    queue = sorted(pending, key=lambda r: (r.deadline_ns, r.ready_ns, r.request_id))
    if not queue:
        return ()
    if len({r.request_id for r in queue}) != len(queue):
        raise ValueError("Duplicate pending request ID")
    if any(r.ready_ns > now_ns for r in queue):
        raise ValueError("Future arrivals cannot influence the dispatch plan")

    start = max(now_ns, gpu_free_ns)
    sizes = _partition(queue, start, duration_ns)
    if max_wait_ns and len(sizes) == 1 and sizes[0] < max(duration_ns):
        larger = min(d for k, d in duration_ns.items() if k > sizes[0])
        slack_cutoff = queue[0].deadline_ns - max(larger, duration_ns[sizes[0]])
        wait_cutoff = min(r.ready_ns for r in queue) + max_wait_ns
        start = max(start, min(slack_cutoff, wait_cutoff))

    plan = []
    pos = 0
    for size in sizes:
        finish = start + duration_ns[size]
        plan.append(Batch(tuple(queue[pos:pos + size]), start, finish))
        start = finish
        pos += size
    return tuple(plan)


def exchanges(batches: Sequence[Batch]) -> Iterator[tuple[Request, Request]]:
    """Yield deadline-feasible one-for-one swaps in the first two batches.

    Each pair is an alternative to the original plan. Keep both batch sizes,
    all other members and predicted start/finish times fixed. The caller must
    still check for different usable ticks and measured work parity.
    """
    if len(batches) < 2 or not all(b.on_time for b in batches):
        return
    first, second = batches[:2]
    for a in first.requests:
        if a.deadline_ns >= second.finish_ns:
            for b in second.requests:
                if b.ready_ns <= first.start_ns:
                    yield a, b
