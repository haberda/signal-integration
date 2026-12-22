"""Normalize incoming messages without exposing raw envelopes."""

import base64
from dataclasses import asdict, dataclass, field
from typing import Any


def group_recipient(internal_id: str) -> str:
    """REST IDs wrap signal-cli's base64 ID in another base64 layer."""
    return "group." + base64.b64encode(internal_id.encode()).decode()


@dataclass(frozen=True)
class IncomingEvent:
    account: str
    sender_uuid: str | None
    sender_number: str | None
    source_device: int | None
    timestamp: int
    conversation_id: str
    conversation_kind: str

    @property
    def sender(self) -> str:
        return self.sender_uuid or self.sender_number or ""

    @property
    def dedup_key(self) -> tuple:
        return (
            self.account,
            self.sender,
            self.source_device,
            self.timestamp,
            self.conversation_id,
            type(self).__name__,
        )

    def allowed(self, senders: list[str], groups: list[str]) -> bool:
        # A group alone is never authorization to act as any of its members.
        if not any(s and s in senders for s in (self.sender_uuid, self.sender_number)):
            return False
        return self.conversation_kind == "direct" or self.conversation_id in groups

    def payload(self) -> dict:
        return {"schema_version": 1, **asdict(self)}


@dataclass(frozen=True)
class Message(IncomingEvent):
    text: str
    attachments: list[dict]
    quote: dict | None
    mentions: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Reaction(IncomingEvent):
    emoji: str
    target_author: str
    target_author_number: str | None
    target_author_uuid: str | None
    target_timestamp: int
    removed: bool

    @property
    def dedup_key(self) -> tuple:
        return (
            *super().dedup_key,
            self.target_author,
            self.target_timestamp,
            self.emoji,
            self.removed,
        )


def _envelope(raw: Any, account: str):
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("params"), dict):
        raw = raw["params"]
    if raw.get("account", account) != account:
        return None
    envelope = raw.get("envelope")
    if not isinstance(envelope, dict) or "syncMessage" in envelope:
        return None
    data = envelope.get("dataMessage")
    if not isinstance(data, dict):
        return None
    return envelope, data


def normalize_event(raw: Any, account: str) -> IncomingEvent | None:
    parts = _envelope(raw, account)
    if parts is None:
        return None
    envelope, data = parts
    if "reaction" not in data:
        return normalize_message(raw, account)
    reaction = data["reaction"]
    context = _context(envelope, data, account)
    if context is None or not isinstance(reaction, dict):
        return None
    emoji = reaction.get("emoji")
    timestamp = reaction.get("targetSentTimestamp")
    removed = reaction.get("isRemove")
    number = reaction.get("targetAuthorNumber")
    uuid = reaction.get("targetAuthorUuid")
    legacy = reaction.get("targetAuthor")
    number = number if isinstance(number, str) and number else None
    uuid = uuid if isinstance(uuid, str) and uuid else None
    if isinstance(legacy, str) and legacy:
        if legacy.startswith("+"):
            number = number or legacy
        else:
            uuid = uuid or legacy
    author = uuid or number
    if (
        not author
        or not isinstance(emoji, str)
        or not emoji
        or type(timestamp) is not int
        or timestamp <= 0
        or type(removed) is not bool
    ):
        return None
    return Reaction(*context, emoji, author, number, uuid, timestamp, removed)


def normalize_message(raw: Any, account: str) -> Message | None:
    """Accept REST/push envelopes. Ignore sync echoes and non-message events."""
    parts = _envelope(raw, account)
    if parts is None:
        return None
    envelope, data = parts
    if any(
        data.get(key) is not None
        for key in (
            "reaction",
            "remoteDelete",
            "pollCreate",
            "pollVote",
            "pollTerminate",
        )
    ):
        return None
    text = data.get("message")
    attachments = data.get("attachments", [])
    if not isinstance(attachments, list):
        return None
    if not isinstance(text, str):
        text = ""
    if not text and not attachments:
        return None
    context = _context(envelope, data, account)
    if context is None:
        return None
    safe_attachments = []
    for attachment in attachments[:20]:
        if isinstance(attachment, dict):
            safe = {
                k: v
                for k, v in attachment.items()
                if k in {"id", "contentType", "filename", "size", "width", "height"}
                and isinstance(v, (str, int))
            }
            # signal-cli 0.14.8+ marks recorded voice messages.
            if isinstance(attachment.get("isVoiceNote"), bool):
                safe["voice_note"] = attachment["isVoiceNote"]
            safe_attachments.append(safe)
    quoted = data.get("quote")
    safe_quote = None
    if isinstance(quoted, dict):
        safe_quote = {
            k: v
            for k, v in quoted.items()
            if k in {"id", "author", "text"} and isinstance(v, (str, int))
        }
    return Message(
        *context, text, safe_attachments, safe_quote, _mentions(data.get("mentions"))
    )


def _mentions(raw: Any) -> list[dict]:
    """Keep who was mentioned and where; skip entries that identify nobody."""
    if not isinstance(raw, list):
        return []
    mentions = []
    for mention in raw[:50]:
        if not isinstance(mention, dict):
            continue
        number, uuid = (
            value if isinstance(value, str) and value else None
            for value in (mention.get("number"), mention.get("uuid"))
        )
        start, length = mention.get("start"), mention.get("length")
        if (
            not (number or uuid)
            or type(start) is not int
            or type(length) is not int
            or start < 0
            or length <= 0
        ):
            continue
        mentions.append(
            {"number": number, "uuid": uuid, "start": start, "length": length}
        )
    return mentions


def _context(envelope: dict, data: dict, account: str) -> tuple | None:
    timestamp = data.get("timestamp", envelope.get("timestamp"))
    if type(timestamp) is not int or timestamp <= 0:
        return None
    number = envelope.get("sourceNumber")
    uuid = envelope.get("sourceUuid")
    source = envelope.get("source")
    if not number and isinstance(source, str) and source.startswith("+"):
        number = source
    if not uuid and isinstance(source, str) and not source.startswith("+"):
        uuid = source
    number = number if isinstance(number, str) and number else None
    uuid = uuid if isinstance(uuid, str) and uuid else None
    if not number and not uuid:
        return None
    group = data.get("groupInfo")
    if group is None:
        group = data.get("groupV2")
    if group is not None:
        # Never misclassify a malformed group message as an authorized direct message.
        if (
            not isinstance(group, dict)
            or not isinstance(group.get("groupId"), str)
            or not group["groupId"]
        ):
            return None
        conversation = group_recipient(group["groupId"])
        kind = "group"
    else:
        conversation = number or uuid
        kind = "direct"
    device = envelope.get("sourceDevice")
    return (
        account,
        uuid,
        number,
        device if type(device) is int else None,
        timestamp,
        conversation,
        kind,
    )
