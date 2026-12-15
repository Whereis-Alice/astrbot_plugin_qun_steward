"""独立审查补充：自助名片授权、失效快照与协议失败原因。"""

from __future__ import annotations

from typing import Any

import pytest
from test_group_card import CALLER, GID, OTHER, CardEvent, run


@pytest.fixture
async def extra_card_event(make_config: Any, store: Any) -> CardEvent:
    return CardEvent(
        make_config(enable_llm_tools=True, perms={"set_group_card": "超管"}), store,
    )


@pytest.mark.parametrize("own", [True, False])
async def test_self_card_ignores_permission_required_for_other_members(
    extra_card_event: CardEvent, own: bool,
) -> None:
    event = extra_card_event
    await event.feature.store.set(GID, "perms", {"set_group_card": "群主"})
    assert "已修改" in await run(event, own=own)
    event.bot.set_group_card.assert_awaited_once_with(
        group_id=int(GID), user_id=int(CALLER), card="摸鱼中",
    )


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("identity", [{}, RuntimeError("身份查询失败")])
async def test_self_card_requires_known_sender_identity(
    extra_card_event: CardEvent, own: bool, identity: Any,
) -> None:
    event = extra_card_event
    event.roles[CALLER] = identity
    assert "无法确认你的群身份" in await run(event, own=own)
    event.bot.set_group_card.assert_not_called()
    event.undo.push.assert_not_called()


@pytest.mark.parametrize("snapshot", [
    RuntimeError("快照读取失败"),
    {"status": "failed", "retcode": 1, "data": {"card": "过期名片"}},
    {"status": "ok", "retcode": 0, "data": {"status": "failed", "card": "过期名片"}},
    {"role": "member", "card": 123},
])
async def test_snapshot_failure_after_authorization_keeps_success_without_undo(
    extra_card_event: CardEvent, snapshot: Any,
) -> None:
    event = extra_card_event
    caller_queries = 0

    async def member_info(*, user_id: int, **kwargs: Any) -> Any:
        nonlocal caller_queries
        if str(user_id) == CALLER:
            caller_queries += 1
            if caller_queries > 1:
                if isinstance(snapshot, Exception):
                    raise snapshot
                return snapshot
        return await event.member_info(user_id=user_id, **kwargs)

    event.bot.get_group_member_info.side_effect = member_info
    result = await run(event, own=True)
    assert "已修改" in result and "无法撤销" in result
    event.bot.set_group_card.assert_awaited_once()
    event.undo.push.assert_not_called()
    assert event.audit.record.call_args.kwargs["success"] is True


async def test_superuser_cannot_override_bot_physical_target_limit(
    extra_card_event: CardEvent,
) -> None:
    event = extra_card_event
    event.feature.config.admins_id = [CALLER]
    event.roles[OTHER] = {"role": "admin", "card": "目标管理员"}
    assert "我动不了" in await run(event, target=OTHER)
    event.bot.set_group_card.assert_not_called()


async def test_member_permission_setting_keeps_peer_identity_boundary(
    extra_card_event: CardEvent,
) -> None:
    event = extra_card_event
    await event.feature.store.set(GID, "perms", {"set_group_card": "成员"})
    assert "你动不了" in await run(event, target=OTHER)
    event.bot.set_group_card.assert_not_called()


async def test_nested_failure_reports_execution_reason_over_outer_acknowledgement(
    extra_card_event: CardEvent,
) -> None:
    event = extra_card_event
    event.bot.set_group_card.return_value = {
        "status": "ok", "retcode": 0, "message": "请求已接收",
        "data": {"status": "failed", "retcode": 1, "message": "没有权限修改名片"},
    }
    result = await run(event, own=True)
    assert "没有权限修改名片" in result
    assert "请求已接收" not in result
    assert "已修改" not in result
    assert event.audit.record.call_args.kwargs["success"] is False
    event.undo.push.assert_not_called()


async def test_nested_failure_during_undo_propagates_execution_reason(
    extra_card_event: CardEvent,
) -> None:
    event = extra_card_event
    assert "已修改" in await run(event, own=True)
    event.bot.set_group_card.return_value = {
        "status": "ok", "retcode": 0, "message": "请求已接收",
        "data": {"status": "failed", "message": "撤销时已失去管理员权限"},
    }
    with pytest.raises(RuntimeError, match="撤销时已失去管理员权限"):
        await event.undo.push.call_args.kwargs["revert"]()
    assert event.bot.set_group_card.call_args.kwargs["card"] == ""
