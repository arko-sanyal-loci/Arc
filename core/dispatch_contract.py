"""Plan a chat dispatch without executing, queuing, or granting authorization."""

from dataclasses import dataclass
from enum import Enum


class Recipient(str, Enum):
    PUBLIC_AGENCY = "public_agency"
    USER_ADMIN = "user_admin"
    ARC_DIRECTOR = "arc_director"
    MODULE = "module"


class Mode(str, Enum):
    AUTO = "auto"
    FOREGROUND = "foreground"
    BACKGROUND = "background"


class Action(str, Enum):
    READ = "read"
    RESEARCH = "research"
    BUILD = "build"
    DEPLOY = "deploy"
    SYNC = "sync"
    PUBLISH = "publish"


@dataclass(frozen=True)
class DispatchPlan:
    recipient: Recipient
    mode: Mode
    action: Action
    target: str
    approval_required: bool
    notification_required: bool
    # This is a proposed plan, never proof of execution or queue acceptance.
    state: str = "proposed"


def plan_dispatch(*, recipient: Recipient, requested_mode: Mode, action: Action,
                  target: str, public_data_only: bool, registered_modules: frozenset[str],
                  recipient_preference: Mode = Mode.FOREGROUND) -> DispatchPlan:
    """Inputs MUST come from a server-validated, authenticated task context.

    Public-data classification and module registry are server-owned, not claims
    accepted from a chat payload. Authorization and approval are checked again
    by the execution service; no plan itself is a capability.
    """
    if not isinstance(recipient, Recipient) or not isinstance(requested_mode, Mode):
        raise ValueError("invalid recipient or execution mode")
    if not isinstance(action, Action):
        raise ValueError("invalid action")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("target is required")
    if recipient is Recipient.MODULE and target not in registered_modules:
        raise PermissionError("unregistered module")
    if recipient is Recipient.PUBLIC_AGENCY and (
        public_data_only is not True or action not in (Action.READ, Action.RESEARCH)
    ):
        raise PermissionError("public agency is restricted to public read/research")
    mode = requested_mode
    if mode is Mode.AUTO:
        if recipient_preference not in (Mode.FOREGROUND, Mode.BACKGROUND):
            raise ValueError("recipient must choose a concrete mode")
        mode = recipient_preference
    return DispatchPlan(
        recipient=recipient, mode=mode, action=action, target=target,
        approval_required=action not in (Action.READ, Action.RESEARCH),
        notification_required=mode is Mode.BACKGROUND,
    )
