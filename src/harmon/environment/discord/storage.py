"""JSON-based storage for conversations and user profiles.

Storage layout:
  notes/users/{user_id}/profile.json
  notes/sessions/{user_id}/{session_id}/conversation.json
  notes/sessions/{user_id}/{session_id}/meta.json
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from harmon.agent.models import Conversation, Message, UserProfile

logger = logging.getLogger(__name__)

NOTES_PATH = Path("./notes")
USERS_PATH = NOTES_PATH / "users"
SESSIONS_PATH = NOTES_PATH / "sessions"


# =============================================================================
# USER PROFILES
# =============================================================================


def load_profile(user_id: str) -> UserProfile | None:
    """Load a user's profile, or None if they haven't interacted yet."""
    path = USERS_PATH / user_id / "profile.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return UserProfile.model_validate(data)


def save_profile(profile: UserProfile) -> Path:
    """Save a user's profile."""
    path = USERS_PATH / profile.user_id / "profile.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return path


def get_or_create_profile(user_id: str, display_name: str = "") -> UserProfile:
    """Load existing profile or create a new one."""
    profile = load_profile(user_id)
    if profile is None:
        profile = UserProfile(
            user_id=user_id,
            display_name=display_name,
            created_at=datetime.now().isoformat(),
        )
        save_profile(profile)
    return profile


# =============================================================================
# CONVERSATIONS
# =============================================================================


def _conversation_path(user_id: str, session_id: str) -> Path:
    return SESSIONS_PATH / user_id / session_id / "conversation.json"


def load_conversation(user_id: str, session_id: str) -> Conversation | None:
    """Load a conversation by user and session ID."""
    path = _conversation_path(user_id, session_id)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Conversation.model_validate(data)


def save_conversation(conversation: Conversation) -> Path:
    """Save a conversation to disk."""
    path = _conversation_path(conversation.user_id, conversation.session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(conversation.model_dump_json(indent=2), encoding="utf-8")
    return path


def create_session(user_id: str) -> Conversation:
    """Create a new conversation session."""
    now = datetime.now().isoformat()
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6]
    conversation = Conversation(
        session_id=session_id,
        user_id=user_id,
        messages=[],
        created_at=now,
        updated_at=now,
    )
    save_conversation(conversation)
    return conversation


def append_message(
    user_id: str,
    session_id: str,
    role: Literal["user", "assistant"],
    content: str,
) -> Conversation:
    """Append a message to a conversation and save."""
    conversation = load_conversation(user_id, session_id)
    if conversation is None:
        raise ValueError(f"No conversation found: user={user_id}, session={session_id}")

    now = datetime.now().isoformat()
    conversation.messages.append(
        Message(role=role, content=content, timestamp=now)
    )
    conversation.updated_at = now
    save_conversation(conversation)
    return conversation


def list_sessions(user_id: str) -> list[str]:
    """List all session IDs for a user, newest first."""
    user_dir = SESSIONS_PATH / user_id
    if not user_dir.exists():
        return []
    sessions = [
        d.name
        for d in user_dir.iterdir()
        if d.is_dir() and (d / "conversation.json").exists()
    ]
    return sorted(sessions, reverse=True)


# =============================================================================
# ACTIVE SESSION TRACKING
# =============================================================================

# In-memory map of user_id -> active session_id.
# Persisted to notes/users/{user_id}/active_session.txt for restart recovery.

_active_sessions: dict[str, str] = {}


def get_active_session(user_id: str) -> str | None:
    """Get the user's active session ID."""
    if user_id in _active_sessions:
        return _active_sessions[user_id]

    path = USERS_PATH / user_id / "active_session.txt"
    if path.exists():
        session_id = path.read_text(encoding="utf-8").strip()
        if session_id:
            _active_sessions[user_id] = session_id
            return session_id
    return None


def set_active_session(user_id: str, session_id: str) -> None:
    """Set the user's active session ID."""
    _active_sessions[user_id] = session_id
    path = USERS_PATH / user_id / "active_session.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(session_id, encoding="utf-8")


def get_or_create_active_session(user_id: str) -> Conversation:
    """Get the user's active conversation, creating one if needed."""
    session_id = get_active_session(user_id)
    if session_id:
        conversation = load_conversation(user_id, session_id)
        if conversation is not None:
            return conversation

    conversation = create_session(user_id)
    set_active_session(user_id, conversation.session_id)
    return conversation
