#!/usr/bin/env python3
"""Collect feedback data from coaching sessions.

Analyzes conversation quality metrics:
- Session length (message count, duration)
- User engagement (avg message length, response patterns)
- Self-assessment scores (from agent's internal reflections)
- Explicit user feedback when available
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import BaseModel

app = typer.Typer(help="Collect feedback data from coaching sessions")
logger = logging.getLogger(__name__)

SESSIONS_PATH = Path("./notes/sessions")
FEEDBACK_PATH = Path("./notes/feedback_loop")


class SessionFeedback(BaseModel):
    """Feedback data for a single coaching session."""

    session_id: str
    user_id: str
    timestamp: str
    message_count: int
    user_message_count: int
    assistant_message_count: int
    avg_user_message_length: float
    avg_assistant_message_length: float
    user_feedback: str | None = None


class FeedbackMetrics(BaseModel):
    """Aggregated metrics from coaching sessions."""

    collection_timestamp: str
    since_timestamp: str | None = None
    total_sessions: int
    total_messages: int
    avg_messages_per_session: float
    avg_user_msg_length: float
    avg_assistant_msg_length: float
    sessions_with_feedback: int
    results: list[SessionFeedback] = []


def load_sessions(since: datetime | None = None) -> list[dict]:
    """Load all coaching session data."""
    sessions = []
    if not SESSIONS_PATH.exists():
        return sessions

    for user_dir in SESSIONS_PATH.iterdir():
        if not user_dir.is_dir():
            continue
        for session_dir in user_dir.iterdir():
            if not session_dir.is_dir():
                continue
            conv_file = session_dir / "conversation.json"
            if not conv_file.exists():
                continue
            try:
                data = json.loads(conv_file.read_text(encoding="utf-8"))
                data["_user_id"] = user_dir.name

                if since and data.get("updated_at"):
                    session_time = datetime.fromisoformat(data["updated_at"])
                    if session_time < since:
                        continue

                sessions.append(data)
            except Exception as e:
                logger.warning("Failed to load %s: %s", conv_file, e)

    return sessions


def analyze_sessions(sessions: list[dict]) -> list[SessionFeedback]:
    """Analyze each session for feedback metrics."""
    results = []
    for session in sessions:
        messages = session.get("messages", [])
        if not messages:
            continue

        user_msgs = [m for m in messages if m.get("role") == "user"]
        assistant_msgs = [m for m in messages if m.get("role") == "assistant"]

        avg_user_len = (
            sum(len(m.get("content", "")) for m in user_msgs) / len(user_msgs)
            if user_msgs
            else 0
        )
        avg_assistant_len = (
            sum(len(m.get("content", "")) for m in assistant_msgs) / len(assistant_msgs)
            if assistant_msgs
            else 0
        )

        results.append(
            SessionFeedback(
                session_id=session.get("session_id", ""),
                user_id=session.get("_user_id", ""),
                timestamp=session.get("updated_at", ""),
                message_count=len(messages),
                user_message_count=len(user_msgs),
                assistant_message_count=len(assistant_msgs),
                avg_user_message_length=avg_user_len,
                avg_assistant_message_length=avg_assistant_len,
            )
        )

    return results


def compute_metrics(results: list[SessionFeedback]) -> FeedbackMetrics:
    """Compute aggregate metrics from session feedback."""
    total_messages = sum(r.message_count for r in results)
    avg_messages = total_messages / len(results) if results else 0
    sessions_with_feedback = sum(1 for r in results if r.user_feedback is not None)

    all_user_lens = [
        r.avg_user_message_length for r in results if r.user_message_count > 0
    ]
    all_asst_lens = [
        r.avg_assistant_message_length for r in results if r.assistant_message_count > 0
    ]

    return FeedbackMetrics(
        collection_timestamp=datetime.now().isoformat(),
        total_sessions=len(results),
        total_messages=total_messages,
        avg_messages_per_session=avg_messages,
        avg_user_msg_length=sum(all_user_lens) / len(all_user_lens)
        if all_user_lens
        else 0,
        avg_assistant_msg_length=sum(all_asst_lens) / len(all_asst_lens)
        if all_asst_lens
        else 0,
        sessions_with_feedback=sessions_with_feedback,
        results=results,
    )


@app.command()
def main(
    since: Annotated[
        str | None,
        typer.Option(
            "--since", "-s", help="Only sessions after this date (YYYY-MM-DD)"
        ),
    ] = None,
    all_time: Annotated[
        bool,
        typer.Option("--all-time", help="Include all sessions regardless of date"),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output file path"),
    ] = None,
) -> None:
    """Collect feedback metrics from coaching sessions."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    since_dt: datetime | None = None
    if not all_time and since:
        since_dt = datetime.fromisoformat(since)

    sessions = load_sessions(since_dt)
    logger.info("Found %d sessions", len(sessions))

    results = analyze_sessions(sessions)
    metrics = compute_metrics(results)

    if output is None:
        FEEDBACK_PATH.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output = FEEDBACK_PATH / f"{timestamp}_metrics.json"

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(metrics.model_dump_json(indent=2))

    print("\n" + "=" * 60)
    print("COACHING FEEDBACK SUMMARY")
    print("=" * 60)
    print(f"Total sessions: {metrics.total_sessions}")
    print(f"Total messages: {metrics.total_messages}")
    print(f"Avg messages/session: {metrics.avg_messages_per_session:.1f}")
    print(f"Avg user message length: {metrics.avg_user_msg_length:.0f} chars")
    print(f"Avg assistant message length: {metrics.avg_assistant_msg_length:.0f} chars")
    print(f"Sessions with feedback: {metrics.sessions_with_feedback}")
    print(f"\nMetrics saved to: {output}")


@app.command("check")
def check() -> None:
    """Check what coaching data is available."""
    print("\n=== Coaching Data Check ===\n")

    if SESSIONS_PATH.exists():
        user_count = sum(1 for d in SESSIONS_PATH.iterdir() if d.is_dir())
        session_count = sum(
            1
            for user_dir in SESSIONS_PATH.iterdir()
            if user_dir.is_dir()
            for s in user_dir.iterdir()
            if s.is_dir()
        )
        print(f"Users: {user_count}")
        print(f"Sessions: {session_count}")
    else:
        print(f"No sessions directory at {SESSIONS_PATH}")

    if FEEDBACK_PATH.exists():
        feedback_files = list(FEEDBACK_PATH.glob("*_metrics.json"))
        print(f"Previous feedback collections: {len(feedback_files)}")
    else:
        print("Previous feedback collections: None")


if __name__ == "__main__":
    app()
