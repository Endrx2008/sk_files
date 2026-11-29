# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""How much the model is given, by size. A small model fed a whole folder tree loses track of the
task; a big one fed only file names writes poor files. So every limit below depends on the tier."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Budget:
    tier: str              # "small" | "medium" | "large"
    num_ctx: int           # context window asked of Ollama
    num_predict: int       # longest answer (tokens)
    max_entries: int       # names shown in the folder snapshot
    max_depth: int         # subfolder levels in the snapshot (when the Subfolders flag is on)
    max_read_chars: int    # characters of one file given to the model
    max_editor_chars: int  # characters of the file open in the editor put in every turn
    max_search_hits: int   # search results given back to the model
    lookup_rounds: int     # times the model may read/search/list before its final answer
    max_actions: int       # actions accepted in one answer
    memory_hits: int       # notes taken from SKAI_ Memory
    history_turns: int     # earlier exchanges kept (plain replies only)


SMALL = Budget("small", 4096, 1024, 40, 1, 1500, 1200, 8, 1, 3, 1, 2)
MEDIUM = Budget("medium", 8192, 2048, 150, 2, 6000, 4000, 20, 2, 5, 2, 4)
LARGE = Budget("large", 16384, 4096, 400, 4, 12000, 8000, 40, 3, 10, 3, 6)


def for_parameters(parameters: float) -> Budget:
    """< 4B small, 4B-10B medium, >= 10B large. Unknown size (0) counts as small: safer."""
    billions = parameters / 1e9
    if billions >= 10:
        return LARGE
    if billions >= 4:
        return MEDIUM
    return SMALL
