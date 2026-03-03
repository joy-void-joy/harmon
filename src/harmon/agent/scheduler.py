"""Scheduler for timed agent actions.

Owns all async timing state: debounce windows, scheduled messages,
reminders, delayed replies, and the wake/sleep mechanism. AgentSession
delegates timing coordination here so its own state stays minimal.
"""

import asyncio
import logging
from datetime import datetime
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field

from harmon.agent.models import Message

logger = logging.getLogger(__name__)

SendCallback = Callable[[str], Awaitable[None]]
AdvanceReadCallback = Callable[[], None]


class _PendingReminder(BaseModel):
    """A scheduled self-prompt."""

    task: asyncio.Task[None]
    label: str
    fire_at: float = Field(description="loop.time() when reminder fires")

    class Config:
        arbitrary_types_allowed = True


class Scheduler:
    """Manages all timed actions for an agent session.

    All scheduling methods are non-blocking and return immediately.
    Only ``sleep()`` blocks — it waits for a wake event or timeout.
    """

    def __init__(
        self,
        *,
        send: SendCallback,
        ideas: list[str],
        transcript: list[Message],
        advance_read: AdvanceReadCallback | None = None,
    ) -> None:
        self._send = send
        self._ideas = ideas
        self._transcript = transcript
        self._advance_read = advance_read

        # Wake mechanism
        self._wake: asyncio.Event = asyncio.Event()
        self._wake_reason: str | None = None

        # Debounce (controls wake timing; messages live in transcript)
        self._debounce_task: asyncio.Task[None] | None = None
        self._debounce_event: asyncio.Event = asyncio.Event()

        # Scheduled message
        self._scheduled_msg_task: asyncio.Task[None] | None = None
        self._scheduled_msg: str | None = None
        self._scheduled_msg_fire_at: float | None = None

        # Reminders
        self._reminders: list[_PendingReminder] = []
        self._fired_reminder_labels: list[str] = []

        # Delayed replies
        self._pending_replies: list[tuple[asyncio.Task[None], str]] = []

        # Meta-before-sleep flag
        self.meta_recorded: bool = False

    # ------------------------------------------------------------------
    # Wake / Sleep
    # ------------------------------------------------------------------

    def wake(self, reason: str) -> None:
        """Wake the sleep tool with a reason."""
        self._wake_reason = reason
        self._wake.set()

    def consume_wake(self) -> None:
        """Clear a pending wake event after the agent has read its cause."""
        self._wake.clear()
        self._wake_reason = None

    async def sleep(self, seconds: int) -> dict[str, Any]:
        """Block until timer expires or a wake event fires.

        Debounce persists across sleep cycles — if active, messages
        extend the quiet window and the next sleep waits for it.

        Returns a context dict with ``reason`` and scheduling state.
        """
        if self._wake.is_set():
            # Already have a pending wake — return immediately
            pass
        else:
            self._wake_reason = None
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=seconds)
            except asyncio.TimeoutError:
                self._wake_reason = "timer"

        self._wake.clear()

        return self._build_sleep_result()

    def _build_sleep_result(self) -> dict[str, Any]:
        """Build the minimal wake result — just reason + fired reminders."""
        result: dict[str, Any] = {
            "reason": self._wake_reason or "timer",
        }

        # Fired reminders (cleared after reporting — first caller wins)
        if self._fired_reminder_labels:
            result["fired_reminders"] = list(self._fired_reminder_labels)
            self._fired_reminder_labels.clear()

        return result

    # ------------------------------------------------------------------
    # Debounce
    # ------------------------------------------------------------------

    @property
    def debounce_active(self) -> bool:
        """Whether a debounce window is currently open."""
        return self._debounce_task is not None and not self._debounce_task.done()

    @property
    def wake_pending(self) -> bool:
        """Whether a wake event is already queued (sleep would return immediately)."""
        return self._wake.is_set()

    def start_debounce(
        self,
        initial_seconds: int,
        quiet_seconds: int,
        *,
        wake_on_empty: bool = False,
    ) -> None:
        """Start a debounce window. Replaces any existing window.

        Controls wake timing only — messages always go to the transcript
        and are readable via ``context`` regardless of debounce state.

        Phase 1 (initial): Wait up to ``initial_seconds`` for the first
        message or typing event.  If nothing arrives: wake immediately
        when ``wake_on_empty`` is True, otherwise silently deactivate.
        Phase 2 (quiet): Once activity is detected, wait ``quiet_seconds``
        after each event.  Wake when the quiet period elapses.
        """
        if self._debounce_task and not self._debounce_task.done():
            self._debounce_task.cancel()
        self._debounce_event.clear()

        # If a wake is already pending from a recent message, absorb it:
        # clear the wake so sleep() won't return immediately, and
        # pre-trigger the debounce event so it skips phase 1 (initial
        # wait) and goes directly to phase 2 (quiet period).
        if self._wake.is_set():
            self._wake.clear()
            self._wake_reason = None
            self._debounce_event.set()

        self._debounce_task = asyncio.create_task(
            self._run_debounce(initial_seconds, quiet_seconds, wake_on_empty)
        )

    def extend_debounce(self) -> None:
        """Signal activity (message or typing) to reset the quiet timer."""
        if self.debounce_active:
            self._debounce_event.set()

    async def _run_debounce(
        self, initial_seconds: int, quiet_seconds: int, wake_on_empty: bool
    ) -> None:
        """Debounce timer: initial wait for activity, then quiet-period loop."""
        try:
            # Phase 1: wait for first activity (message or typing).
            # Don't clear the event — extend_debounce may have set it
            # between start_debounce and this coroutine starting.
            try:
                await asyncio.wait_for(
                    self._debounce_event.wait(), timeout=initial_seconds
                )
            except asyncio.TimeoutError:
                if wake_on_empty:
                    self.wake("timer")
                return

            # Phase 2: quiet-period loop (reset on each new event)
            while True:
                self._debounce_event.clear()
                try:
                    await asyncio.wait_for(
                        self._debounce_event.wait(), timeout=quiet_seconds
                    )
                except asyncio.TimeoutError:
                    break
            self.wake("user_message")
        except asyncio.CancelledError:
            pass

    # ------------------------------------------------------------------
    # Scheduled message
    # ------------------------------------------------------------------

    def start_scheduled_message(self, message: str, delay: int) -> None:
        """Schedule a message. Replaces any existing one."""
        self.cancel_scheduled_message()
        self._scheduled_msg = message
        self._scheduled_msg_fire_at = asyncio.get_running_loop().time() + delay
        self._scheduled_msg_task = asyncio.create_task(
            self._run_scheduled_message(message, delay)
        )

    def cancel_scheduled_message(self) -> None:
        """Cancel the pending scheduled message, saving it as an idea."""
        if self._scheduled_msg_task and not self._scheduled_msg_task.done():
            self._scheduled_msg_task.cancel()
            if self._scheduled_msg:
                self._ideas.append(self._scheduled_msg)
        self._scheduled_msg = None
        self._scheduled_msg_fire_at = None
        self._scheduled_msg_task = None

    async def _run_scheduled_message(self, message: str, delay: int) -> None:
        """Scheduled message coroutine. Sends message but does NOT wake the agent."""
        try:
            await asyncio.sleep(delay)
            await self._send(message)
            self._transcript.append(
                Message(
                    role="assistant",
                    content=message,
                    timestamp=datetime.now().isoformat(),
                )
            )
            if self._advance_read:
                self._advance_read()
            self._scheduled_msg = None
            self._scheduled_msg_fire_at = None
            self._scheduled_msg_task = None
        except asyncio.CancelledError:
            pass

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    def add_reminder(self, label: str, delay: int) -> None:
        """Schedule a self-prompt reminder."""
        fire_at = asyncio.get_running_loop().time() + delay
        task = asyncio.create_task(self._run_reminder(label, delay))
        self._reminders.append(
            _PendingReminder(task=task, label=label, fire_at=fire_at)
        )

    async def _run_reminder(self, label: str, delay: int) -> None:
        """Reminder coroutine. Records label and wakes agent."""
        try:
            await asyncio.sleep(delay)
            self._fired_reminder_labels.append(label)
            self.wake("reminder")
            self._reminders = [r for r in self._reminders if not r.task.done()]
        except asyncio.CancelledError:
            pass

    # ------------------------------------------------------------------
    # Delayed replies
    # ------------------------------------------------------------------

    def add_reply(self, message: str, delay: int) -> None:
        """Schedule a delayed reply to the user."""
        task = asyncio.create_task(self._run_reply(message, delay))
        self._pending_replies.append((task, message))

    def cancel_replies(self) -> None:
        """Cancel all pending delayed replies, saving them as ideas."""
        for task, message in self._pending_replies:
            if not task.done():
                task.cancel()
                self._ideas.append(message)
        self._pending_replies.clear()

    async def _run_reply(self, message: str, delay: int) -> None:
        """Delayed reply coroutine."""
        try:
            await asyncio.sleep(delay)
            await self._send(message)
            self._transcript.append(
                Message(
                    role="assistant",
                    content=message,
                    timestamp=datetime.now().isoformat(),
                )
            )
            if self._advance_read:
                self._advance_read()
            # Clean up completed tasks
            self._pending_replies = [
                (t, m) for t, m in self._pending_replies if not t.done()
            ]
        except asyncio.CancelledError:
            pass

    # ------------------------------------------------------------------
    # Combined cancel (called by session on events)
    # ------------------------------------------------------------------

    def on_user_message(self) -> None:
        """Cancel scheduled message + pending replies on user message."""
        self.cancel_scheduled_message()
        self.cancel_replies()

    def on_agent_reply(self) -> None:
        """Cancel scheduled message on agent's own reply and require new meta."""
        self.cancel_scheduled_message()
        self.meta_recorded = False

    # ------------------------------------------------------------------
    # Context state
    # ------------------------------------------------------------------

    def get_state(self) -> dict[str, Any]:
        """Return scheduling state for the context tool."""
        loop = asyncio.get_running_loop()
        now = loop.time()

        state: dict[str, Any] = {}

        if self._scheduled_msg_task and not self._scheduled_msg_task.done():
            remaining = max(0, int((self._scheduled_msg_fire_at or now) - now))
            state["scheduled_message"] = {
                "message": self._scheduled_msg,
                "remaining_seconds": remaining,
            }

        active_reminders = [r for r in self._reminders if not r.task.done()]
        self._reminders = active_reminders
        if active_reminders:
            state["pending_reminders"] = [
                {
                    "label": r.label,
                    "remaining_seconds": max(0, int(r.fire_at - now)),
                }
                for r in active_reminders
            ]

        state["debounce_active"] = self.debounce_active

        return state
