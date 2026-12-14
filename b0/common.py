"""Manifest extension. Calls the existing environment inspector in read-only mode."""
from pathlib import Path
from caia.probe import digest, manifest


def provenance():
    meta = manifest()
    meta["b0_sources"] = {str(p): digest(p) for p in sorted(Path("b0").glob("*.py"))}
    return meta
