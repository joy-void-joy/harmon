"""Tests for tool input models."""

import pytest
from pydantic import ValidationError

from harmon.agent.models import (
    ContextInput,
    DebounceInput,
    IdeasInput,
    ReadNotesInput,
    ReadTraceInput,
    RemindInput,
    ScheduleMessageInput,
    SleepInput,
)


class TestDebounceInput:
    def test_defaults(self) -> None:
        inp = DebounceInput()
        assert inp.initial_seconds == 5
        assert inp.quiet_seconds == 3

    def test_custom(self) -> None:
        inp = DebounceInput(initial_seconds=10, quiet_seconds=5)
        assert inp.initial_seconds == 10
        assert inp.quiet_seconds == 5

    def test_rejects_zero_initial(self) -> None:
        with pytest.raises(ValidationError):
            DebounceInput(initial_seconds=0)

    def test_rejects_zero_quiet(self) -> None:
        with pytest.raises(ValidationError):
            DebounceInput(quiet_seconds=0)


class TestSleepInput:
    def test_valid(self) -> None:
        inp = SleepInput(seconds=30)
        assert inp.seconds == 30

    def test_rejects_zero(self) -> None:
        with pytest.raises(ValidationError):
            SleepInput(seconds=0)


class TestScheduleMessageInput:
    def test_valid(self) -> None:
        inp = ScheduleMessageInput(message="hey", delay_seconds=60)
        assert inp.message == "hey"
        assert inp.delay_seconds == 60

    def test_rejects_zero_delay(self) -> None:
        with pytest.raises(ValidationError):
            ScheduleMessageInput(message="hey", delay_seconds=0)

    def test_rejects_missing_message(self) -> None:
        with pytest.raises(ValidationError):
            ScheduleMessageInput(delay_seconds=10)  # type: ignore[call-arg]


class TestRemindInput:
    def test_valid(self) -> None:
        inp = RemindInput(label="check homework", delay_seconds=300)
        assert inp.label == "check homework"
        assert inp.delay_seconds == 300

    def test_rejects_zero_delay(self) -> None:
        with pytest.raises(ValidationError):
            RemindInput(label="x", delay_seconds=0)


class TestContextInput:
    def test_empty_model(self) -> None:
        inp = ContextInput()
        assert isinstance(inp, ContextInput)


class TestReadNotesInput:
    def test_defaults(self) -> None:
        inp = ReadNotesInput()
        assert inp.last_n == 5

    def test_custom(self) -> None:
        inp = ReadNotesInput(last_n=10)
        assert inp.last_n == 10

    def test_rejects_zero(self) -> None:
        with pytest.raises(ValidationError):
            ReadNotesInput(last_n=0)

    def test_rejects_over_max(self) -> None:
        with pytest.raises(ValidationError):
            ReadNotesInput(last_n=51)


class TestReadTraceInput:
    def test_defaults(self) -> None:
        inp = ReadTraceInput()
        assert inp.after_n is None
        assert inp.before_n is None

    def test_with_values(self) -> None:
        inp = ReadTraceInput(after_n=-10, before_n=5)
        assert inp.after_n == -10
        assert inp.before_n == 5


class TestIdeasInputSet:
    def test_set_action(self) -> None:
        inp = IdeasInput(action="set", ideas=["a", "b", "c"])
        assert inp.action == "set"
        assert inp.ideas == ["a", "b", "c"]

    def test_set_empty_list(self) -> None:
        inp = IdeasInput(action="set", ideas=[])
        assert inp.ideas == []

    def test_add_still_works(self) -> None:
        inp = IdeasInput(action="add", content="hello")
        assert inp.action == "add"
        assert inp.content == "hello"
