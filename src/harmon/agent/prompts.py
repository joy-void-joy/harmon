"""Modular system prompt assembly from parts and profiles.

Parts are markdown files in settings/parts/ (shared) and
notes/users/{user_id}/parts/ (per-user). Profiles are JSON files
listing which parts to load.
"""

import json
import logging
from pathlib import Path

from harmon.agent.models import PromptProfile

logger = logging.getLogger(__name__)

SETTINGS_PARTS_DIR = Path("./settings/parts")
SETTINGS_PROFILES_DIR = Path("./settings/profiles")
USERS_DIR = Path("./notes/users")

DEFAULT_PROFILE_NAME = "default"


def _user_parts_dir(user_id: str) -> Path:
    return USERS_DIR / user_id / "parts"


def _user_profiles_dir(user_id: str) -> Path:
    return USERS_DIR / user_id / "profiles"


def _active_profile_path(user_id: str) -> Path:
    return USERS_DIR / user_id / "active_profile.txt"


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------


def load_part(name: str, user_id: str | None = None) -> str:
    """Load a part by name. Checks user dir first, then settings."""
    if user_id:
        user_path = _user_parts_dir(user_id) / f"{name}.md"
        if user_path.exists():
            return user_path.read_text(encoding="utf-8")
    settings_path = SETTINGS_PARTS_DIR / f"{name}.md"
    if settings_path.exists():
        return settings_path.read_text(encoding="utf-8")
    logger.warning("Part not found: %s", name)
    return ""


def list_available_parts(user_id: str | None = None) -> list[str]:
    """List all available part names (union of settings + user)."""
    parts: set[str] = set()
    for path in SETTINGS_PARTS_DIR.rglob("*.md"):
        parts.add(str(path.relative_to(SETTINGS_PARTS_DIR).with_suffix("")))
    if user_id:
        user_dir = _user_parts_dir(user_id)
        if user_dir.exists():
            for path in user_dir.rglob("*.md"):
                parts.add(str(path.relative_to(user_dir).with_suffix("")))
    return sorted(parts)


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


def load_profile(name: str, user_id: str) -> PromptProfile:
    """Load a profile by name. Checks user dir first, then settings."""
    user_path = _user_profiles_dir(user_id) / f"{name}.json"
    if user_path.exists():
        data = json.loads(user_path.read_text(encoding="utf-8"))
        return PromptProfile.model_validate(data)
    settings_path = SETTINGS_PROFILES_DIR / f"{name}.json"
    if settings_path.exists():
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        return PromptProfile.model_validate(data)
    logger.warning("Profile not found: %s (user %s), using empty", name, user_id)
    return PromptProfile()


def save_profile(name: str, user_id: str, profile: PromptProfile) -> Path:
    """Save a profile to the user's profiles directory."""
    path = _user_profiles_dir(user_id) / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return path


def list_profiles(user_id: str) -> list[str]:
    """List all profile names (union of settings + user)."""
    profiles: set[str] = set()
    if SETTINGS_PROFILES_DIR.exists():
        for path in SETTINGS_PROFILES_DIR.glob("*.json"):
            profiles.add(path.stem)
    user_dir = _user_profiles_dir(user_id)
    if user_dir.exists():
        for path in user_dir.glob("*.json"):
            profiles.add(path.stem)
    return sorted(profiles)


def get_active_profile_name(user_id: str) -> str:
    """Get the user's active profile name. Defaults to 'default'."""
    path = _active_profile_path(user_id)
    if path.exists():
        name = path.read_text(encoding="utf-8").strip()
        if name:
            return name
    return DEFAULT_PROFILE_NAME


def set_active_profile_name(user_id: str, name: str) -> None:
    """Set the user's active profile name."""
    path = _active_profile_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name, encoding="utf-8")


# ---------------------------------------------------------------------------
# System prompt assembly
# ---------------------------------------------------------------------------


def build_system_prompt(user_id: str) -> str:
    """Build the full system prompt for a user by loading their active profile's parts."""
    profile_name = get_active_profile_name(user_id)
    profile = load_profile(profile_name, user_id)
    if not profile.parts:
        profile = load_profile(DEFAULT_PROFILE_NAME, user_id)
    sections = [load_part(name, user_id) for name in profile.parts]
    return "\n\n".join(s for s in sections if s)
