"""LLM 修改群名片的本人边界、权限、审计和原值撤销。"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from astrbot.api.message_components import At, Reply
from astrbot_plugin_qun_steward.core.permission import PermissionResolver
from astrbot_plugin_qun_steward.features.base import FeatureContext
from astrbot_plugin_qun_steward.features.moderation import ModerationFeature
from astrbot_plugin_qun_steward.main import QunStewardPlugin

GID, BOT, CALLER, OTHER = "10001", "20002", "30003", "40004"


class CardEvent:
    def __init__(self, config: Any, store: Any) -> None:
        self.group_id = GID
        self.platform = "aiocqhttp"
        self.roles: dict[str, Any] = {
            BOT: {"role": "admin", "card": "机器人"},
            CALLER: {"role": "member", "card": "", "nickname": "原昵称"},
            OTHER: {"role": "member", "card": "他人的名片"},
        }
        self.messages = [At(qq=OTHER), Reply(id="12345", sender_id=int(OTHER))]
        self.bot = SimpleNamespace(
            get_group_member_info=AsyncMock(side_effect=self.member_info),
            set_group_card=AsyncMock(return_value=None),
        )
        self.audit = SimpleNamespace(record=AsyncMock())
        self.undo = SimpleNamespace(push=Mock())
        self.send = AsyncMock(side_effect=AssertionError("工具不能直接向群发送消息"))
        self.set_result = Mock(side_effect=AssertionError("工具不能设置群消息结果"))
        self.plain_result = Mock(side_effect=AssertionError("工具不能构造群消息结果"))
        self.permissions = PermissionResolver(config, store)
        self.feature = ModerationFeature(FeatureContext(
            context=None, config=config, store=store, permissions=self.permissions,
            audit=self.audit, undo=self.undo, groups=None, db=None, to_image=None,
        ))
        self.plugin = SimpleNamespace(
            cfg=config, permissions=self.permissions, moderation=self.feature,
        )

    async def member_info(self, *, user_id: int, **kwargs: Any) -> Any:
        info = self.roles.get(str(user_id), {})
        if isinstance(info, Exception):
            raise info
        return info

    def get_group_id(self) -> str:
        return self.group_id

    def get_platform_name(self) -> str:
        return self.platform

    def get_self_id(self) -> str:
        return BOT

    def get_sender_id(self) -> str:
        return CALLER

    def get_sender_name(self) -> str:
        return "原昵称"

    def get_messages(self) -> list[Any]:
        return self.messages


@pytest.fixture
async def card_event(make_config: Any, store: Any) -> CardEvent:
    return CardEvent(make_config(enable_llm_tools=True, perms={"set_group_card": "管理员"}), store)


async def run(event: CardEvent, *, target: Any = CALLER, card: Any = "摸鱼中", own: bool = False) -> str:
    if own:
        output = [part async for part in QunStewardPlugin.llm_set_my_group_card(
            event.plugin, event, card,
        )]
    else:
        output = [part async for part in QunStewardPlugin.llm_set_group_card(
            event.plugin, event, target, card, need_auth=False,
        )]
    assert len(output) == 1
    event.send.assert_not_called()
    event.set_result.assert_not_called()
    event.plain_result.assert_not_called()
    return output[0]


@pytest.mark.parametrize("own", [True, False])
async def test_member_can_only_modify_own_card(card_event: CardEvent, own: bool) -> None:
    result = await run(card_event, own=own)
    assert "已修改" in result
    card_event.bot.set_group_card.assert_awaited_once_with(
        group_id=int(GID), user_id=int(CALLER), card="摸鱼中",
    )
    log = card_event.audit.record.call_args.kwargs
    assert log["source"] == "llm" and log["operator_id"] == CALLER
    assert log["target_id"] == CALLER and log["success"] is True


async def test_self_tool_has_no_model_supplied_target() -> None:
    assert list(inspect.signature(QunStewardPlugin.llm_set_my_group_card).parameters) == [
        "self", "event", "card",
    ]


async def test_member_cannot_modify_other_even_with_need_auth_false(card_event: CardEvent) -> None:
    assert "你没管理员权限" in await run(card_event, target=OTHER)
    card_event.bot.set_group_card.assert_not_called()


async def test_group_permission_override_for_others_still_applies(card_event: CardEvent) -> None:
    card_event.roles[CALLER] = {"role": "admin", "card": "管理"}
    await card_event.feature.store.set(GID, "perms", {"set_group_card": "群主"})
    assert "你没群主权限" in await run(card_event, target=OTHER)
    card_event.bot.set_group_card.assert_not_called()


async def test_configured_high_member_can_modify_lower_member(card_event: CardEvent) -> None:
    card_event.roles[CALLER] = {"role": "member", "level": 60, "card": "活跃成员"}
    await card_event.feature.store.set(GID, "perms", {"set_group_card": "高等级成员"})
    assert "已修改" in await run(card_event, target=OTHER)
    assert card_event.bot.set_group_card.call_args.kwargs["user_id"] == int(OTHER)


async def test_target_identity_hierarchy_is_preserved(card_event: CardEvent) -> None:
    card_event.roles[CALLER] = {"role": "admin", "card": "管理"}
    card_event.roles[OTHER] = {"role": "owner", "card": "群主"}
    assert "动不了" in await run(card_event, target=OTHER)
    card_event.bot.set_group_card.assert_not_called()


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("role", ["member", ""])
async def test_bot_needs_known_group_admin_role(card_event: CardEvent, own: bool, role: str) -> None:
    card_event.roles[BOT] = {"role": role}
    result = await run(card_event, own=own)
    assert "无法" in result
    card_event.bot.set_group_card.assert_not_called()


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("kind", ["disabled", "private", "other_platform"])
async def test_switch_and_group_platform_boundary(card_event: CardEvent, own: bool, kind: str) -> None:
    if kind == "disabled":
        card_event.feature.config.enable_llm_tools = False
    elif kind == "private":
        card_event.group_id = ""
    else:
        card_event.platform = "discord"
    result = await run(card_event, own=own)
    assert any(word in result for word in ("未开启", "仅支持"))
    card_event.bot.set_group_card.assert_not_called()
    card_event.bot.get_group_member_info.assert_not_called()


@pytest.mark.parametrize("target", [True, False, 0, -1, 1.5, "", "abc", "１２３", "1" * 21])
async def test_invalid_target_does_not_call_protocol(card_event: CardEvent, target: Any) -> None:
    assert "正整数" in await run(card_event, target=target)
    card_event.bot.set_group_card.assert_not_called()


async def test_zero_padded_id_is_still_current_user(card_event: CardEvent) -> None:
    assert "已修改" in await run(card_event, target="00" + CALLER)
    assert card_event.bot.set_group_card.call_args.kwargs["user_id"] == int(CALLER)


@pytest.mark.parametrize("original", ["", "原始名片"])
@pytest.mark.parametrize("wrapped", [True, False])
async def test_undo_restores_raw_card_including_empty(
    card_event: CardEvent, original: str, wrapped: bool,
) -> None:
    info: Any = {"role": "member", "card": original, "nickname": "QQ昵称"}
    if wrapped:
        info = {"status": "ok", "retcode": 0, "data": info}
    card_event.roles[CALLER] = info
    assert "已修改" in await run(card_event, own=True)
    await card_event.undo.push.call_args.kwargs["revert"]()
    assert card_event.bot.set_group_card.call_args.kwargs["card"] == original


async def test_unknown_original_card_has_no_guessed_undo(card_event: CardEvent) -> None:
    card_event.roles[CALLER] = {"role": "member", "nickname": "昵称"}
    assert "无法撤销" in await run(card_event)
    card_event.bot.set_group_card.assert_awaited_once()
    card_event.undo.push.assert_not_called()


@pytest.mark.parametrize("response", [
    {"status": "failed", "retcode": 100, "message": "不允许改名"},
    {"status": "ok", "retcode": 0, "data": {"retcode": 1, "message": "不允许改名"}},
    RuntimeError("不允许改名"),
])
async def test_protocol_failures_never_report_success(card_event: CardEvent, response: Any) -> None:
    if isinstance(response, Exception):
        card_event.bot.set_group_card.side_effect = response
    else:
        card_event.bot.set_group_card.return_value = response
    result = await run(card_event)
    assert "失败" in result and "已修改" not in result
    assert card_event.audit.record.call_args.kwargs["success"] is False
    assert card_event.audit.record.call_args.kwargs["source"] == "llm"
    card_event.undo.push.assert_not_called()


async def test_clear_card_and_failed_undo(card_event: CardEvent) -> None:
    assert "已清除" in await run(card_event, card="", own=True)
    assert card_event.bot.set_group_card.call_args.kwargs["card"] == ""
    card_event.bot.set_group_card.return_value = {"status": "failed", "message": "撤销失败"}
    with pytest.raises(RuntimeError, match="撤销失败"):
        await card_event.undo.push.call_args.kwargs["revert"]()


@pytest.mark.parametrize("card", [None, 123, [], {}])
async def test_invalid_card_cannot_be_stringified(card_event: CardEvent, card: Any) -> None:
    assert "必须是文字" in await run(card_event, card=card)
    card_event.bot.set_group_card.assert_not_called()
