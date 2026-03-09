"""Output models for the coaching agent.

Defines the data structures for:
- Individual messages and conversations
- User profiles with system prompt customization
- Session results for the feedback loop
- Tool input validation
"""

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field


class AttachmentInfo(BaseModel):
    """Metadata for a saved attachment."""

    filename: str
    content_type: str | None = None
    size: int
    path: str = Field(description="Absolute path to saved file")
    url: str = Field(default="", description="Original Discord CDN URL")
    error: str | None = None


class TokenUsage(TypedDict, total=False):
    """Token usage from Claude API responses."""

    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int


# =============================================================================
# CONVERSATION MODELS
# =============================================================================


class Message(BaseModel):
    """A single message in a coaching conversation."""

    role: Literal["user", "assistant"] = Field(description="Who sent the message")
    content: str = Field(description="Message text")
    timestamp: str = Field(description="ISO 8601 timestamp")
    attachments: list[AttachmentInfo] = Field(default_factory=list)
    typing_duration_seconds: int | None = Field(
        default=None, description="How long the user typed before sending"
    )


class Conversation(BaseModel):
    """A coaching conversation (one session's message history)."""

    session_id: str
    user_id: str
    messages: list[Message] = Field(default_factory=list)
    created_at: str = Field(description="When the session started")
    updated_at: str = Field(description="When the last message was sent")


class PromptProfile(BaseModel):
    """A named prompt profile — a list of part names to compose the system prompt."""

    parts: list[str] = Field(default_factory=list)


class UserProfile(BaseModel):
    """A Discord user's identity (not prompt config — see PromptProfile)."""

    user_id: str
    display_name: str = ""
    created_at: str = Field(description="When the user first interacted with the bot")


# =============================================================================
# SESSION TRACKING
# =============================================================================


class SessionResult(BaseModel):
    """Complete result of a coaching session for the feedback loop.

    Captures everything needed for trace analysis and self-improvement:
    - The conversation itself
    - Metadata (cost, duration, token usage)
    - Self-assessment and user feedback
    """

    session_id: str
    user_id: str
    agent_version: str = Field(
        default="", description="Agent version that produced this"
    )
    timestamp: str
    message_count: int = 0
    self_assessment: str | None = Field(
        default=None,
        description="Agent's self-assessment of conversation quality",
    )
    user_feedback: str | None = Field(
        default=None,
        description="Explicit feedback from the user",
    )
    duration_seconds: float | None = None
    cost_usd: float | None = None
    token_usage: TokenUsage | None = None
    tool_metrics: dict[str, Any] | None = None


# =============================================================================
# TOOL INPUT MODELS
# =============================================================================


class ReplyMessageItem(BaseModel):
    message: str = Field(description="Message text")
    delay_seconds: int = Field(
        default=3,
        ge=0,
        description="Seconds to wait after the previous message (first waits from now)",
    )


class ReplyInput(BaseModel):
    messages: list[ReplyMessageItem]


class DebounceInput(BaseModel):
    initial_seconds: int = Field(
        default=5,
        ge=1,
        description="Minimum wait from now before releasing (collects early messages)",
    )
    quiet_seconds: int = Field(
        default=3,
        ge=1,
        description="After initial wait, release after this many seconds of no new messages or typing",
    )


class SleepFollowUp(BaseModel):
    message: str = Field(
        description="A genuine thread-pull — something you'd say unprompted. Not filler or restatements."
    )
    delay_seconds: int = Field(
        ge=1,
        description="Seconds from sleep start. Typical: 30-60s for a first follow-up.",
    )


class SleepInput(BaseModel):
    seconds: int = Field(
        ge=1,
        description="How long to sleep — pick a value that matches your intent. Wakes early on user message, reminder, or debounce release.",
    )
    force: bool = Field(
        default=False,
        description="Sleep even if new messages are pending (bypasses the pending-message guard)",
    )
    debounce_initial: int | None = Field(
        default=None,
        ge=1,
        description="Start a debounce window: wait up to this many seconds for first activity. Null = no debounce (wake immediately on message).",
    )
    debounce_quiet: int | None = Field(
        default=None,
        ge=1,
        description="Quiet period after activity starts (defaults to debounce_initial if omitted). Null = no debounce.",
    )
    wake_on_empty: bool = Field(
        default=True,
        description="Wake immediately if debounce_initial expires with no activity. Set false for long sleeps where debounce is just a filter (not the primary wake mechanism) — e.g. sleeping 120s with debounce as a batching layer.",
    )
    follow_ups: list[SleepFollowUp] = Field(
        default_factory=list,
        description="Messages sent at timed intervals during sleep. Cancel if user speaks (saved as ideas). Include by default when sleeping after a reply — a thread to pull, a question, a different angle. Skip only when the reply is a direct question the user will obviously answer or when debouncing mid-stream.",
    )


class ScheduleMessageInput(BaseModel):
    message: str = Field(description="Message to send if user stays quiet")
    delay_seconds: int = Field(ge=1, description="Seconds of silence before sending")


class RemindInput(BaseModel):
    label: str = Field(
        description="Reminder label (appears as [Reminder: label] when it fires)"
    )
    delay_seconds: int = Field(ge=1, description="Seconds until reminder fires")


class ReadTraceInput(BaseModel):
    after_n: int | None = Field(
        default=None, description="Start index; negative = last N entries"
    )
    before_n: int | None = Field(default=None, description="End index (exclusive)")


class NotesInput(BaseModel):
    content: str = Field(description="Complete summary of the conversation so far")


class IdeasInput(BaseModel):
    action: Literal["add", "list", "remove", "set"]
    content: str = Field(default="", description="Idea text (for add)")
    index: int = Field(default=-1, description="Idea index (for remove)")
    ideas: list[str] = Field(
        default_factory=list,
        description="Complete replacement list (for set)",
    )


class MetaInput(BaseModel):
    thought: str = Field(description="Process assessment for the improvement loop")


class ContextInput(BaseModel):
    pass


class ReadTranscriptInput(BaseModel):
    after_n: int | None = Field(
        default=None, description="Start index; negative = last N messages"
    )
    before_n: int | None = Field(default=None, description="End index (exclusive)")


class ReadNotesInput(BaseModel):
    last_n: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Number of recent notes to return (newest first).",
    )
