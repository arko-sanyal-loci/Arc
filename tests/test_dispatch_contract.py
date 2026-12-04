from dataclasses import FrozenInstanceError

import pytest

from core.dispatch_contract import Action, Mode, Recipient, plan_dispatch


def plan(**overrides):
    args = dict(recipient=Recipient.ARC_DIRECTOR, requested_mode=Mode.AUTO,
                action=Action.READ, target="synthetic-target", public_data_only=False,
                registered_modules=frozenset({"synthetic-target"}))
    return plan_dispatch(**(args | overrides))


@pytest.mark.parametrize("mode", [Mode.FOREGROUND, Mode.BACKGROUND])
def test_auto_respects_recipient_choice(mode):
    result = plan(recipient_preference=mode)
    assert result.mode is mode
    assert result.notification_required is (mode is Mode.BACKGROUND)
    assert result.state == "proposed"


def test_explicit_user_mode_overrides_recipient_preference():
    assert plan(requested_mode=Mode.FOREGROUND, recipient_preference=Mode.BACKGROUND).mode is Mode.FOREGROUND


@pytest.mark.parametrize("action", [Action.BUILD, Action.DEPLOY, Action.SYNC, Action.PUBLISH])
def test_mutations_require_approval_even_in_background(action):
    result = plan(action=action, requested_mode=Mode.BACKGROUND)
    assert result.approval_required and result.notification_required


@pytest.mark.parametrize("action", list(Action))
def test_public_agency_cannot_access_private_data(action):
    with pytest.raises(PermissionError):
        plan(recipient=Recipient.PUBLIC_AGENCY, action=action)


def test_public_agency_can_research_public_data():
    assert not plan(recipient=Recipient.PUBLIC_AGENCY, action=Action.RESEARCH,
                    public_data_only=True).approval_required


def test_public_agency_cannot_publish():
    with pytest.raises(PermissionError):
        plan(recipient=Recipient.PUBLIC_AGENCY, action=Action.PUBLISH, public_data_only=True)


def test_module_must_be_registered():
    with pytest.raises(PermissionError):
        plan(recipient=Recipient.MODULE, target="unregistered")
    assert plan(recipient=Recipient.MODULE).target == "synthetic-target"


def test_plan_is_immutable_and_not_an_execution_receipt():
    result = plan()
    assert result.state == "proposed"
    with pytest.raises(FrozenInstanceError):
        result.state = "completed"


def test_invalid_auto_preference():
    with pytest.raises(ValueError):
        plan(recipient_preference=Mode.AUTO)
