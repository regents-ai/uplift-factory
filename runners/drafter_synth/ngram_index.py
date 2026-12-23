"""Zero-cost prompt & response n-gram speculative lookup index (`look2x15`).

Directly ported and generalized from `inkling-selfspec`'s `NgramIndex`:
maintains rolling n-gram tables for `n in [max_n .. min_n]` (default 4..2)
pointing to the most recent occurrence in the prompt + generated prefix so
repetitive spans (code identifiers, JSON keys, Markdown headings, multi-turn
copies) draft up to `max_draft_len` (default 15) tokens in ~0.0 ms with
zero extra VRAM and zero training.
"""

from __future__ import annotations

from collections.abc import Sequence


class NgramIndex:
    """Rolling prompt + generation n-gram lookup drafter."""

    def __init__(
        self,
        tokens: Sequence[int] = (),
        *,
        min_n: int = 2,
        max_n: int = 4,
        max_draft_len: int = 15,
    ) -> None:
        if min_n < 1 or max_n < min_n:
            raise ValueError(f"invalid n-gram range: min_n={min_n}, max_n={max_n}")
        if max_draft_len < 1:
            raise ValueError(f"max_draft_len must be >= 1, got {max_draft_len}")
        self.min_n = min_n
        self.max_n = max_n
        self.max_draft_len = max_draft_len
        self.tokens: list[int] = []
        self._tables: dict[int, dict[tuple[int, ...], int]] = {
            n: {} for n in range(min_n, max_n + 1)
        }
        if tokens:
            self.extend(tokens)

    def append(self, token: int) -> None:
        """Append one accepted token and index all ending n-grams up to the prior position."""
        tok = int(token)
        # Index n-grams that end BEFORE the newly appended token so every stored
        # pointer has at least 1 continuation token available at `pos + 1`.
        self.tokens.append(tok)
        end_idx = len(self.tokens) - 2
        if end_idx < 0:
            return
        for n in range(self.min_n, self.max_n + 1):
            start = end_idx - n + 1
            if start >= 0:
                key = tuple(self.tokens[start : end_idx + 1])
                self._tables[n][key] = end_idx + 1  # index of first continuation token

    def extend(self, tokens: Sequence[int]) -> None:
        for tok in tokens:
            self.append(tok)

    def propose(self, max_len: int | None = None) -> list[int]:
        """Return up to `max_len` continuation tokens matching the longest suffix n-gram."""
        limit = self.max_draft_len if max_len is None else min(self.max_draft_len, max_len)
        if limit <= 0:
            return []
        cur_len = len(self.tokens)
        for n in range(self.max_n, self.min_n - 1, -1):
            if cur_len < n:
                continue
            key = tuple(self.tokens[cur_len - n : cur_len])
            cont_pos = self._tables[n].get(key)
            if cont_pos is None:
                continue
            # Never copy past the current prefix boundary (avoid reading future unverified slots)
            avail = min(limit, cur_len - cont_pos)
            if avail > 0:
                return self.tokens[cont_pos : cont_pos + avail]
        return []
