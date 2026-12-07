"""
WhatsApp Message Schema for Pub/Sub Event-Driven Architecture

Defines the standard message envelope for all WhatsApp messages sent via Pub/Sub.
This decouples message senders from the gateway implementation details.
"""

import json
from dataclasses import dataclass, asdict, fields
from typing import Optional, List
from enum import Enum


class MessageType(str, Enum):
    """Types of WhatsApp messages supported."""
    TEXT_DM = "text_dm"           # Direct message to individual
    TEXT_GROUP = "text_group"     # Message to group chat
    POLL = "poll"                 # Create poll in group
    IMAGE = "image"               # Send image with caption
    REACTION = "reaction"         # The sending account's reaction on a message ('' takes it off; 0.33.0)
    EDIT = "edit"                 # New words for a message the sending account sent itself (0.57.0)
    DELETE = "delete"             # A message taken out of the chat for everyone (0.59.0)


@dataclass
class WhatsAppMessage:
    """
    Standard message envelope for all WhatsApp messages.

    Attributes:
        message_type: Type of message (DM, group, poll, image)
        recipient_id: Phone ID (123...@c.us) or Group ID (123...@g.us)
        content: Text content or poll question
        correlation_id: Unique ID for tracking/debugging
        dry_run: If True, log but don't actually send
        include_signature: If True, the host's sender prepends its signature
        include_joke: If True, the host's sender appends one of its jokes
        poll_options: List of poll option strings (for POLL type)
        poll_multiple_answers: Allow multiple answers in poll
        image_url: URL of image to send (for IMAGE type)
        image_caption: Caption for image
        source: Identifier for the sending service (e.g., "court-booking")
        timestamp: ISO format timestamp when message was created
        reaction_to: The WhatsApp id of the message reacted on (for REACTION type; `content` is the emoji, '' to
            take the account's reaction off). WhatsApp keeps one reaction an account on a message, so a new one
            replaces the account's last.
        edit_of: The WhatsApp id of the message whose words are changed (for EDIT type; `content` is the new
            words). Only a message the sending account sent itself, words only, within WhatsApp's 15 minutes.
        delete_of: The WhatsApp id of the message taken out of the chat for everyone (for DELETE type; `content`
            is not used). The sending account's own message, or anyone's in a group it administers.
        quoted_id: The WhatsApp id of the message this one answers (TEXT_GROUP, TEXT_DM and IMAGE; 0.61.0): the
            sender passes it as the gateway's quotedMessageId, so WhatsApp shows it as a reply to that message.
    """
    message_type: MessageType
    recipient_id: str
    content: str
    correlation_id: Optional[str] = None
    dry_run: bool = False
    include_signature: bool = False
    include_joke: bool = False
    poll_options: Optional[List[str]] = None
    poll_multiple_answers: bool = True
    image_url: Optional[str] = None
    image_caption: Optional[str] = None
    source: Optional[str] = None
    timestamp: Optional[str] = None
    reaction_to: Optional[str] = None
    edit_of: Optional[str] = None
    delete_of: Optional[str] = None
    quoted_id: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        d = asdict(self)
        # Convert enum to string value
        d['message_type'] = self.message_type.value
        return d

    def to_json(self) -> str:
        """Serialize to JSON for Pub/Sub message data."""
        return json.dumps(self.to_dict())

    @classmethod
    def from_dict(cls, data: dict) -> 'WhatsAppMessage':
        """Create from dictionary. A key this version does not know (one a newer publisher added) is left out, never
        a TypeError: a reader on this kit takes a message from a newer one (0.61.0)."""
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in known}
        # Convert string back to enum
        if isinstance(data.get('message_type'), str):
            data['message_type'] = MessageType(data['message_type'])
        return cls(**data)

    @classmethod
    def from_json(cls, json_str: str) -> 'WhatsAppMessage':
        """Deserialize from JSON."""
        data = json.loads(json_str)
        return cls.from_dict(data)

    def validate(self) -> None:
        """
        Validate the message has required fields for its type.

        Raises:
            ValueError: If required fields are missing
        """
        if not self.recipient_id:
            raise ValueError("recipient_id is required")

        if self.message_type == MessageType.POLL:
            if not self.poll_options or len(self.poll_options) < 2:
                raise ValueError("poll_options requires at least 2 options")
            if not self.content:
                raise ValueError("content (poll question) is required for POLL type")

        elif self.message_type == MessageType.IMAGE:
            if not self.image_url:
                raise ValueError("image_url is required for IMAGE type")

        elif self.message_type in (MessageType.TEXT_DM, MessageType.TEXT_GROUP):
            if not self.content:
                raise ValueError("content is required for text messages")

        elif self.message_type == MessageType.REACTION:
            # content may be '': that takes the reaction off
            if not self.reaction_to:
                raise ValueError("reaction_to (the message's WhatsApp id) is required for REACTION type")

        elif self.message_type == MessageType.EDIT:
            if not self.edit_of:
                raise ValueError("edit_of (the message's WhatsApp id) is required for EDIT type")
            if not self.content:
                raise ValueError("content (the new words) is required for EDIT type")

        elif self.message_type == MessageType.DELETE:
            if not self.delete_of:
                raise ValueError("delete_of (the message's WhatsApp id) is required for DELETE type")


# Convenience factory functions
def create_dm(
    phone_id: str,
    message: str,
    source: str = None,
    dry_run: bool = False,
    include_signature: bool = False,
    include_joke: bool = False,
    correlation_id: str = None
) -> WhatsAppMessage:
    """Create a direct message to an individual."""
    return WhatsAppMessage(
        message_type=MessageType.TEXT_DM,
        recipient_id=phone_id,
        content=message,
        source=source,
        dry_run=dry_run,
        include_signature=include_signature,
        include_joke=include_joke,
        correlation_id=correlation_id
    )


def create_group_message(
    group_id: str,
    message: str,
    source: str = None,
    dry_run: bool = False,
    include_signature: bool = False,
    include_joke: bool = False,
    correlation_id: str = None,
    quoted_id: str = None
) -> WhatsAppMessage:
    """Create a message to a group chat; `quoted_id`, the WhatsApp id of the message it answers, makes it a reply."""
    return WhatsAppMessage(
        message_type=MessageType.TEXT_GROUP,
        recipient_id=group_id,
        content=message,
        source=source,
        dry_run=dry_run,
        include_signature=include_signature,
        include_joke=include_joke,
        correlation_id=correlation_id,
        quoted_id=quoted_id or None
    )


def create_poll(
    group_id: str,
    question: str,
    options: List[str],
    multiple_answers: bool = True,
    source: str = None,
    dry_run: bool = False
) -> WhatsAppMessage:
    """Create a poll in a group chat (signature/joke not applicable)."""
    return WhatsAppMessage(
        message_type=MessageType.POLL,
        recipient_id=group_id,
        content=question,
        poll_options=options,
        poll_multiple_answers=multiple_answers,
        source=source,
        dry_run=dry_run
    )


def create_image(
    recipient_id: str,
    image_url: str,
    caption: str = "",
    source: str = None,
    dry_run: bool = False,
    include_signature: bool = False,
    correlation_id: str = None,
    quoted_id: str = None
) -> WhatsAppMessage:
    """Create an image message with optional caption; `quoted_id`, the WhatsApp id of the message it answers, makes it
    a reply (0.61.0).

    correlation_id is the sender's dedup key, same as for text. It was missing
    here, so an image could only ever get a fresh UUID -- fine for a one-off,
    wrong for anything scheduled, where a re-run must not re-send.
    """
    return WhatsAppMessage(
        message_type=MessageType.IMAGE,
        recipient_id=recipient_id,
        content=caption,
        image_url=image_url,
        image_caption=caption,
        source=source,
        dry_run=dry_run,
        include_signature=include_signature,
        correlation_id=correlation_id,
        quoted_id=quoted_id or None
    )


def create_reaction(
    chat_id: str,
    message_id: str,
    emoji: str = "",
    source: str = None,
    dry_run: bool = False,
    correlation_id: str = None
) -> WhatsAppMessage:
    """Create the sending account's reaction on a message in a chat (0.33.0): `emoji` on the message whose WhatsApp
    id is `message_id`, '' to take the account's reaction off. One reaction an account on a message is WhatsApp's
    rule, so the newest replaces the last. correlation_id is the sender's dedup key: make it differ per change (the
    emoji and its moment), or a second, different reaction on the same message is dropped as a duplicate."""
    return WhatsAppMessage(
        message_type=MessageType.REACTION,
        recipient_id=chat_id,
        content=emoji or "",
        reaction_to=message_id,
        source=source,
        dry_run=dry_run,
        correlation_id=correlation_id
    )


def create_edit(
    chat_id: str,
    message_id: str,
    text: str,
    source: str = None,
    dry_run: bool = False,
    correlation_id: str = None
) -> WhatsAppMessage:
    """Create new words for a message the sending account sent itself (0.57.0): `text` in place of the words of the
    message whose WhatsApp id is `message_id` in `chat_id`. WhatsApp makes an edit only within 15 minutes of the
    message's sending (wa_gateway.EDIT_WINDOW_SECONDS), words only, and tells the chat nothing new. correlation_id is
    the sender's dedup key: make it differ per edit, or a second edit of the same message is dropped as a duplicate."""
    return WhatsAppMessage(
        message_type=MessageType.EDIT,
        recipient_id=chat_id,
        content=text or "",
        edit_of=message_id,
        source=source,
        dry_run=dry_run,
        correlation_id=correlation_id
    )


def create_delete(
    chat_id: str,
    message_id: str,
    source: str = None,
    dry_run: bool = False,
    correlation_id: str = None
) -> WhatsAppMessage:
    """Create the removal of a message from a chat for everyone (0.59.0): the message whose WhatsApp id is
    `message_id` in `chat_id`, the sending account's own or, in a group it administers, anyone's. It carries no
    words. correlation_id is the sender's dedup key: one per message deleted."""
    return WhatsAppMessage(
        message_type=MessageType.DELETE,
        recipient_id=chat_id,
        content="",
        delete_of=message_id,
        source=source,
        dry_run=dry_run,
        correlation_id=correlation_id
    )
