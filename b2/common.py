from pathlib import Path
from b1.common import manifest as previous
from caia.probe import digest


def manifest():
    result = previous()
    result["b2_sources"] = {str(p):digest(p) for p in sorted(Path("b2").glob("*.py"))}
    return result
