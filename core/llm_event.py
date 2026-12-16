"""Recover trusted QQ group identity for plugin tools invoked by Agent Cron."""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from functools import wraps
from types import SimpleNamespace
from typing import Any

from .protocol import as_dict, extract_failure


def _positive_id(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    value = str(value or "").strip()
    if not value.isascii() or not value.isdecimal() or int(value) <= 0:
        return None
    return value


def _group_session(umo: str) -> tuple[str, str] | None:
    platform_id, separator, remainder = umo.partition(":")
    message_type, separator, group_id = remainder.partition(":")
    group_id = _positive_id(group_id)
    if not separator or not platform_id or message_type != "GroupMessage" or not group_id:
        return None
    return platform_id, group_id


class _MessageView:
    """Expose the wakeup message while presenting its verified QQ identities."""

    def __init__(
        self,
        message: Any,
        *,
        group_id: str,
        sender_id: str,
        sender_name: str,
        self_id: str,
    ) -> None:
        self._message = message
        self.group_id = group_id
        self.self_id = self_id
        self.sender = SimpleNamespace(user_id=sender_id, nickname=sender_name)
        self.group = SimpleNamespace(group_id=group_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._message, name)


class _OneBotApiView:
    """Route OneBot API calls through the selected connected account."""

    def __init__(self, api: Any, self_id: str) -> None:
        self._api = api
        self._self_id = self_id

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._api, name)
        if not callable(value):
            return value

        @wraps(value)
        def call(*args: Any, **kwargs: Any) -> Any:
            kwargs.setdefault("self_id", self._self_id)
            return value(*args, **kwargs)

        return call


class _OneBotClientView:
    """Route direct OneBot calls and `client.api` calls to one bot account."""

    def __init__(self, client: Any, self_id: str) -> None:
        self._client = client
        self._self_id = self_id

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._client, name)
        if name == "api":
            return _OneBotApiView(value, self._self_id)
        if not callable(value):
            return value

        @wraps(value)
        def call(*args: Any, **kwargs: Any) -> Any:
            kwargs.setdefault("self_id", self._self_id)
            return value(*args, **kwargs)

        return call


class _CronGroupEvent:
    """Plugin-local event adapter; it never changes AstrBot's core event."""

    def __init__(
        self,
        event: Any,
        *,
        bot: Any,
        group_id: str,
        sender_id: str,
        sender_name: str,
        self_id: str,
    ) -> None:
        self._event = event
        self.bot = _OneBotClientView(bot, self_id)
        self._group_id = group_id
        self._sender_id = sender_id
        self._sender_name = sender_name
        self._self_id = self_id
        self.message_obj = _MessageView(
            getattr(event, "message_obj", None),
            group_id=group_id,
            sender_id=sender_id,
            sender_name=sender_name,
            self_id=self_id,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._event, name)

    def get_group_id(self) -> str:
        return self._group_id

    def get_sender_id(self) -> str:
        return self._sender_id

    def get_sender_name(self) -> str:
        return self._sender_name

    def get_self_id(self) -> str:
        return self._self_id


async def resolve_cron_group_event(context: Any, event: Any) -> tuple[Any | None, str | None]:
    """Build a group event only from the scheduled job's structured identity.

    Normal messages pass through unchanged. Cron wakeups must resolve to a stored
    active-agent job whose creator and group session match the wakeup itself.
    The current bot client is selected by the UMO platform ID, and all plugin
    permission checks still run against live group membership after this adapter.
    """

    if getattr(event, "source", None) != "cron":
        return event, None

    job_id = str(getattr(event, "source_id", "") or "").strip()
    if not job_id:
        return None, "定时任务缺少任务 ID，群工具已拒绝执行。"

    cron_manager = getattr(context, "cron_manager", None)
    list_jobs = getattr(cron_manager, "list_jobs", None)
    if not callable(list_jobs):
        return None, "无法读取定时任务身份，群工具已拒绝执行。"
    try:
        jobs = list_jobs()
        if inspect.isawaitable(jobs):
            jobs = await jobs
    except Exception:  # noqa: BLE001
        return None, "无法读取定时任务身份，群工具已拒绝执行。"

    job = next((item for item in jobs or [] if str(getattr(item, "job_id", "")) == job_id), None)
    if job is None or str(getattr(job, "job_type", "")) != "active_agent":
        return None, "找不到对应的定时任务，群工具已拒绝执行。"

    payload = getattr(job, "payload", None)
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        return None, "定时任务没有可信的身份信息，群工具已拒绝执行。"

    sender_id = _positive_id(payload.get("sender_id"))
    task_umo = str(payload.get("session") or "").strip()
    event_umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
    session = _group_session(task_umo)
    if not sender_id or not task_umo or task_umo != event_umo or session is None:
        return None, "定时任务缺少匹配的 QQ 群发起者信息，群工具已拒绝执行。"

    platform_id, group_id = session
    if (
        str(event.get_platform_name() or "") != "aiocqhttp"
        or str(event.get_platform_id() or "") != platform_id
    ):
        return None, "定时任务平台与目标 QQ 群不匹配，群工具已拒绝执行。"

    payload_group_id = payload.get("group_id")
    if payload_group_id is not None and _positive_id(payload_group_id) != group_id:
        return None, "定时任务群号与会话来源不匹配，群工具已拒绝执行。"

    get_platform_inst = getattr(context, "get_platform_inst", None)
    try:
        platform = get_platform_inst(platform_id) if callable(get_platform_inst) else None
        get_client = getattr(platform, "get_client", None)
        bot = get_client() if callable(get_client) else None
        if inspect.isawaitable(bot):
            bot = await bot
    except Exception:  # noqa: BLE001
        bot = None
    saved_self_id = payload.get("self_id")
    if bot is None:
        return None, "找不到定时任务对应的 QQ 机器人客户端，群工具已拒绝执行。"
    self_id, identity_error = await _resolve_bot_identity(bot, group_id, saved_self_id)
    if identity_error:
        return None, identity_error
    if not self_id:
        return None, "定时任务对应的机器人账号无法确认或已变更，群工具已拒绝执行。"

    sender_name = str(payload.get("sender_name") or sender_id).strip() or sender_id
    return (
        _CronGroupEvent(
            event,
            bot=bot,
            group_id=group_id,
            sender_id=sender_id,
            sender_name=sender_name,
            self_id=self_id,
        ),
        None,
    )


async def _resolve_bot_identity(
    bot: Any, group_id: str, saved_self_id: Any
) -> tuple[str | None, str | None]:
    """Resolve a currently connected OneBot account without guessing between bots."""

    connected = getattr(bot, "_wsr_api_clients", None)
    connected_ids = sorted(
        {
            valid_id
            for item in (connected.keys() if isinstance(connected, dict) else [])
            if (valid_id := _positive_id(item))
        }
    )
    direct_id = _positive_id(getattr(bot, "_self_id", None))

    if saved_self_id is not None:
        saved_id = _positive_id(saved_self_id)
        if not saved_id:
            return None, "定时任务保存的机器人账号无效，群工具已拒绝执行。"
        if connected_ids and saved_id in connected_ids:
            return saved_id, None
        if direct_id == saved_id and not connected_ids:
            return saved_id, None
        return None, "定时任务对应的机器人账号无法确认或已变更，群工具已拒绝执行。"

    if direct_id:
        if not connected_ids or direct_id in connected_ids:
            return direct_id, None
        return None, "客户端机器人账号与当前连接不匹配，群工具已拒绝执行。"

    if len(connected_ids) == 1:
        return connected_ids[0], None

    if not connected_ids:
        try:
            get_login_info = getattr(bot, "get_login_info", None)
            if callable(get_login_info):
                result = get_login_info()
                if inspect.isawaitable(result):
                    result = await result
                if not extract_failure(result):
                    info = as_dict(result)
                    login_id = _positive_id(info.get("user_id") or info.get("uin"))
                    if login_id:
                        return login_id, None
        except Exception:  # noqa: BLE001
            pass
        return None, "定时任务对应的机器人账号无法确认或已变更，群工具已拒绝执行。"

    # Older Active Agent tasks did not record the bot account. In a shared adapter,
    # allow a bot only when live QQ membership proves it is the sole account in
    # this target group. If multiple bots are members, the original account cannot
    # be recovered safely from the stored UMO, so the operation remains blocked.
    matches: list[str] = []
    for candidate in connected_ids:
        try:
            result = bot.get_group_member_info(
                group_id=int(group_id),
                user_id=int(candidate),
                no_cache=True,
                self_id=candidate,
            )
            if inspect.isawaitable(result):
                result = await result
        except Exception:  # noqa: BLE001
            continue
        if extract_failure(result):
            continue
        role = str(as_dict(result).get("role") or "").lower()
        if role in {"owner", "admin", "member"}:
            matches.append(candidate)

    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "该适配器有多个机器人在目标群，无法确认原任务账号，群工具已拒绝执行。"
    return None, "没有已连接的机器人账号属于目标群，群工具已拒绝执行。"


def cron_group_tool(func: Callable[..., Any]) -> Callable[..., Any]:
    """Adapt cron wakeup identity before an existing plugin LLM group tool runs."""

    @wraps(func)
    async def wrapped(self: Any, event: Any, *args: Any, **kwargs: Any):
        if (
            getattr(event, "source", None) == "cron"
            and func.__name__ == "llm_delete_msg"
            and not (kwargs.get("message_id") or (args and args[0]))
        ):
            yield "定时任务没有当前引用消息；撤回时必须提供明确的群消息 ID。"
            return
        event, error = await resolve_cron_group_event(getattr(self, "context", None), event)
        if error:
            yield error
            return
        async for result in func(self, event, *args, **kwargs):
            yield result

    return wrapped
