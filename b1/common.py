from pathlib import Path
from b0.common import provenance
from caia.probe import digest


def manifest():
    m = provenance()
    m["b1_sources"] = {str(k):digest(k) for k in sorted(Path("b1").glob("*.py"))}
    return m
