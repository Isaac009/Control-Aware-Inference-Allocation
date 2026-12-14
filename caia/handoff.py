"""Stage A timing checks for a single exchange between two batch positions.

Use frozen pre-dispatch estimates including scoring, transport and decoding.
All times are integer nanoseconds on one clock. Actual outcomes, observed
latencies and command differences must stay out of eligibility decisions.
The caller verifies that the two positions exist after efficient batching,
both requests are pending and compatible, and other clients are unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable


def _integer(value: int, name: str, minimum: int | None = None) -> None:
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f"Invalid {name}: {value!r}")


def handoff_tick(capture_ns: int, ready_ns: int, period_ns: int = 50_000_000,
                 committed: int = 0) -> int:
    """First legal latch with ready_ns strictly before capture_ns + k * period_ns.

    The controller has committed to the first 'committed' old commands.
    Keep late ticks uncapped so callers can detect buffer exhaustion.
    """
    _integer(capture_ns, "capture_ns")
    _integer(ready_ns, "ready_ns")
    _integer(period_ns, "period_ns", 1)
    _integer(committed, "committed", 0)
    return max(committed, (ready_ns - capture_ns) // period_ns + 1)


def tick_bounds(capture_ns: int, ready_ns: int, period_ns: int = 50_000_000,
                committed: int = 0, uncertainty_ns: int = 0) -> tuple[int, int]:
    """Inclusive tick bounds given a symmetric bound on ready minus capture."""
    _integer(uncertainty_ns, "uncertainty_ns", 0)
    _integer(ready_ns, "ready_ns")
    return (handoff_tick(capture_ns, ready_ns - uncertainty_ns, period_ns, committed),
            handoff_tick(capture_ns, ready_ns + uncertainty_ns, period_ns, committed))


@dataclass(frozen=True)
class Request:
    """Key identifies a specific observation, buffer and policy, not just a robot."""

    key: str
    capture_ns: int
    period_ns: int = 50_000_000
    committed: int = 0
    remaining: int = 5
    uncertainty_ns: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("Missing request key")
        _integer(self.capture_ns, "capture_ns")
        _integer(self.period_ns, "period_ns", 1)
        _integer(self.committed, "committed", 0)
        _integer(self.remaining, "remaining", 1)
        _integer(self.uncertainty_ns, "uncertainty_ns", 0)

    def bounds(self, ready_ns: int) -> tuple[int, int]:
        return tick_bounds(self.capture_ns, ready_ns, self.period_ns,
                           self.committed, self.uncertainty_ns)


@dataclass(frozen=True)
class Plan:
    """Ready times always indexed by client A, B, even for B-first service.

    shape identifies batch sizes, positions and all non-focal members.
    work_ns is profiled GPU work for the same horizon, excluding prior backlog.
    """

    a_ready_ns: int | None
    b_ready_ns: int | None
    work_ns: int | None
    shape: str


@dataclass(frozen=True)
class Swap:
    # Canonical state identity keeps ages relative to the decision clock.
    pair: tuple[Request, Request]
    workload: str
    reason: str
    # Tick bounds for A early, A late, B early, B late in caller order.
    bounds: tuple[tuple[int, int], ...] = ()

    @property
    def slots(self) -> tuple[int, ...] | None:
        """(A early, A late, B early, B late) if both exchanges are usable."""
        if self.reason == "supported":
            return tuple(lo for lo, _ in self.bounds)
        return None


def assess_swap(a: Request, b: Request, workload: str, ab: Plan | None,
                ba: Plan | None, *, work_tolerance_ns: int = 0,
                decision_ns: int = 0) -> Swap:
    """Check both orderings of a matched pair under one queue condition.

    AB gives A the earlier GPU slot. Individual decode delays can differ.
    Each client must have two distinct, unambiguous handoffs before expiry.
    A tick equal to the buffer length permits no change before the next
    capture, even when the response causes no stall.
    """
    _integer(decision_ns, "decision_ns")
    _integer(work_tolerance_ns, "work_tolerance_ns", 0)
    if not isinstance(workload, str) or not workload.strip() or a.key == b.key:
        raise ValueError("Expected a workload and two distinct request keys")
    pair = (replace(a, capture_ns=a.capture_ns - decision_ns),
            replace(b, capture_ns=b.capture_ns - decision_ns))
    if max(a.capture_ns, b.capture_ns) > decision_ns:
        return Swap(pair, workload, "not_captured")
    for plan in (ab, ba):
        if (plan is None or plan.a_ready_ns is None or plan.b_ready_ns is None
                or plan.work_ns is None or not plan.shape or not plan.shape.strip()):
            return Swap(pair, workload, "missing")
        _integer(plan.work_ns, "work_ns", 1)
        for ready in (plan.a_ready_ns, plan.b_ready_ns):
            _integer(ready, "ready_ns")
            if ready < decision_ns:
                return Swap(pair, workload, "before_decision")
    if ab.shape != ba.shape:
        return Swap(pair, workload, "shape_mismatch")
    if abs(ab.work_ns - ba.work_ns) > work_tolerance_ns:
        return Swap(pair, workload, "work_mismatch")

    bounds = (a.bounds(ab.a_ready_ns), a.bounds(ba.a_ready_ns),
              b.bounds(ba.b_ready_ns), b.bounds(ab.b_ready_ns))
    if any(lo != hi for lo, hi in bounds):
        return Swap(pair, workload, "ambiguous", bounds)
    ae, al, be, bl = (lo for lo, _ in bounds)
    if max(ae, al) > a.remaining or max(be, bl) > b.remaining:
        reason = "expired"
    elif max(ae, al) == a.remaining or max(be, bl) == b.remaining:
        reason = "buffer_end"
    elif ae > al or be > bl:
        reason = "inverted"
    elif ae == al or be == bl:
        reason = "same_tick"
    else:
        reason = "supported"
    return Swap(pair, workload, reason, bounds)


def support_level(swaps: Iterable[Swap]) -> str:
    """Maximum identifiable test for any single matched pair in the input.

    'reversal' means the timing permits a test, not that preferences reverse.
    Each workload must have one consistent estimate per pair. Conflicting
    duplicate records invalidate that context. Keep the input rows for audit.
    """
    contexts = {}
    for swap in swaps:
        pair, slots = swap.pair, swap.slots
        if pair[0].key > pair[1].key:
            pair = pair[::-1]
            if slots is not None:
                slots = slots[2:] + slots[:2]
        by_load = contexts.setdefault(pair, {})
        if by_load.setdefault(swap.workload, slots) != slots:
            by_load[swap.workload] = None
    n = max((len(set(by_load.values()) - {None}) for by_load in contexts.values()),
            default=0)
    return "reversal" if n >= 2 else "scalar" if n == 1 else "none"
