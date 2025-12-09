#!/usr/bin/env python3
"""
Weekly Slack summary automation.

Fetches the last N days of messages sent by the authenticated user inside
their personal (IM/MPIM) channels and posts a concise summary into a target
channel. Designed to be triggered on a weekly cadence (cron, GitHub Action,
etc.).
"""

from __future__ import annotations

import argparse
import os
import textwrap
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Sequence

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError


DEFAULT_LOOKBACK_DAYS = 7
DEFAULT_SUMMARY_CHANNEL = "cursor-test-pvt"
DEFAULT_MAX_SNIPPETS = 3
DEFAULT_MAX_CONVERSATIONS = 10


@dataclass
class ConversationSummary:
    channel_id: str
    label: str
    message_count: int
    snippets: List[str]
    first_ts: float
    last_ts: float


class SlackDirectory:
    """Caches Slack metadata to minimize API calls."""

    def __init__(self, client: WebClient) -> None:
        self._client = client
        self._user_names: Dict[str, str] = {}

    def display_name(self, user_id: str) -> str:
        if user_id not in self._user_names:
            resp = self._client.users_info(user=user_id)
            user = resp["user"]
            profile = user.get("profile", {})
            name = (
                profile.get("display_name_normalized")
                or profile.get("real_name")
                or user.get("name")
                or user_id
            )
            self._user_names[user_id] = name
        return self._user_names[user_id]


def paginate(method, **params):
    cursor = None
    while True:
        response = method(cursor=cursor, **params)
        yield response
        cursor = response.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break


def iter_personal_conversations(client: WebClient) -> Iterable[dict]:
    for resp in paginate(
        client.conversations_list,
        types="im,mpim",
        limit=500,
    ):
        for channel in resp.get("channels", []):
            yield channel


def fetch_personal_messages(
    client: WebClient,
    channel_id: str,
    oldest_ts: float,
    user_id: str,
) -> List[dict]:
    messages: List[dict] = []
    for resp in paginate(
        client.conversations_history,
        channel=channel_id,
        oldest=oldest_ts,
        limit=200,
    ):
        for msg in resp.get("messages", []):
            if msg.get("user") == user_id and not msg.get("subtype"):
                messages.append(msg)
    return messages


def channel_label(channel: dict, directory: SlackDirectory, my_id: str) -> str:
    if channel.get("is_im"):
        other = channel.get("user")
        if other == my_id:
            return "Personal Notes"
        return directory.display_name(other)
    if channel.get("is_mpim"):
        names = [
            directory.display_name(member)
            for member in channel.get("members", [])
            if member != my_id
        ]
        return ", ".join(names) or "Group DM"
    return channel.get("name") or channel.get("id", "Unknown channel")


def friendly_time(ts: float) -> str:
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone()
    return dt.strftime("%a %m/%d %H:%M")


def trim_text(text: str, limit: int = 140) -> str:
    cleaned = " ".join(text.split())
    return (cleaned[: limit - 1] + "…") if len(cleaned) > limit else cleaned


def build_snippets(messages: Sequence[dict], max_snippets: int) -> List[str]:
    snippets: List[str] = []
    for msg in sorted(messages, key=lambda item: float(item["ts"]), reverse=True)[:max_snippets]:
        text = msg.get("text") or "[no text]"
        snippets.append(f"{friendly_time(float(msg['ts']))} – {trim_text(text)}")
    return snippets


def summarize_conversations(
    messages_by_channel: Dict[str, List[dict]],
    channels: Dict[str, dict],
    directory: SlackDirectory,
    my_id: str,
    max_snippets: int,
    max_conversations: int,
) -> List[ConversationSummary]:
    summaries: List[ConversationSummary] = []
    for channel_id, messages in messages_by_channel.items():
        if not messages:
            continue
        timestamps = sorted(float(msg["ts"]) for msg in messages)
        summaries.append(
            ConversationSummary(
                channel_id=channel_id,
                label=channel_label(channels[channel_id], directory, my_id),
                message_count=len(messages),
                snippets=build_snippets(messages, max_snippets),
                first_ts=timestamps[0],
                last_ts=timestamps[-1],
            )
        )

    summaries.sort(key=lambda item: item.last_ts, reverse=True)
    return summaries[:max_conversations]


def render_summary_block(
    summaries: Sequence[ConversationSummary],
    window_start: datetime,
    window_end: datetime,
) -> str:
    if not summaries:
        return (
            f"*Weekly DM summary* ({window_start:%b %d} – {window_end:%b %d})\n"
            "No personal messages sent during this period."
        )

    header = (
        f"*Weekly DM summary* ({window_start:%b %d} – {window_end:%b %d})\n"
        f"Conversations with {len(summaries)} contacts · {sum(s.message_count for s in summaries)} messages"
    )
    body_lines: List[str] = [header, ""]
    for summary in summaries:
        body_lines.append(f"- *{summary.label}* — {summary.message_count} messages")
        for snippet in summary.snippets:
            body_lines.append(f"    • {snippet}")
        body_lines.append("")
    return "\n".join(line.rstrip() for line in body_lines).strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Post a weekly summary of personal Slack messages."
    )
    parser.add_argument(
        "--post",
        action="store_true",
        help="Post the summary to Slack (default is dry-run).",
    )
    parser.add_argument(
        "--channel",
        default=os.environ.get("SUMMARY_CHANNEL", DEFAULT_SUMMARY_CHANNEL),
        help="Slack channel ID or name to post into.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=int(os.environ.get("LOOKBACK_DAYS", DEFAULT_LOOKBACK_DAYS)),
        help="How many days of history to analyze.",
    )
    return parser.parse_args()


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Environment variable {name} is required.")
    return value


def main() -> None:
    args = parse_args()
    user_token = require_env("SLACK_USER_TOKEN")
    bot_token = os.environ.get("SLACK_BOT_TOKEN", user_token)
    max_snippets = int(os.environ.get("MAX_SNIPPETS_PER_CHAT", DEFAULT_MAX_SNIPPETS))
    max_conversations = int(os.environ.get("MAX_CONVERSATIONS", DEFAULT_MAX_CONVERSATIONS))

    user_client = WebClient(token=user_token)
    bot_client = WebClient(token=bot_token)

    auth = user_client.auth_test()
    my_id = auth["user_id"]

    now = datetime.now(timezone.utc)
    oldest = now - timedelta(days=args.lookback_days)

    directory = SlackDirectory(user_client)
    channels_by_id: Dict[str, dict] = {}
    messages_by_channel: Dict[str, List[dict]] = {}

    try:
        for channel in iter_personal_conversations(user_client):
            channels_by_id[channel["id"]] = channel
            messages = fetch_personal_messages(user_client, channel["id"], oldest.timestamp(), my_id)
            if messages:
                messages_by_channel[channel["id"]] = messages

    except SlackApiError as exc:
        raise SystemExit(f"Failed to fetch data: {exc.response['error']}")

    summaries = summarize_conversations(
        messages_by_channel=messages_by_channel,
        channels=channels_by_id,
        directory=directory,
        my_id=my_id,
        max_snippets=max_snippets,
        max_conversations=max_conversations,
    )

    summary_text = render_summary_block(summaries, oldest, now)

    if args.post:
        try:
            bot_client.chat_postMessage(channel=args.channel, text=summary_text)
            print(f"Summary posted to {args.channel}.")
        except SlackApiError as exc:
            raise SystemExit(f"Failed to post summary: {exc.response['error']}")
    else:
        print("Dry-run summary:\n")
        print(textwrap.dedent(summary_text))


if __name__ == "__main__":
    main()
