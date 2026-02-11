"""Output models for the coaching agent.

Defines the data structures for:
- Individual messages and conversations
- User profiles with system prompt customization
- Session results for the feedback loop
- Tool input validation
"""

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field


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


class Conversation(BaseModel):
    """A coaching conversation (one session's message history)."""

    session_id: str
    user_id: str
    messages: list[Message] = Field(default_factory=list)
    created_at: str = Field(description="When the session started")
    updated_at: str = Field(description="When the last message was sent")


class UserProfile(BaseModel):
    """A Discord user's profile and preferences."""

    user_id: str
    display_name: str = ""
    system_prompt_override: str | None = Field(
        default=None,
        description="Custom system prompt set via /profile",
    )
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
        default=0, ge=0, description="Wait before sending (0 = immediate)"
    )


class ReplyInput(BaseModel):
    messages: list[ReplyMessageItem]


class ScheduleMessageInput(BaseModel):
    delay_seconds: int = Field(ge=1, description="Seconds to wait before sending")
    message: str = Field(description="The message to send after the delay")


class SleepInput(BaseModel):
    seconds: int = Field(ge=1, description="Duration to pause")


class NotesInput(BaseModel):
    action: Literal["write", "read", "list", "delete"]
    key: str = Field(default="", description="Note identifier")
    content: str = Field(default="", description="Note content (for write)")


class IdeasInput(BaseModel):
    action: Literal["add", "list", "remove"]
    content: str = Field(default="", description="Idea text (for add)")
    index: int = Field(default=-1, description="Idea index (for remove)")


class ReflectInput(BaseModel):
    thought: str = Field(description="Detailed reflection on the conversation")


class ReadTranscriptInput(BaseModel):
    after_n: int | None = Field(
        default=None, description="Start index; negative = last N messages"
    )
    before_n: int | None = Field(default=None, description="End index (exclusive)")
