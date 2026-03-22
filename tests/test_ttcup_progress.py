from __future__ import annotations

import io

from app.collectors.ttcup.progress import TerminalProgress


class _TTYBuffer(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_terminal_progress_renders_interactive_bar() -> None:
    stream = _TTYBuffer()
    progress = TerminalProgress(stream=stream, enabled=True)

    progress.start_phase("Listing pages", 2)
    progress.advance(detail="16.03.2026")
    progress.finish_phase(detail="saved 1", complete=False)

    rendered = stream.getvalue()

    assert "\rListing pages [" in rendered
    assert "1/2" in rendered
    assert "16.03.2026" in rendered
    assert "saved 1" in rendered
    assert rendered.endswith("\n")
