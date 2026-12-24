"""Combined source-linked atomic strategy library."""
from __future__ import annotations

from .cn_strategies import CN_STRATEGIES
from .global_strategies import GLOBAL_STRATEGIES

CHANNEL_STRATEGIES = {**CN_STRATEGIES, **GLOBAL_STRATEGIES}
