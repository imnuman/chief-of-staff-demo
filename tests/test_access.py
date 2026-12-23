from datetime import date, datetime, timezone

import pytest

from cos.access import AccessGate, DemoPolicy, Verdict

OWNER = 1
DAY1 = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
DAY2 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)


def gate(**overrides):
    policy = DemoPolicy(
        enabled=True,
        access_codes=frozenset({"BAOBAB-7Q2"}),
        codes_expire=date(2026, 12, 29),
        messages_per_visitor_per_day=3,
        daily_budget_usd=1.0,
        max_visitors=2,
        max_failed_codes=2,
    )
    return AccessGate(owner_chat_id=OWNER, policy=DemoPolicy(**{**policy.__dict__, **overrides}))


def test_owner_is_always_allowed_and_never_limited():
    g = gate()
    for _ in range(10):
        assert g.check_message(OWNER, DAY1) is Verdict.OK
    g.record_cost(OWNER, 5.0, DAY1)
    assert g.check_message(OWNER, DAY1) is Verdict.OK


def test_stranger_without_code_is_refused():
    assert gate().check_message(99, DAY1) is Verdict.NOT_AUTHORIZED


def test_valid_code_admits_visitor():
    g = gate()
    assert g.redeem(99, "baobab-7q2 ", DAY1) is Verdict.OK  # case and whitespace tolerant
    assert g.check_message(99, DAY1) is Verdict.OK


def test_wrong_code_counts_failures_then_locks():
    g = gate()
    assert g.redeem(99, "nope", DAY1) is Verdict.BAD_CODE
    assert g.redeem(99, "nope", DAY1) is Verdict.BAD_CODE
    assert g.redeem(99, "BAOBAB-7Q2", DAY1) is Verdict.LOCKED


def test_expired_code_is_refused():
    g = gate()
    assert g.redeem(99, "BAOBAB-7Q2", datetime(2026, 12, 30, tzinfo=timezone.utc)) is Verdict.EXPIRED


def test_expiry_also_ends_existing_visitor_access():
    g = gate()
    g.redeem(99, "BAOBAB-7Q2", DAY1)
    assert g.check_message(99, datetime(2026, 12, 30, tzinfo=timezone.utc)) is Verdict.EXPIRED


def test_demo_disabled_refuses_everyone_but_owner():
    g = gate(enabled=False)
    assert g.redeem(99, "BAOBAB-7Q2", DAY1) is Verdict.DISABLED
    assert g.check_message(OWNER, DAY1) is Verdict.OK


def test_visitor_message_limit_resets_next_day():
    g = gate()
    g.redeem(99, "BAOBAB-7Q2", DAY1)
    for _ in range(3):
        assert g.check_message(99, DAY1) is Verdict.OK
        g.record_message(99, DAY1)
    assert g.check_message(99, DAY1) is Verdict.VISITOR_LIMIT
    assert g.check_message(99, DAY2) is Verdict.OK


def test_daily_budget_pauses_visitors_not_owner():
    g = gate()
    g.redeem(99, "BAOBAB-7Q2", DAY1)
    g.record_cost(99, 0.6, DAY1)
    g.record_cost(OWNER, 0.6, DAY1)  # owner spend counts toward the pot too
    assert g.check_message(99, DAY1) is Verdict.BUDGET_SPENT
    assert g.check_message(OWNER, DAY1) is Verdict.OK
    assert g.check_message(99, DAY2) is Verdict.OK


def test_max_visitors():
    g = gate()
    assert g.redeem(10, "BAOBAB-7Q2", DAY1) is Verdict.OK
    assert g.redeem(11, "BAOBAB-7Q2", DAY1) is Verdict.OK
    assert g.redeem(12, "BAOBAB-7Q2", DAY1) is Verdict.FULL
    assert g.redeem(10, "BAOBAB-7Q2", DAY1) is Verdict.OK  # re-redeeming is fine


def test_record_cost_ignores_missing_or_negative():
    g = gate()
    g.record_cost(99, None, DAY1)
    g.record_cost(99, -3.0, DAY1)
    assert g.spent_today(DAY1) == 0.0


def test_is_visitor():
    g = gate()
    g.redeem(99, "BAOBAB-7Q2", DAY1)
    assert g.is_allowed_chat(99) and g.is_allowed_chat(OWNER) and not g.is_allowed_chat(5)


@pytest.mark.parametrize("verdict", list(Verdict))
def test_every_verdict_has_a_user_message(verdict):
    assert verdict.message
