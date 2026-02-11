"""Agent session manager for coaching conversations.

Uses the Claude Agent SDK streaming input mode. Each user gets a
long-lived AgentSession backed by an async generator message queue.

The agent communicates ONLY through the ``reply`` and ``schedule_message``
tools. Text output and thinking are private — captured by TraceLogger
for the feedback loop.
"""

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from pydantic import ValidationError

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ContentBlock,
    ResultMessage,
    SystemMessage,
    UserMessage,
    create_sdk_mcp_server,
    tool,
)

from harmon.agent.config import settings
from harmon.agent.models import (
    IdeasInput,
    Message,
    NotesInput,
    ReadTranscriptInput,
    ReflectInput,
    ReplyInput,
    ScheduleMessageInput,
    SleepInput,
    UserProfile,
)
from harmon.agent.prompts import build_system_prompt
from harmon.lib.trace import TraceLogger, print_block

logger = logging.getLogger(__name__)

TRACES_PATH = Path("./notes/traces")

SendCallback = Callable[[str], Awaitable[None]]
PersistCallback = Callable[[list[Message]], Awaitable[None]]

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "messages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Message text"},
                    "delay_seconds": {
                        "type": "integer",
                        "minimum": 0,
                        "default": 0,
                        "description": "Wait before sending (0 = immediate)",
                    },
                },
                "required": ["message"],
            },
        },
    },
    "required": ["messages"],
}


def _mcp_error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "is_error": True}


def _mcp_ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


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
        profile: UserProfile | None = None,
        on_send: SendCallback,
        on_persist: PersistCallback | None = None,
    ) -> None:
        self.user_id = user_id
        self.session_id = session_id
        self.profile = profile
        self.on_send = on_send
        self.on_persist = on_persist

        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._running = False
        self._task: asyncio.Task[None] | None = None

        # Per-session state (tools read/write these)
        self.transcript: list[Message] = []
        self.notes: dict[str, str] = {}
        self.ideas: list[str] = []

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

        # Sleep / schedule state
        self._sleep_event: asyncio.Event | None = None
        self._scheduled_message: str | None = None

        # Pending delayed replies: (task, message_text)
        self._pending_replies: list[tuple[asyncio.Task[None], str]] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @classmethod
    async def create(
        cls,
        *,
        user_id: str,
        session_id: str,
        profile: UserProfile | None = None,
        on_send: SendCallback,
        on_persist: PersistCallback | None = None,
    ) -> "AgentSession":
        """Create and start a session."""
        session = cls(
            user_id=user_id,
            session_id=session_id,
            profile=profile,
            on_send=on_send,
            on_persist=on_persist,
        )
        session._running = True
        session._task = asyncio.create_task(session._run())
        return session

    async def send_message(self, content: str) -> None:
        """Called when the user sends a Discord message."""
        # Cancel pending delayed replies → save as ideas
        for task, message in self._pending_replies:
            if not task.done():
                task.cancel()
                self.ideas.append(message)
        self._pending_replies.clear()

        # Cancel scheduled message → save as idea
        if self._scheduled_message:
            self.ideas.append(self._scheduled_message)
            content = (
                "[System: Scheduled message cancelled, saved as idea: "
                f'"{self._scheduled_message}"]\n\n{content}'
            )
            self._scheduled_message = None

        # Wake from sleep / schedule_message
        if self._sleep_event:
            self._sleep_event.set()

        self.transcript.append(
            Message(
                role="user",
                content=content,
                timestamp=datetime.now().isoformat(),
            )
        )

        self._queue.put_nowait(
            {
                "type": "user",
                "message": {"role": "user", "content": content},
            }
        )

    async def _persist(self) -> None:
        """Save transcript to disk via callback."""
        if self.on_persist:
            await self.on_persist(self.transcript)

    # ------------------------------------------------------------------
    # Delayed reply support
    # ------------------------------------------------------------------

    async def _delayed_send(self, message: str, delay: int) -> None:
        """Send a message after a delay. Runs as a background task."""
        await asyncio.sleep(delay)
        await self.on_send(message)
        self.transcript.append(
            Message(
                role="assistant",
                content=message,
                timestamp=datetime.now().isoformat(),
            )
        )

    # ------------------------------------------------------------------
    # Agent loop
    # ------------------------------------------------------------------

    async def _message_generator(self):  # noqa: ANN204
        while self._running:
            msg = await self._queue.get()
            yield msg

    async def _run(self) -> None:
        tools = self._create_tools()
        server = create_sdk_mcp_server(
            name="messages",
            version="1.0.0",
            tools=tools,
        )

        options = ClaudeAgentOptions(
            model=settings.model,
            system_prompt=build_system_prompt(self.profile),
            max_thinking_tokens=settings.max_thinking_tokens or (128_000 - 1),
            permission_mode="bypassPermissions",
            mcp_servers={"messages": server},
            allowed_tools=[
                "mcp__messages__reply",
                "mcp__messages__schedule_message",
                "mcp__messages__sleep",
                "mcp__messages__notes",
                "mcp__messages__ideas",
                "mcp__messages__reflect",
                "mcp__messages__read_transcript",
                "mcp__messages__read_trace",
            ],
        )

        try:
            async with ClaudeSDKClient(options=options) as client:
                await client.query(self._message_generator())
                async for msg in client.receive_messages():
                    await self._handle_response(msg)
        except asyncio.CancelledError:
            logger.info("Session %s cancelled", self.session_id)
        except Exception:
            logger.exception("Session %s crashed", self.session_id)
        finally:
            await self._persist()
            self.trace_logger.save()

    async def _handle_response(self, msg: object) -> None:
        match msg:
            case AssistantMessage():
                for block in msg.content:
                    block_: ContentBlock = block  # type: ignore[assignment]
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
    # Tools
    # ------------------------------------------------------------------

    def _create_tools(self) -> list[Any]:
        session = self

        @tool(
            "reply",
            "Send messages to the user. This is the ONLY way to communicate — "
            "your text output and thinking are not visible to them. "
            "Messages with delay_seconds > 0 are sent in the background; "
            "delayed messages are cancelled if the user sends a new message. "
            "You can call reply multiple times per turn.",
            REPLY_SCHEMA,
        )
        async def reply_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ReplyInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            sent = 0
            scheduled = 0
            for item in inp.messages:
                if item.delay_seconds == 0:
                    await session.on_send(item.message)
                    session.transcript.append(
                        Message(
                            role="assistant",
                            content=item.message,
                            timestamp=datetime.now().isoformat(),
                        )
                    )
                    sent += 1
                else:
                    task = asyncio.create_task(
                        session._delayed_send(item.message, item.delay_seconds)
                    )
                    session._pending_replies.append((task, item.message))
                    scheduled += 1

            if sent:
                await session._persist()

            parts = []
            if sent:
                parts.append(f"{sent} sent")
            if scheduled:
                parts.append(f"{scheduled} scheduled")
            return _mcp_ok(", ".join(parts) + ".")

        @tool(
            "schedule_message",
            "Send a message to the user after a delay. Blocks your execution "
            "like sleep. If the user messages before the delay, the scheduled "
            "message is cancelled and saved as an idea.",
            {"delay_seconds": int, "message": str},
        )
        async def schedule_message_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ScheduleMessageInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            session._scheduled_message = inp.message
            event = asyncio.Event()
            session._sleep_event = event
            try:
                await asyncio.wait_for(event.wait(), timeout=inp.delay_seconds)
                return _mcp_ok("Cancelled: user sent a message.")
            except asyncio.TimeoutError:
                await session.on_send(inp.message)
                session.transcript.append(
                    Message(
                        role="assistant",
                        content=inp.message,
                        timestamp=datetime.now().isoformat(),
                    )
                )
                session._scheduled_message = None
                return _mcp_ok(f"Sent after {inp.delay_seconds}s.")
            finally:
                session._sleep_event = None

        @tool(
            "sleep",
            "Pause your execution. Use this for reflection time or when waiting "
            "for the right moment. Wakes up early if the user messages.",
            {"seconds": int},
        )
        async def sleep_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = SleepInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))

            event = asyncio.Event()
            session._sleep_event = event
            try:
                await asyncio.wait_for(event.wait(), timeout=inp.seconds)
                return _mcp_ok("Woke up: user sent a message.")
            except asyncio.TimeoutError:
                return _mcp_ok(f"Slept for {inp.seconds}s.")
            finally:
                session._sleep_event = None

        @tool(
            "notes",
            "Read or write private session notes. Not visible to the user.",
            {"action": str, "key": str, "content": str},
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

        @tool(
            "ideas",
            "Manage threads and topics to explore later in the conversation.",
            {"action": str, "content": str, "index": int},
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

        @tool(
            "reflect",
            "Record a detailed reflection — what's happening in the conversation, "
            "how things are evolving, what patterns you notice. Reflections are "
            "private and part of the session trace.",
            {"thought": str},
        )
        async def reflect_tool(args: dict[str, Any]) -> dict[str, Any]:
            try:
                inp = ReflectInput.model_validate(args)
            except ValidationError as e:
                return _mcp_error(str(e))
            session.trace_logger.log_text(inp.thought, heading="Reflection")
            return _mcp_ok("Recorded.")

        @tool(
            "read_transcript",
            "Read the conversation transcript (user messages and your replies only). "
            "Use after_n/before_n to slice: after_n=-10 for last 10 messages, "
            "after_n=5 for messages from index 5 onward, "
            "after_n=10 before_n=50 for messages 10-50.",
            {"after_n": int, "before_n": int},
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
            "Read the full session trace: thinking, text output, tool calls, "
            "tool results, and reflections.",
            {},
        )
        async def read_trace_tool(args: dict[str, Any]) -> dict[str, Any]:
            content = "\n".join(session.trace_logger.lines)
            return _mcp_ok(content or "Empty trace.")

        return [
            reply_tool,
            schedule_message_tool,
            sleep_tool,
            notes_tool,
            ideas_tool,
            reflect_tool,
            read_transcript_tool,
            read_trace_tool,
        ]
