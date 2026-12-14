"""Fixed 20 Hz controller for simulated LIBERO clients."""
PERIOD = 50_000_000
WINDOW = 5
TTL = WINDOW * PERIOD


def fallback(last):
    """Zero relative pose command. Keep sending the most recent gripper input."""
    return [0.0] * 6 + [float(last[6])]


def accept(sequence, expected, ready_ns, capture_ns):
    """A superseded or late reply cannot overwrite the current buffer."""
    return sequence == expected and capture_ns <= ready_ns < capture_ns + TTL


def select(old, new, j, latch, last):
    """old is the previous ten-command chunk, or None after a missed grant."""
    if j < 0 or j >= WINDOW:
        raise ValueError("outside execution window")
    if new is not None and latch is not None and j >= latch:
        return "new", new[j]
    if old is not None:
        return "old", old[WINDOW+j]
    return "fallback", fallback(last)
