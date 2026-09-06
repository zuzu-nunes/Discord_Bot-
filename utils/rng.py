"""Per-cog random number generators to prevent cross-game state pollution.

Why this matters:
All Python code using ``random.xxx()`` shares a single global Mersenne Twister
instance.  That means a music queue shuffle, a trivia answer shuffle, and a
cosmetic flavor-text roll all shift the internal state used by the next gambling
outcome.  In practice this creates subtle cross-cog and cross-game correlations
that violate the expectation of independent randomness.

The fix is simple: each cog (and each utility module that needs randomness) gets
its own ``random.Random()`` instance seeded from ``os.urandom(32)``.  This
guarantees that one cog's random draws never influence another cog's outcomes,
while preserving the same statistical properties of the Mersenne Twister PRNG.
"""

import os
import random


def create_rng() -> random.Random:
    """Create an independently-seeded Random instance.

    Seeded from 32 bytes of OS entropy so each instance starts from a
    unique, unpredictable state.
    """
    return random.Random(os.urandom(32))
