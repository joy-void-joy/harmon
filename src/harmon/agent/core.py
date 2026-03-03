"""Agent session manager for coaching conversations.

Uses the Claude Agent SDK streaming input mode. Each user gets a
long-lived AgentSession backed by an async generator message queue.

The agent communicates ONLY through the ``reply`` and ``schedule_message``
tools. Text output and thinking are private — captured by TraceLogger
for the feedback loop.
"""

import asyncio
import json
import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from pydantic import ValidationError

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ContentBlock,
    HookMatcher,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    UserMessage,
    create_sdk_mcp_server,
    tool,
)
from claude_agent_sdk.types import HookContext, SyncHookJSONOutput

from harmon.agent.config import settings
from harmon.agent.models import (
    AttachmentInfo,
    ContextInput,
    DebounceInput,
    IdeasInput,
    Message,
    NotesInput,
    ReadTraceInput,
    ReadTranscriptInput,
    MetaInput,
    RemindInput,
    ReplyInput,
    ScheduleMessageInput,
    SleepInput,
)
from harmon.agent.prompts import build_system_prompt
from harmon.agent.scheduler import Scheduler
from harmon.lib.trace import TraceLogger, print_block

logger = logging.getLogger(__name__)

OBSERVER_SYSTEM_PROMPT = """\
You are a background observer for a conversation agent. You receive \
new transcript messages and maintain structured notes that the main \
agent uses for context.

Each turn, you receive: new messages, your current notes, and the \
current ideas list. Update your notes based on what changed.

Maintain these notes (use the notes tool with these keys):
- **themes**: Key themes being explored (comma-separated)
- **user_state**: User's current emotional/mental state (one sentence)
- **phase**: Conversation phase — opening, exploring, deepening, closing
- **explored**: What has been covered so far (comma-separated)
- **unexplored**: Threads worth exploring that haven't been touched
- **suggestion**: What the main agent should consider doing next

Keep each note concise — one to three sentences max. Update only what \
changed. Incorporate parked ideas into your suggestions when relevant.\
"""

TRACES_PATH = Path("./notes/traces")

SendCallback = Callable[[str], Awaitable[None]]
PersistCallback = Callable[[list[Message]], Awaitable[None]]
TypingCallback = Callable[[], Any]


def _mcp_error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "is_error": True}


def _mcp_ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _format_message(
    msg: Message, now: datetime, display_name: str = ""
) -> dict[str, Any]:
    """Format a transcript message for tool results."""
    item: dict[str, Any] = {"role": msg.role}
    if msg.role == "user" and display_name:
        item["name"] = display_name
    item["content"] = msg.content
    try:
        msg_time = datetime.fromisoformat(msg.timestamp)
        item["ago_seconds"] = int((now - msg_time).total_seconds())
    except ValueError:
        item["timestamp"] = msg.timestamp
    if msg.typing_duration_seconds is not None:
        item["typing_duration_seconds"] = msg.typing_duration_seconds
    if msg.attachments:
        item["attachments"] = [
            {
                "filename": a.filename,
                "content_type": a.content_type,
                "size": a.size,
                "path": a.path,
            }
            for a in msg.attachments
        ]
    return item


class AgentSession:
    """A long-lived coaching session for one user.

    Wraps ``ClaudeSDKClient`` with an async generator message queue.
    Tools are closures bound to this session's state.
    """

    def __init__(
        self,
        *,
        user_id: str,
        session_id: str,
        display_name: str = "",
        on_send: SendCallback,
        on_persist: PersistCallback | None = None,
        on_typing: TypingCallback | None = None,
    ) -> None:
        self.user_id = user_id
        self.session_id = session_id
        self.display_name = display_name
        self.on_send = on_send
        self.on_persist = on_persist
        self.on_typing = on_typing

        self._running = False
        self._task: asyncio.Task[None] | None = None

        # Attachment temp directory (auto-cleaned on session end)
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="harmon_")
        self.tmp_path = Path(self._tmp_dir.name)

        # Per-session state (tools read/write these)
        self.transcript: list[Message] = []
        self.notes: dict[str, str] = {}
        self.ideas: list[str] = []

        # Pull-based message reading: tracks how far the agent has read
        self._last_read_index: int = 0

        # Trace
        trace_path = (
            TRACES_PATH
            / user_id
            / session_id
            / f"{datetime.now().strftime('%H%M%S')}.md"
        )
        self.trace_logger = TraceLogger(
            trace_path=trace_path,
            title=f"Session {session_id}",
        )

        # User typing state (set by environment, cleared on message send).
        # Discord fires on_typing every ~8-10s while user types;
        # indicators expire after 10s with no refresh.
        self._typing_start: datetime | None = None
        self._last_typing_event: float | None = None
        self._last_message_time: float | None = None
        self._user_typing = False

        # Typing indicator: shown during thinking and around message sends
        self._thinking_typing_ctx: Any = None

        # Suppress typing indicator during empty wake cycles (no unread messages).
        # Cleared when context reads unread user messages or reply sends.
        self._suppress_typing: bool = True

        # Track whether this turn had meaningful activity (unread messages or replies).
        # When false, meta is not required before sleep.
        self._turn_had_activity: bool = False

        self._message_count: int = 0
        self._replies_since_wake: int = 0
        self._last_reply_time: float | None = None

        # Scheduler owns all timing: debounce, scheduled messages, reminders, delayed
        # replies, and wake/sleep. Shares references to transcript and ideas.
        def advance_read() -> None:
            self._last_read_index = len(self.transcript)

        self.scheduler = Scheduler(
            send=self._send_with_typing,
            ideas=self.ideas,
            transcript=self.transcript,
            advance_read=advance_read,
        )

        # Background observer
        self._observer_task: asyncio.Task[None] | None = None
        self._observer_wake: asyncio.Event = asyncio.Event()
        self._observer_read_index: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @classmethod
    async def create(
        cls,
        *,
        user_id: str,
        session_id: str,
        display_name: str = "",
        on_send: SendCallback,
        on_persist: PersistCallback | None = None,
        on_typing: TypingCallback | None = None,
    ) -> "AgentSession":
        """Create and start a session."""
        session = cls(
            user_id=user_id,
            session_id=session_id,
            display_name=display_name,
            on_send=on_send,
            on_persist=on_persist,
            on_typing=on_typing,
        )
        session._running = True
        session._task = asyncio.create_task(session._run())
        return session

    # Discord typing indicators expire after 10s without refresh.
    _TYPING_STALE_SECONDS = 12

    @property
    def user_typing(self) -> bool:
        """Whether the user is actively typing (with staleness check)."""
        if not self._user_typing or self._last_typing_event is None:
            return False
        elapsed = asyncio.get_running_loop().time() - self._last_typing_event
        if elapsed > self._TYPING_STALE_SECONDS:
            self._user_typing = False
            return False
        return True

    def notify_typing(self) -> None:
        """Called by the environment when the user starts typing."""
        self._user_typing = True
        self._last_typing_event = asyncio.get_running_loop().time()
        if self._typing_start is None:
            self._typing_start = datetime.now()
        self.scheduler.extend_debounce()

    async def send_message(
        self,
        content: str,
        attachments: list[AttachmentInfo] | None = None,
    ) -> None:
        """Called when the user sends a Discord message.

        Messages go to the transcript only — the agent reads them via
        the ``context`` tool. Debounce controls wake timing but never
        blocks message visibility.
        """
        name = self.display_name or self.user_id
        print(f"👤 {name}: {content}")
        self._user_typing = False
        typing_start = self._typing_start
        self._typing_start = None
        self._last_message_time = asyncio.get_running_loop().time()
        self._message_count += 1

        # Cancel scheduled message + pending replies → ideas
        self.scheduler.on_user_message()

        # Compute typing duration
        typing_dur: int | None = None
        if typing_start:
            typing_dur = int((datetime.now() - typing_start).total_seconds())

        self.transcript.append(
            Message(
                role="user",
                content=content,
                timestamp=datetime.now().isoformat(),
                attachments=attachments or [],
                typing_duration_seconds=typing_dur,
            )
        )

        self._observer_wake.set()

        if self.scheduler.debounce_active:
            self.scheduler.extend_debounce()
        else:
            self.scheduler.wake("user_message")

    async def _persist(self) -> None:
        """Save transcript to disk via callback."""
        if self.on_persist:
            await self.on_persist(self.transcript)

    # ------------------------------------------------------------------
    # Typing indicator
    # ------------------------------------------------------------------

    async def _ensure_typing(self) -> None:
        """Start typing indicator if not already showing."""
        if self._thinking_typing_ctx is not None or self.on_typing is None:
            return
        self._thinking_typing_ctx = self.on_typing()
        await self._thinking_typing_ctx.__aenter__()

    async def _cancel_typing(self) -> None:
        """Stop typing indicator."""
        if self._thinking_typing_ctx is None:
            return
        try:
            await self._thinking_typing_ctx.__aexit__(None, None, None)
        except Exception:
            pass
        self._thinking_typing_ctx = None

    async def _send_with_typing(self, content: str) -> None:
        """Send a message, briefly showing typing indicator first."""
        await self._cancel_typing()
        if self.on_typing:
            async with self.on_typing():
                await self.on_send(content)
        else:
            await self.on_send(content)

    # ------------------------------------------------------------------
    # Agent loop
    # ------------------------------------------------------------------

    async def _message_generator(self):  # noqa: ANN204
        """Yield a single session-start turn, then block.

        All subsequent interaction happens through tool calls:
        sleep returns wake reasons, context reads messages.
        """
        name = self.display_name or self.user_id
        yield {
            "type": "user",
            "message": {
                "role": "user",
                "content": f"[Session started | user: {name}]",
            },
        }
        # Block indefinitely — agent runs on tool calls from here
        await asyncio.Event().wait()

    async def _run(self) -> None:
        tools = self._create_tools()
        server = create_sdk_mcp_server(
            name="messages",
            version="1.0.0",
            tools=tools,
        )

        async def read_guard(
            input_data: Any,
            _tool_use_id: str | None,
            _context: HookContext,
        ) -> SyncHookJSONOutput:
            tool_input = input_data.get("tool_input", {})
            file_path = tool_input.get("file_path", "")
            tmp_prefix = str(self.tmp_path)
            if not file_path.startswith(tmp_prefix):
                return SyncHookJSONOutput(
                    decision="block",
                    reason=f"Read restricted to attachments directory: {tmp_prefix}",
                )
            return SyncHookJSONOutput()

        async def reply_guard(
            input_data: Any,
            _tool_use_id: str | None,
            _context: HookContext,
        ) -> SyncHookJSONOutput:
            if input_data.get("hook_event_name") != "Stop":
                return SyncHookJSONOutput()
            if input_data.get("stop_hook_active"):
                return SyncHookJSONOutput()
            return SyncHookJSONOutput(
                decision="block",
                reason="You cannot end your turn. Use sleep to pause between turns.",
            )

        async def pending_message_guard(
            input_data: Any,
            _tool_use_id: str | None,
            _context: HookContext,
        ) -> SyncHookJSONOutput:
            """Block action tools when unread user messages exist."""
            tool_input = input_data.get("tool_input", {})
            if tool_input.get("force", False):
                return SyncHookJSONOutput()
            if tool_input.get("debounce_initial") is not None:
                return SyncHookJSONOutput()
            if self.scheduler.debounce_active:
                return SyncHookJSONOutput()
            if self.scheduler.wake_pending:
                return SyncHookJSONOutput()

            unread_count = sum(
                1
                for m in self.transcript[self._last_read_index :]
                if m.role == "user"
            )
            if not unread_count:
                return SyncHookJSONOutput()

            return SyncHookJSONOutput(
                decision="block",
                reason=(
                    f"Blocked — {unread_count} unread message(s). "
                    "Call context first."
                ),
            )

        async def meta_before_sleep(
            input_data: Any,
            _tool_use_id: str | None,
            _context: HookContext,
        ) -> SyncHookJSONOutput:
            if not self._turn_had_activity:
                return SyncHookJSONOutput()
            if not self.scheduler.meta_recorded:
                return SyncHookJSONOutput(
                    decision="block",
                    reason=(
                        "You must call meta before sleeping. "
                        "Assess your process this turn."
                    ),
                )
            return SyncHookJSONOutput()

        options = ClaudeAgentOptions(
            model=settings.model,
            system_prompt=build_system_prompt(self.user_id),
            max_thinking_tokens=settings.max_thinking_tokens or (128_000 - 1),
            permission_mode="bypassPermissions",
            mcp_servers={"messages": server},
            hooks={
                "PreToolUse": [
                    HookMatcher(matcher="Read", hooks=[read_guard]),
                    HookMatcher(
                        matcher="mcp__messages__sleep",
                        hooks=[pending_message_guard, meta_before_sleep],
                    ),
                    HookMatcher(
                        matcher="mcp__messages__schedule_message",
                        hooks=[pending_message_guard],
                    ),
                    HookMatcher(
                        matcher="mcp__messages__remind",
                        hooks=[pending_message_guard],
                    ),
                ],
                "Stop": [HookMatcher(hooks=[reply_guard])],
            },
            allowed_tools=[
                "Read",
                "mcp__messages__reply",
                "mcp__messages__debounce",
                "mcp__messages__sleep",
                "mcp__messages__schedule_message",
                "mcp__messages__remind",
                "mcp__messages__ideas",
                "mcp__messages__meta",
                "mcp__messages__read_transcript",
                "mcp__messages__read_trace",
                "mcp__messages__context",
            ],
            extra_args={"no-session-persistence": None},
        )

        try:
            self._observer_task = asyncio.create_task(self._run_observer())
            client = ClaudeSDKClient(options=options)
            await client.connect(self._message_generator())
            try:
                async for msg in client.receive_messages():
                    await self._handle_response(msg)
            finally:
                await client.disconnect()
        except asyncio.CancelledError:
            logger.info("Session %s cancelled", self.session_id)
        except Exception:
            logger.exception("Session %s crashed", self.session_id)
        finally:
            if self._observer_task:
                self._observer_task.cancel()
            await self._persist()
            self.trace_logger.save()
            self._tmp_dir.cleanup()

    async def _handle_response(self, msg: object) -> None:
        match msg:
            case AssistantMessage():
                for block in msg.content:
                    block_: ContentBlock = block  # type: ignore[assignment]
                    if isinstance(block_, (ThinkingBlock, TextBlock)):
                        if not self._suppress_typing:
                            await self._ensure_typing()
                    print_block(block_)
                    self.trace_logger.log_block(block_)
            case UserMessage():
                if isinstance(msg.content, list):
                    for block in msg.content:
                        block_: ContentBlock = block  # type: ignore[assignment]
                        print_block(block_)
                        self.trace_logger.log_block(block_)
            case ResultMessage():
                if msg.is_error:
                    logger.error("Agent error in %s: %s", self.session_id, msg.result)
            case SystemMessage():
                logger.debug("System [%s]: %s", msg.subtype, msg.data)

    # ------------------------------------------------------------------
    # Context builder (shared by sleep + context tools)
    # ------------------------------------------------------------------

    def _build_context(self, last_messages: int = 5) -> dict[str, Any]:
        """Build context state and advance the read pointer."""
        now = datetime.now()
        loop = asyncio.get_running_loop()
        name = self.display_name or self.user_id

        result: dict[str, Any] = {
            "time": now.strftime("%H:%M:%S"),
            "total_messages": len(self.transcript),
        }

        # Typing state
        result["user_typing"] = self.user_typing
        if self.user_typing and self._typing_start:
            result["user_typing_seconds"] = int(
                (now - self._typing_start).total_seconds()
            )
        elif self._last_typing_event is not None:
            result["last_typing_ago_seconds"] = int(
                loop.time() - self._last_typing_event
            )

        # Timing
        if self._last_message_time:
            result["last_message_ago_seconds"] = int(
                loop.time() - self._last_message_time
            )
        if self._last_reply_time:
            result["your_last_reply_ago_seconds"] = int(
                loop.time() - self._last_reply_time
            )
        result["replies_this_turn"] = self._replies_since_wake

        # Messages: read history and unread as separate lists, no overlap
        unread_start = self._last_read_index
        history_start = max(0, unread_start - last_messages)
        read_history = self.transcript[history_start:unread_start]
        unread = self.transcript[unread_start:]
        self._last_read_index = len(self.transcript)

        # Clear wake if we just read the user messages that caused it —
        # prevents sleep from returning immediately on a stale wake event.
        has_unread_user = any(m.role == "user" for m in unread)
        if has_unread_user:
            self._suppress_typing = False
            self._turn_had_activity = True
        if has_unread_user and not self.scheduler.debounce_active:
            self.scheduler.consume_wake()

        fmt = lambda m: _format_message(m, now, name)
        if read_history:
            result["messages"] = [fmt(m) for m in read_history]
        if unread:
            result["unread_messages"] = [fmt(m) for m in unread]

        if self.ideas:
            result["ideas"] = list(self.ideas)

        result.update(self.scheduler.get_state())
        if self.notes:
            result["notes"] = dict(self.notes)

        return result

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    def _create_tools(self) -> list[Any]:
        session = self

        # -- Communication tools -------------------------------------------

        @tool(
            "reply",
            "Send a message to the user. Text output and thinking "
            "don't reach them — this is the only way to communicate. "
            "One message is the default. Delayed messages cancel if "
            "the user speaks first (cancelled text becomes an idea). "
            "Sending also cancels any pending scheduled_message. "
            "Two uses for batching with delay_seconds: "
            "immediate reactions (e.g., 'oh' at 0s, 'yeah' at 2s) "
            "and follow-ups spaced across your sleep window "
            "(e.g., reply at 0s, a thread-pull at 40s, a different "
            "angle at 90s). The user can't see you sleeping — "
            "they just see silence. Fill it.",
            ReplyInput.model_json_schema(),
        )
        async def reply_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ReplyInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            # Block if there are unread user messages
            unread_count = sum(
                1
                for m in session.transcript[session._last_read_index :]
                if m.role == "user"
            )
            if unread_count:
                return _mcp_error(
                    f"Blocked — {unread_count} unread message(s). "
                    "Call context first."
                )

            sent = 0
            scheduled = 0
            cumulative_delay = 0
            for item in inp.messages:
                cumulative_delay += item.delay_seconds
                if cumulative_delay == 0:
                    await session._send_with_typing(item.message)
                    session.transcript.append(
                        Message(
                            role="assistant",
                            content=item.message,
                            timestamp=datetime.now().isoformat(),
                        )
                    )
                    sent += 1
                else:
                    session.scheduler.add_reply(item.message, cumulative_delay)
                    scheduled += 1

            # Track pacing
            if sent:
                session._suppress_typing = False
                session._turn_had_activity = True
                session._observer_wake.set()
                session._replies_since_wake += sent
                session._last_reply_time = asyncio.get_running_loop().time()

            # Any outbound message cancels scheduled message
            if sent or scheduled:
                session.scheduler.on_agent_reply()

            if sent:
                await session._persist()

            parts = []
            if sent:
                parts.append(f"{sent} sent")
            if scheduled:
                parts.append(f"{scheduled} scheduled")
            if session.user_typing:
                parts.append("user is typing")
            return _mcp_ok(", ".join(parts) + ".")

        @tool(
            "schedule_message",
            "Schedule a message that fires if the user stays quiet for "
            "delay_seconds. Cancels (saved as idea) if the user speaks "
            "first or you send a reply. Only one at a time — "
            "calling again replaces the previous one. Does not generate "
            "a new turn when it fires. Make it pull its weight: continue "
            "a thread, surface a connection, push on something interesting.",
            ScheduleMessageInput.model_json_schema(),
        )
        async def schedule_message_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ScheduleMessageInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            session.scheduler.start_scheduled_message(inp.message, inp.delay_seconds)
            return _mcp_ok(f"Message scheduled in {inp.delay_seconds}s.")

        # -- Timing tools --------------------------------------------------

        @tool(
            "debounce",
            "Suppress wake events until the user stops writing. "
            "Two phases: waits up to initial_seconds for the first "
            "message or typing event; once activity starts, holds wake "
            "until quiet_seconds elapse with no new activity. "
            "Messages still go to the transcript — context works "
            "during debounce. Returns immediately. "
            "Only one debounce at a time — calling again replaces "
            "the previous one.",
            DebounceInput.model_json_schema(),
        )
        async def debounce_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = DebounceInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            session.scheduler.start_debounce(inp.initial_seconds, inp.quiet_seconds)
            return _mcp_ok(
                f"Debounce active: {inp.initial_seconds}s initial, "
                f"{inp.quiet_seconds}s quiet."
            )

        @tool(
            "sleep",
            "Pause for exactly seconds — that's the actual duration, so "
            "pick a value that matches your intent (8s for a brief pause, "
            "120s for a long idle). Wakes early on user message or "
            "reminder. You MUST call meta before sleeping. Returns wake "
            "reason only — call context after waking to read messages. "
            "follow_ups: messages sent at intervals during sleep — use "
            "for thread-pulls, different angles, or check-ins that fill "
            "silence. They cancel if the user speaks (saved as ideas). "
            "Debounce (debounce_initial/debounce_quiet) batches "
            "multi-message streams: if activity arrives within "
            "debounce_initial, holds wake until quiet period elapses. "
            "wake_on_empty (default true): if debounce_initial expires "
            "with no activity, wake immediately instead of sleeping "
            "the full duration. Set false for long sleeps where debounce "
            "is just a filter. "
            "Blocked when unread messages "
            "exist — use force=true or debounce_initial to bypass.",
            SleepInput.model_json_schema(),
        )
        async def sleep_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = SleepInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            if inp.debounce_initial is not None:
                session.scheduler.start_debounce(
                    inp.debounce_initial,
                    inp.debounce_quiet or inp.debounce_initial,
                    wake_on_empty=inp.wake_on_empty,
                )

            for fu in inp.follow_ups:
                session.scheduler.add_reply(fu.message, fu.delay_seconds)

            session._suppress_typing = True
            session._turn_had_activity = False
            session.scheduler.meta_recorded = False
            await session._cancel_typing()
            session._replies_since_wake = 0
            result = await session.scheduler.sleep(inp.seconds)
            result["time"] = datetime.now().strftime("%H:%M:%S")

            return _mcp_ok(json.dumps(result, indent=2))

        @tool(
            "remind",
            "Schedule a self-prompt that fires after delay_seconds. "
            "When it fires, it wakes you from sleep with "
            "fired_reminders in the result. Multiple reminders can "
            "be active simultaneously. Use for things you want to "
            "come back to — checking in, revisiting a topic, "
            "following up on something the user mentioned.",
            RemindInput.model_json_schema(),
        )
        async def remind_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = RemindInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            session.scheduler.add_reminder(inp.label, inp.delay_seconds)
            return _mcp_ok(f"Reminder '{inp.label}' set for {inp.delay_seconds}s.")

        # -- State tools ---------------------------------------------------

        @tool(
            "ideas",
            "Capture threads worth exploring later — interesting angles, "
            "questions to revisit, connections you notice. Cancelled replies "
            "and scheduled messages automatically become ideas too. Use 'set' to "
            "replace the entire list at once after reorganizing.",
            IdeasInput.model_json_schema(),
        )
        async def ideas_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = IdeasInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            match inp.action:
                case "add":
                    session.ideas.append(inp.content)
                    return _mcp_ok(f"Idea added ({len(session.ideas)} total).")
                case "list":
                    if not session.ideas:
                        return _mcp_ok("No ideas.")
                    lines = [f"{i}: {idea}" for i, idea in enumerate(session.ideas)]
                    return _mcp_ok("\n".join(lines))
                case "remove":
                    if inp.index < 0 or inp.index >= len(session.ideas):
                        return _mcp_error(
                            f"Invalid index {inp.index}. Use 'list' first."
                        )
                    removed = session.ideas.pop(inp.index)
                    return _mcp_ok(f"Removed: {removed}")
                case "set":
                    session.ideas.clear()
                    session.ideas.extend(inp.ideas)
                    return _mcp_ok(f"Ideas replaced ({len(session.ideas)} total).")
            return _mcp_error(f"Unknown action: {inp.action}")

        @tool(
            "meta",
            "Record a process assessment for the improvement loop. "
            "What's actually happening in this conversation? What are "
            "you noticing? What might you be missing? Note any friction "
            "with tools or workflow. Be specific. Required before sleep.",
            MetaInput.model_json_schema(),
        )
        async def meta_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = MetaInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            session.trace_logger.log_text(inp.thought, heading="Meta")
            session.scheduler.meta_recorded = True
            return _mcp_ok("Recorded.")

        # -- Introspection tools -------------------------------------------

        @tool(
            "read_transcript",
            "Read the conversation transcript (user messages and your "
            "replies only). Use after_n/before_n to slice: after_n=-10 "
            "for last 10, after_n=5 for index 5 onward.",
            ReadTranscriptInput.model_json_schema(),
        )
        async def read_transcript_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ReadTranscriptInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            if not session.transcript:
                return _mcp_ok("No messages yet.")

            msgs = session.transcript[inp.after_n : inp.before_n]

            lines = []
            for msg in msgs:
                role = "User" if msg.role == "user" else "You"
                lines.append(f"[{msg.timestamp}] {role}: {msg.content}")
            return _mcp_ok("\n".join(lines) or "No messages in range.")

        @tool(
            "read_trace",
            "Read the session trace: thinking, text output, tool calls, "
            "results, meta assessments. Use after_n/before_n to slice by "
            "entry index (same as read_transcript).",
            ReadTraceInput.model_json_schema(),
        )
        async def read_trace_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ReadTraceInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            entries = session.trace_logger.read_entries(inp.after_n, inp.before_n)
            if not entries:
                return _mcp_ok("Empty trace.")
            content = "\n".join(e.content for e in entries)
            return _mcp_ok(content)

        @tool(
            "context",
            "Get current state and read new messages. Returns two "
            "separate lists: messages (read history) and "
            "unread_messages (new since last call), with no overlap. "
            "Each message has role, name (for user messages), content, "
            "ago_seconds, and typing_duration_seconds. Also returns "
            "total_messages, typing state (user_typing + "
            "user_typing_seconds or last_typing_ago_seconds), and "
            "timing (last_message_ago_seconds, "
            "your_last_reply_ago_seconds). last_messages controls "
            "history depth (default 5, 0 = unread only).",
            ContextInput.model_json_schema(),
        )
        async def context_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ContextInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            result = session._build_context(inp.last_messages)
            return _mcp_ok(json.dumps(result, indent=2))

        return [
            reply_tool,
            schedule_message_tool,
            debounce_tool,
            sleep_tool,
            remind_tool,
            ideas_tool,
            meta_tool,
            read_transcript_tool,
            read_trace_tool,
            context_tool,
        ]

    # ------------------------------------------------------------------
    # Background observer
    # ------------------------------------------------------------------

    def _create_observer_tools(self) -> list[Any]:
        session = self

        @tool(
            "notes",
            "Read or write session notes. These are visible to the main "
            "agent in its context. Keep notes concise and structured. "
            "Recommended keys: themes, user_state, phase, explored, "
            "unexplored, suggestion.",
            NotesInput.model_json_schema(),
        )
        async def notes_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = NotesInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            match inp.action:
                case "write":
                    session.notes[inp.key] = inp.content
                    return _mcp_ok(f"Note '{inp.key}' saved.")
                case "read":
                    val = session.notes.get(inp.key)
                    return _mcp_ok(val) if val else _mcp_ok(f"No note '{inp.key}'.")
                case "list":
                    keys = list(session.notes.keys())
                    return _mcp_ok("\n".join(keys) or "No notes.")
                case "delete":
                    if session.notes.pop(inp.key, None) is None:
                        return _mcp_ok(f"No note '{inp.key}'.")
                    return _mcp_ok(f"Deleted '{inp.key}'.")
            return _mcp_error(f"Unknown action: {inp.action}")

        return [notes_tool]

    async def _observer_message_generator(self):  # noqa: ANN204
        """Yield new transcript batches as user turns for the observer."""
        yield {
            "type": "user",
            "message": {
                "role": "user",
                "content": "[Observer started — maintain notes about the conversation]",
            },
        }

        while self._running:
            await self._observer_wake.wait()
            self._observer_wake.clear()

            start = self._observer_read_index
            end = len(self.transcript)
            if end <= start:
                continue
            self._observer_read_index = end
            msgs = self.transcript[start:end]

            msgs_text = "\n".join(f"[{m.role}] {m.content}" for m in msgs)
            notes_text = json.dumps(self.notes, indent=2) if self.notes else "{}"
            ideas_text = (
                "\n".join(f"- {i}" for i in self.ideas) if self.ideas else "none"
            )

            yield {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": (
                        f"New messages:\n{msgs_text}\n\n"
                        f"Current notes:\n{notes_text}\n\n"
                        f"Current ideas:\n{ideas_text}\n\n"
                        "Update your notes as needed."
                    ),
                },
            }

    async def _run_observer(self) -> None:
        """Run a background observer agent that maintains session notes."""
        observer_tools = self._create_observer_tools()
        server = create_sdk_mcp_server(
            name="observer",
            version="1.0.0",
            tools=observer_tools,
        )

        options = ClaudeAgentOptions(
            model="claude-opus-4-6",
            system_prompt=OBSERVER_SYSTEM_PROMPT,
            max_thinking_tokens=128_000,
            permission_mode="bypassPermissions",
            mcp_servers={"observer": server},
            allowed_tools=["mcp__observer__notes"],
            extra_args={"no-session-persistence": None},
        )

        try:
            client = ClaudeSDKClient(options=options)
            await client.connect(self._observer_message_generator())
            try:
                async for _msg in client.receive_messages():
                    pass
            finally:
                await client.disconnect()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Observer crashed in session %s", self.session_id)
