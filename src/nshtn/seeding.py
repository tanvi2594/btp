"""Named random streams derived from one root seed.

Each stochastic component draws from its own stream, keyed by name, so adding a
component never shifts the draws of the others. Streams are derived with
``numpy.random.SeedSequence`` from ``(root_seed, stable_hash(name))``.
"""

from __future__ import annotations

import hashlib

import numpy as np


def stable_hash(name: str) -> int:
    """A platform- and process-independent 64-bit hash of ``name``."""
    return int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:8], "big")


class Streams:
    def __init__(self, root_seed: int, namespace: str = "") -> None:
        if root_seed < 0:
            raise ValueError("root_seed must be non-negative")
        self.root_seed = root_seed
        self.namespace = namespace
        self._streams: dict[str, np.random.Generator] = {}

    def _key(self, name: str) -> str:
        return f"{self.namespace}/{name}" if self.namespace else name

    def get(self, name: str) -> np.random.Generator:
        """The generator for ``name``; repeated calls return the same object."""
        key = self._key(name)
        if key not in self._streams:
            seq = np.random.SeedSequence([self.root_seed, stable_hash(key)])
            self._streams[key] = np.random.Generator(np.random.PCG64(seq))
        return self._streams[key]

    def child(self, namespace: str) -> Streams:
        """Independent streams for a sub-component (e.g. one instance in a batch)."""
        return Streams(self.root_seed, self._key(namespace))

    def int_seed(self, name: str) -> int:
        """A deterministic 31-bit integer seed, for libraries that take ints (CP-SAT)."""
        seq = np.random.SeedSequence([self.root_seed, stable_hash(self._key(name))])
        return int(seq.generate_state(1, dtype=np.uint32)[0] & 0x7FFFFFFF)
