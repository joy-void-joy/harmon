"""Tests for TraceLogger entry-based indexing."""

from pathlib import Path

from harmon.lib.trace import TraceEntry, TraceLogger


class TestTraceEntry:
    def test_creation(self) -> None:
        entry = TraceEntry(index=0, timestamp="2026-01-01T00:00:00", content="# Header")
        assert entry.index == 0
        assert entry.content == "# Header"


class TestTraceLoggerEntries:
    def test_initial_entry(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        assert len(logger.entries) == 1
        assert logger.entries[0].index == 0
        assert "Trace: Test" in logger.entries[0].content

    def test_log_text_creates_entry(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("hello world", heading="Greeting")
        assert len(logger.entries) == 2
        assert logger.entries[1].index == 1
        assert "Greeting" in logger.entries[1].content
        assert "hello world" in logger.entries[1].content

    def test_log_text_without_heading(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("plain text")
        assert len(logger.entries) == 2
        assert "plain text" in logger.entries[1].content

    def test_entries_and_lines_grow_together(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("first")
        logger.log_text("second")
        logger.log_text("third")
        assert len(logger.entries) == 4  # header + 3
        # Header creates 2 lines (title + generated) but 1 entry (combined)
        assert len(logger.lines) == 5  # 2 header lines + 3 texts

    def test_read_entries_full(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("a")
        logger.log_text("b")
        entries = logger.read_entries()
        assert len(entries) == 3  # header + 2

    def test_read_entries_slice(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("a")
        logger.log_text("b")
        logger.log_text("c")
        entries = logger.read_entries(after_n=1, before_n=3)
        assert len(entries) == 2
        assert entries[0].index == 1
        assert entries[1].index == 2

    def test_read_entries_negative_index(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("a")
        logger.log_text("b")
        logger.log_text("c")
        entries = logger.read_entries(after_n=-2)
        assert len(entries) == 2

    def test_read_entries_empty_range(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        entries = logger.read_entries(after_n=5, before_n=10)
        assert entries == []

    def test_entry_timestamps_are_set(self) -> None:
        logger = TraceLogger(trace_path=Path("/tmp/test.md"), title="Test")
        logger.log_text("hello")
        assert logger.entries[1].timestamp != ""

    def test_save_still_works(self, tmp_path: Path) -> None:
        trace_file = tmp_path / "trace.md"
        logger = TraceLogger(trace_path=trace_file, title="Test")
        logger.log_text("content")
        saved = logger.save()
        assert saved.exists()
        text = saved.read_text()
        assert "content" in text
