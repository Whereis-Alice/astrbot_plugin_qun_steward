from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from astrbot_plugin_qun_steward.core.llm_event import resolve_cron_group_event
from astrbot_plugin_qun_steward.main import QunStewardPlugin
from test_group_card import CALLER, GID, OTHER, CardEvent


class _CronManager:
    def __init__(self, jobs: list[Any]) -> None:
        self.jobs = jobs

    async def list_jobs(self) -> list[Any]:
        return self.jobs


class _Context:
    def __init__(self, payload: dict[str, Any], *, self_id: str = "3385375303") -> None:
        job = SimpleNamespace(job_id="cron-1", job_type="active_agent", payload=payload)
        self.cron_manager = _CronManager([job])
        self.bot = SimpleNamespace(_self_id=self_id)
        self.platform_ids: list[str] = []

    def get_platform_inst(self, platform_id: str) -> Any:
        self.platform_ids.append(platform_id)
        return SimpleNamespace(get_client=lambda: self.bot)


class _ConnectedOneBot:
    def __init__(self, connected_ids: list[str], group_members: set[str]) -> None:
        self._wsr_api_clients = {user_id: object() for user_id in connected_ids}
        self.group_members = group_members
        self.calls: list[dict[str, Any]] = []

    async def get_group_member_info(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        user_id = str(kwargs.get("user_id"))
        if user_id in self.group_members:
            return {"status": "ok", "retcode": 0, "data": {"role": "admin"}}
        return {"status": "failed", "retcode": 100, "message": "not in group"}


class _CardCronContext:
    def __init__(self, bot: Any) -> None:
        payload = {
            "session": f"default:GroupMessage:{GID}",
            "sender_id": CALLER,
            "sender_name": "群友",
        }
        self.cron_manager = _CronManager(
            [SimpleNamespace(job_id="cron-1", job_type="active_agent", payload=payload)]
        )
        self.bot = bot

    def get_platform_inst(self, platform_id: str) -> Any:
        assert platform_id == "default"
        return SimpleNamespace(get_client=lambda: self.bot)


class _WakeupEvent:
    source = "cron"
    source_id = "cron-1"
    unified_msg_origin = "default:GroupMessage:1061036726"
    message_obj = SimpleNamespace(message=[], message_id="wake-1", raw_message="task")

    def get_platform_name(self) -> str:
        return "aiocqhttp"

    def get_platform_id(self) -> str:
        return "default"


def _payload(**overrides: Any) -> dict[str, Any]:
    return {
        "session": "default:GroupMessage:1061036726",
        "sender_id": "2127074778",
        "note": "Task note is not used as an identity source.",
        **overrides,
    }


@pytest.mark.asyncio
async def test_cron_event_uses_structured_task_identity_and_matching_bot() -> None:
    context = _Context(_payload())

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert error is None
    assert adapted.get_group_id() == "1061036726"
    assert adapted.get_sender_id() == "2127074778"
    assert adapted.get_sender_name() == "2127074778"
    assert adapted.get_self_id() == "3385375303"
    assert adapted.bot._client is context.bot
    assert adapted.message_obj.group_id == "1061036726"
    assert adapted.message_obj.sender.user_id == "2127074778"
    assert context.platform_ids == ["default"]


@pytest.mark.asyncio
async def test_non_cron_event_passes_through_unchanged() -> None:
    event = SimpleNamespace(source="plugin")

    adapted, error = await resolve_cron_group_event(None, event)

    assert adapted is event
    assert error is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "expected_error"),
    [
        (_payload(session="default:GroupMessage:999"), "匹配"),
        (_payload(sender_id="System"), "发起者"),
        (_payload(group_id="999"), "群号"),
        (_payload(self_id="1111111111"), "机器人账号"),
    ],
)
async def test_cron_event_rejects_untrusted_or_mismatched_identity(
    payload: dict[str, Any], expected_error: str
) -> None:
    context = _Context(payload)

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert adapted is None
    assert error is not None
    assert expected_error in error


@pytest.mark.asyncio
async def test_cron_event_rejects_missing_creator() -> None:
    context = _Context({"session": "default:GroupMessage:1061036726"})

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert adapted is None
    assert error is not None


@pytest.mark.asyncio
async def test_cron_event_reads_onebot_connected_client_id_and_routes_api_calls() -> None:
    context = _Context(_payload())
    context.bot = _ConnectedOneBot(["3385375303"], set())

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert error is None
    assert adapted.get_self_id() == "3385375303"
    await adapted.bot.get_group_member_info(group_id=1061036726, user_id=2127074778)
    assert context.bot.calls == [
        {
            "group_id": 1061036726,
            "user_id": 2127074778,
            "self_id": "3385375303",
        }
    ]


@pytest.mark.asyncio
async def test_cron_event_uniquely_matches_bot_in_group_when_adapter_has_multiple_bots() -> None:
    context = _Context(_payload())
    context.bot = _ConnectedOneBot(["111", "222"], {"222"})

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert error is None
    assert adapted.get_self_id() == "222"
    assert [call["self_id"] for call in context.bot.calls] == ["111", "222"]


@pytest.mark.asyncio
async def test_cron_event_rejects_ambiguous_bots_in_target_group() -> None:
    context = _Context(_payload())
    context.bot = _ConnectedOneBot(["111", "222"], {"111", "222"})

    adapted, error = await resolve_cron_group_event(context, _WakeupEvent())

    assert adapted is None
    assert error is not None
    assert "多个机器人" in error


class _CardWakeupEvent(_WakeupEvent):
    def __init__(self) -> None:
        self.unified_msg_origin = f"default:GroupMessage:{GID}"


@pytest.mark.asyncio
async def test_cron_group_tools_recheck_live_permissions_for_self_and_other_member(
    make_config: Any, store: Any
) -> None:
    card_event = CardEvent(
        make_config(enable_llm_tools=True, perms={"set_group_card": "管理员"}), store
    )
    card_event.bot._self_id = "20002"
    plugin = card_event.plugin
    plugin.context = _CardCronContext(card_event.bot)

    self_card = [
        item
        async for item in QunStewardPlugin.llm_set_my_group_card(
            plugin, _CardWakeupEvent(), "定时改名测试"
        )
    ]
    assert "已修改" in self_card[0]
    card_event.bot.set_group_card.assert_awaited_once_with(
        group_id=int(GID), user_id=int(CALLER), card="定时改名测试", self_id="20002"
    )

    other_card = [
        item
        async for item in QunStewardPlugin.llm_set_group_card(
            plugin, _CardWakeupEvent(), int(OTHER), "不应执行"
        )
    ]
    assert "你没管理员权限" in other_card[0]
    card_event.bot.set_group_card.assert_awaited_once()


@pytest.mark.asyncio
async def test_cron_recall_requires_an_explicit_message_id() -> None:
    output = [
        item
        async for item in QunStewardPlugin.llm_delete_msg(
            SimpleNamespace(context=None), _WakeupEvent()
        )
    ]

    assert output == ["定时任务没有当前引用消息；撤回时必须提供明确的群消息 ID。"]
