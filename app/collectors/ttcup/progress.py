from __future__ import annotations

import shutil
import sys
import time
from typing import TextIO


class TerminalProgress:
    def __init__(
        self,
        *,
        stream: TextIO | None = None,
        enabled: bool | None = None,
    ) -> None:
        resolved_stream = stream or sys.stderr
        resolved_enabled = bool(getattr(resolved_stream, "isatty", lambda: False)()) if enabled is None else enabled

        self._stream = resolved_stream
        self._enabled = resolved_enabled
        self._interactive = resolved_enabled and bool(getattr(resolved_stream, "isatty", lambda: False)())
        self._phase: str | None = None
        self._total = 0
        self._completed = 0
        self._started_at = 0.0
        self._last_line_length = 0

    def start_phase(self, phase: str, total: int) -> None:
        if not self._enabled:
            return

        self._phase = phase
        self._total = max(total, 0)
        self._completed = 0
        self._started_at = time.monotonic()
        self._render()

    def advance(self, *, detail: str | None = None, increment: int = 1) -> None:
        if not self._enabled or self._phase is None:
            return

        self._completed = min(self._completed + max(increment, 0), self._total)
        self._render(detail=detail)

    def finish_phase(
        self,
        *,
        detail: str | None = None,
        complete: bool = True,
    ) -> None:
        if not self._enabled or self._phase is None:
            self._reset()
            return

        if complete:
            self._completed = max(self._completed, self._total)
        self._render(detail=detail)

        if self._interactive:
            self._stream.write("\n")
            self._stream.flush()

        self._reset()

    def note(self, message: str) -> None:
        if not self._enabled:
            return

        if self._interactive and self._phase is not None:
            self._stream.write("\n")

        self._stream.write(message.rstrip() + "\n")
        self._stream.flush()

        if self._interactive and self._phase is not None:
            self._last_line_length = 0
            self._render()

    def _reset(self) -> None:
        self._phase = None
        self._total = 0
        self._completed = 0
        self._started_at = 0.0
        self._last_line_length = 0

    def _render(self, *, detail: str | None = None) -> None:
        if self._phase is None:
            return

        progress_ratio = 1.0 if self._total == 0 else self._completed / self._total
        percent = int(progress_ratio * 100)
        bar_width = 24 if self._interactive else 12
        filled = bar_width if self._total == 0 else round(progress_ratio * bar_width)
        bar = "#" * filled + "-" * (bar_width - filled)
        elapsed_seconds = int(max(time.monotonic() - self._started_at, 0))

        parts = [
            self._phase,
            f"[{bar}]",
            f"{self._completed}/{self._total}",
            f"{percent:>3}%",
        ]
        if elapsed_seconds:
            parts.append(f"{elapsed_seconds}s")
        if detail:
            parts.append(detail)

        line = self._truncate(" ".join(parts))
        if self._interactive:
            padding = max(self._last_line_length - len(line), 0)
            self._stream.write("\r" + line + (" " * padding))
            self._stream.flush()
            self._last_line_length = len(line)
            return

        self._stream.write(line + "\n")
        self._stream.flush()

    def _truncate(self, value: str) -> str:
        width = max(shutil.get_terminal_size(fallback=(100, 20)).columns - 1, 20)
        if len(value) <= width:
            return value
        return value[: width - 3] + "..."
