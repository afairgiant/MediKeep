"""What a tool hands back to the server, and the errors an agent is allowed to see."""

from dataclasses import dataclass
from typing import Any, Callable, Optional


class ToolError(Exception):
    """A problem with a call that the agent is told about, as a tool result (not a protocol error).

    The message names the argument and the rule; it never holds record data or internals.
    """


class NotFound(ToolError):
    """The one answer for every record an agent may not see, or that does not exist.

    Missing, forged, foreign, another patient's and not-allowed all read the same:
    only the security log, through reason, tells them apart.
    """

    def __init__(self, subject: str, kind: str, reason: str):
        super().__init__(f"{subject} could not be found or does not exist.")
        self.kind = kind
        self.reason = reason


@dataclass
class ToolResult:  # pylint: disable=too-many-instance-attributes
    """A tool's output, and what to put in the activity log about the call."""

    data: dict[str, Any]
    # The patient the call read from and the record it opened, as database ids
    patient_id: Optional[int] = None
    entity_id: Optional[int] = None
    # Override the tool's defaults, which cannot know the kind of record asked for
    entity_type: Optional[str] = None
    description: Optional[str] = None
    # Counts and names only, never record contents
    details: Optional[dict[str, Any]] = None
    # Set when an empty answer hides a denial: the real reason, for the security log.
    # Such a call is not written to the activity log.
    denied: Optional[str] = None
    # A write tool's change: CREATED or UPDATED, and the record it saved. The
    # activity entry for it is written in the same transaction, in place of VIEWED.
    action: Optional[str] = None
    entity: Any = None
    # Work that must wait until the change has committed, such as moving a deleted
    # record's files to the trash; it never fails the call
    after_commit: Optional[Callable[[], None]] = None
