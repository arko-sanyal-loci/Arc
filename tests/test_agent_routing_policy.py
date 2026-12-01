import pytest
from core.agent_routing_policy import RequestBudget, TaskGrade, plan_task

MODELS = {TaskGrade.LIGHT: 'light:test', TaskGrade.STANDARD: 'standard:test', TaskGrade.DEEP: 'deep:test'}


def plan(**kwargs):
    return plan_task(models_by_grade=MODELS, installed_models=set(MODELS.values()), **kwargs)


def test_default_standard_and_explicit_light():
    assert plan().grade == TaskGrade.STANDARD
    assert plan(minimum_grade=TaskGrade.LIGHT).model == 'light:test'


def test_tool_task_has_standard_floor():
    assert plan(minimum_grade=TaskGrade.LIGHT, requires_tools=True).grade == TaskGrade.STANDARD


@pytest.mark.parametrize('flag', ['critical', 'uncertain', 'end_to_end', 'cross_system'])
def test_high_impact_tasks_never_downgrade(flag):
    r = plan(minimum_grade=TaskGrade.LIGHT, **{flag: True})
    assert r.grade == TaskGrade.DEEP and r.model == 'deep:test'


def test_missing_deep_model_fails_closed():
    with pytest.raises(LookupError):
        plan_task(models_by_grade=MODELS, installed_models=['light:test'], end_to_end=True)


def test_budget_reserves_failed_attempts_and_clamps_last_grant():
    b = RequestBudget(total_output_tokens=100, max_attempts=3, deadline_seconds=10)
    assert [b.reserve(60), b.reserve(60), b.reserve(60)] == [60, 40, 0]
    assert b.reserved_tokens == 100 and b.attempts == 2


def test_attempt_cap():
    b = RequestBudget(total_output_tokens=100, max_attempts=2, deadline_seconds=10)
    assert [b.reserve(1), b.reserve(1), b.reserve(1)] == [1, 1, 0]


def test_deadline_is_monotonic():
    now = [0.0]
    b = RequestBudget(total_output_tokens=100, max_attempts=3, deadline_seconds=1, clock=lambda: now[0])
    assert b.reserve(10) == 10
    now[0] = 1.0
    assert b.remaining_seconds() == 0 and b.reserve(10) == 0


def test_illustrative_workload_uses_smaller_requested_output_ceilings():
    grades = [TaskGrade.LIGHT]*6 + [TaskGrade.STANDARD]*4 + [TaskGrade.DEEP]*2
    graded = sum(plan(minimum_grade=g).per_attempt_tokens for g in grades)
    all_deep = 12 * plan(minimum_grade=TaskGrade.DEEP).per_attempt_tokens
    assert graded == 7680 and all_deep == 18432
