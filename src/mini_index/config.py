"""Engine configuration. Small on purpose: three knobs that matter."""

from __future__ import annotations

import logging
from dataclasses import dataclass


@dataclass
class EngineConfig:
    # Entries per block in the sorted index before it splits.
    sorted_block_size: int = 64
    # Planner falls back to a full scan when an index is estimated to
    # touch at least this fraction of the table (index bookkeeping
    # stops paying for itself past roughly half the rows).
    scan_threshold: float = 0.5
    log_level: int = logging.WARNING

    def __post_init__(self) -> None:
        if self.sorted_block_size < 4:
            raise ValueError("sorted_block_size must be >= 4")
        if not 0.0 < self.scan_threshold <= 1.0:
            raise ValueError("scan_threshold must be in (0, 1]")


def get_logger(config: EngineConfig) -> logging.Logger:
    logger = logging.getLogger("mini_index")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s mini_index: %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(config.log_level)
    return logger
