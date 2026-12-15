"""基础群管操作：禁言、改名、头衔、踢人、拉黑、管理员。"""

from __future__ import annotations

import asyncio
from typing import Any

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from ..core.config import LOG_TAG
from ..core.permission import PermLevel
from ..core.protocol import (
    LLBOT,
    as_dict,
    call_action,
    detect_backend,
    explain_action_error,
    extract_failure,
    is_unsupported_error,
)
from ..core.utils import extract_image_url, format_duration, get_nickname, parse_bool, parse_int
from .base import Feature, resolve_targets, rest_of

#: NapCat / SnowLuma 的批量踢人动作
_KICK_BATCH_ACTION = "set_group_kick_members"
#: LLOneBot 的批量踢人动作（参数名也与 NapCat 不同）
_LLBOT_KICK_BATCH_ACTION = "batch_delete_group_member"

#: 查询 @全体成员 的剩余次数
_AT_ALL_REMAIN_ACTIONS: tuple[str, ...] = ("get_group_at_all_remain",)

#: 发送群消息
_SEND_GROUP_ACTIONS: tuple[str, ...] = ("send_group_msg",)


def _qq_id(value: Any) -> str | None:
    """规范化工具传入的 QQ 号，拒绝布尔值、小数和非数字输入。"""
    if isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text or len(text) > 20 or not text.isascii() or not text.isdecimal():
        return None
    return str(int(text)) if int(text) > 0 else None


class ModerationFeature(Feature):
    """群成员管理。所有操作都会写审计日志，可回滚的会进撤销栈。"""

    # ------------------------------------------------------------ 内部工具 --- #
    async def _throttle(self, index: int) -> None:
        """批量操作时按配置节流，降低协议端风控概率。"""
        if index == 0:
            return
        interval = self.config.safety.float("batch_interval", 0.4)
        if interval > 0:
            await asyncio.sleep(interval)

    def _targets(self, event: AstrMessageEvent, target_id: Any = "") -> list[str]:
        if target_id:
            return [str(target_id)]
        return resolve_targets(event)

    # ---------------------------------------------------------------- 禁言 --- #
    async def _set_ban(self, event: AstrMessageEvent, target_id: Any, seconds: int) -> None:
        """在实际执行前核实 QQ 身份，并兼容未抛异常的失败响应。"""
        if reason := await self.permissions.check_ban_target(event, target_id):
            raise ValueError(reason)
        response = await event.bot.set_group_ban(
            group_id=int(event.get_group_id()), user_id=int(target_id), duration=seconds
        )
        if failure := extract_failure(response):
            raise RuntimeError(failure)

    async def ban(
        self,
        event: AstrMessageEvent,
        ban_time: Any = None,
        target_id: Any = "",
        *,
        action: str = "ban",
        self_target: bool = False,
    ) -> str:
        """禁言。未指定时长时按随机区间取值。"""
        group_id = event.get_group_id()
        if ban_time not in (None, ""):
            parsed = None if isinstance(ban_time, bool) else parse_int(ban_time)
            if parsed is None or parsed < 0:
                return "禁言时长必须是非负整数秒，0 表示解除禁言。"
        seconds = self.config.resolve_ban_time(
            self.store.value(group_id, "random_ban_time"), ban_time
        )
        targets = self._targets(event, target_id)
        if not targets:
            return "未指定要禁言的用户"
        if seconds == 0:
            return await self.unban(event, target_id)

        results: list[str] = []
        for index, tid in enumerate(targets):
            await self._throttle(index)
            try:
                await self._set_ban(event, tid, seconds)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"{LOG_TAG} 禁言失败 group={group_id} user={tid}: {exc}")
                label = "你" if self_target else f"用户[{tid}]"
                results.append(f"{label}禁言失败：{exc}")
                await self.log(event, action, target_id=tid, detail=str(exc), success=False)
                continue
            if self_target:
                results.append(f"你已被禁言{seconds}秒（{format_duration(seconds)}）")
            else:
                results.append(f"用户[{tid}]已被禁言{seconds}秒（{format_duration(seconds)}）")
            await self.log(event, action, target_id=tid, detail=f"{seconds}秒")
            self._push_unban_undo(event, tid)
        return "\n".join(results)

    async def ban_self(self, event: AstrMessageEvent, ban_time: Any = None) -> str:
        """禁言当前发言者；不允许用 0 秒绕过语义变成解禁。"""
        if isinstance(ban_time, bool):
            return "禁我时长必须是正整数秒。"
        if ban_time not in (None, ""):
            parsed = parse_int(ban_time)
            if parsed is None:
                return "禁我时长必须是正整数秒。"
            if parsed <= 0:
                return "禁我时长必须大于 0 秒。"
            ban_time = parsed
        seconds = self.config.resolve_ban_time(
            self.store.value(event.get_group_id(), "random_ban_time"), ban_time
        )
        if seconds <= 0:
            return "禁我时长必须大于 0 秒。"
        return await self.ban(
            event,
            ban_time=seconds,
            target_id=event.get_sender_id(),
            action="self_ban",
            self_target=True,
        )

    async def unban(self, event: AstrMessageEvent, target_id: Any = "") -> str:
        """解除禁言。"""
        targets = self._targets(event, target_id)
        if not targets:
            return "未指定要解禁的用户"

        results: list[str] = []
        for index, tid in enumerate(targets):
            await self._throttle(index)
            try:
                await self._set_ban(event, tid, 0)
            except Exception as exc:  # noqa: BLE001
                results.append(f"用户[{tid}]解禁失败：{exc}")
                await self.log(event, "unban", target_id=tid, detail=str(exc), success=False)
                continue
            results.append(f"用户[{tid}]已解除禁言")
            await self.log(event, "unban", target_id=tid)
        return "\n".join(results)

    def _push_unban_undo(self, event: AstrMessageEvent, target_id: str) -> None:
        async def revert() -> None:
            await self._set_ban(event, target_id, 0)

        self.undo.push(
            event.get_group_id(),
            operator_id=event.get_sender_id(),
            action="ban",
            description=f"对 {target_id} 的禁言",
            revert=revert,
        )

    async def whole_ban(self, event: AstrMessageEvent, enable: bool) -> str:
        """全员禁言开关。"""
        group_id = event.get_group_id()
        try:
            await event.bot.set_group_whole_ban(group_id=int(group_id), enable=enable)
        except Exception as exc:  # noqa: BLE001
            await self.log(event, "whole_ban", detail=str(exc), success=False)
            return f"操作失败：{exc}"
        await self.log(event, "whole_ban", detail="开启" if enable else "关闭")
        if enable:
            bot = event.bot

            async def revert() -> None:
                await bot.set_group_whole_ban(group_id=int(group_id), enable=False)

            self.undo.push(
                group_id,
                operator_id=event.get_sender_id(),
                action="whole_ban",
                description="全员禁言",
                revert=revert,
            )
        return "已开启全体禁言" if enable else "已关闭全体禁言"

    # ------------------------------------------------------------ 名片头衔 --- #
    async def set_card_from_llm(
        self, event: AstrMessageEvent, card: str, *, target_id: Any = None
    ) -> str:
        """模型名片工具共用入口，自助操作固定当前用户，其余操作照常鉴权。"""
        if not self.config.enable_llm_tools:
            return "群务 LLM 工具未开启，未修改群名片。"
        sender_id = _qq_id(event.get_sender_id())
        target = sender_id if target_id is None else _qq_id(target_id)
        if target is None or sender_id is None:
            return "目标 QQ 号必须是正整数。"
        if not isinstance(card, str):
            return "群名片必须是文字，留空可恢复 QQ 昵称。"
        if reason := await self.permissions.check_llm(
            event,
            None if target == sender_id else "set_group_card",
            bot_perm=PermLevel.ADMIN,
            need_auth=True,
            target_id=target,
        ):
            return reason
        return await self.set_card(event, target_id=target, target_card=card, source="llm")

    async def set_card(
        self,
        event: AstrMessageEvent,
        target_id: Any = "",
        target_card: Any = "",
        *,
        source: str = "command",
    ) -> str:
        """修改群名片。未指定目标时改自己。"""
        group_id = event.get_group_id()
        targets = self._targets(event, target_id) or [str(event.get_sender_id())]
        card = str(target_card or "")

        results: list[str] = []
        for index, tid in enumerate(targets):
            await self._throttle(index)
            # 名片为空时，显示用的昵称与待恢复的原始名片是两个不同的值。
            # 资料读取失败仍可改名，但不能注册一个猜测原值的撤销操作。
            old_card: str | None = None
            old_name = tid
            try:
                snapshot = await event.bot.get_group_member_info(
                    group_id=int(group_id), user_id=int(tid), no_cache=True
                )
                if not extract_failure(snapshot):
                    info = as_dict(snapshot)
                    old_name = str(info.get("card") or info.get("nickname") or tid)
                    if "card" in info and (info["card"] is None or isinstance(info["card"], str)):
                        old_card = info["card"] or ""
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"{LOG_TAG} 读取原名片失败 group={group_id} user={tid}: {exc}")
            try:
                response = await event.bot.set_group_card(
                    group_id=int(group_id), user_id=int(tid), card=card
                )
                if failure := extract_failure(response):
                    raise RuntimeError(failure)
            except Exception as exc:  # noqa: BLE001
                results.append(f"修改 {tid} 的群昵称失败：{exc}")
                await self.log(
                    event, "set_card", target_id=tid, detail=str(exc), success=False, source=source
                )
                continue
            results.append(
                f"已修改{old_name}的群昵称为【{card}】" if card else f"已清除{old_name}的群昵称"
            )
            await self.log(event, "set_card", target_id=tid, detail=card or "（清空）", source=source)
            if old_card is not None:
                self._push_card_undo(event, tid, old_card)
            else:
                results.append("未读取到原名片，无法撤销本次修改。")
        return "\n".join(results)

    def _push_card_undo(self, event: AstrMessageEvent, target_id: str, old_card: str) -> None:
        group_id = event.get_group_id()
        bot = event.bot

        async def revert() -> None:
            response = await bot.set_group_card(
                group_id=int(group_id), user_id=int(target_id), card=old_card
            )
            if failure := extract_failure(response):
                raise RuntimeError(failure)

        self.undo.push(
            group_id,
            operator_id=event.get_sender_id(),
            action="set_card",
            description=f"{target_id} 的群名片修改",
            revert=revert,
        )

    async def set_title(
        self,
        event: AstrMessageEvent,
        target_id: Any = "",
        special_title: Any = "",
    ) -> str:
        """设置专属头衔（需要群主权限）。"""
        group_id = event.get_group_id()
        targets = self._targets(event, target_id) or [str(event.get_sender_id())]
        title = str(special_title or "")

        results: list[str] = []
        for index, tid in enumerate(targets):
            await self._throttle(index)
            name = await get_nickname(event, tid)
            try:
                await event.bot.set_group_special_title(
                    group_id=int(group_id),
                    user_id=int(tid),
                    special_title=title,
                    duration=-1,
                )
            except Exception as exc:  # noqa: BLE001
                results.append(f"设置 {name} 的头衔失败：{exc}")
                await self.log(event, "set_title", target_id=tid, detail=str(exc), success=False)
                continue
            results.append(f"已修改{name}的头衔为【{title}】" if title else f"已清除{name}的头衔")
            await self.log(event, "set_title", target_id=tid, detail=title or "（清空）")
        return "\n".join(results)

    # ------------------------------------------------------------ 踢人拉黑 --- #
    async def kick(self, event: AstrMessageEvent, target_id: Any = "") -> str:
        """移出群聊。不可撤销。"""
        return await self._kick(event, target_id, reject=False)

    async def block(self, event: AstrMessageEvent, target_id: Any = "") -> str:
        """移出群聊并加入群黑名单。不可撤销：OneBot 没有统一的移出黑名单接口。"""
        return await self._kick(event, target_id, reject=True)

    async def _kick(self, event: AstrMessageEvent, target_id: Any, reject: bool) -> str:
        group_id = event.get_group_id()
        targets = self._targets(event, target_id)
        if not targets:
            return "未指定要拉黑的用户" if reject else "未指定要踢出的用户"

        max_batch = self.config.safety.int("max_batch_kick", 50)
        truncated = False
        if max_batch > 0 and len(targets) > max_batch:
            targets = targets[:max_batch]
            truncated = True

        action = "block" if reject else "kick"
        # 多人时优先用协议端的批量接口，只发一次请求，风控概率更低
        if len(targets) > 1:
            attempted, batched = await self._kick_batch(
                event, group_id, targets, reject, action
            )
            if attempted:
                if truncated:
                    batched += f"\n（一次最多操作 {max_batch} 人，其余已忽略）"
                return batched

        results: list[str] = []
        for index, tid in enumerate(targets):
            await self._throttle(index)
            name = await get_nickname(event, tid)
            try:
                await event.bot.set_group_kick(
                    group_id=int(group_id), user_id=int(tid), reject_add_request=reject
                )
            except Exception as exc:  # noqa: BLE001
                results.append(f"操作【{tid}-{name}】失败：{exc}")
                await self.log(event, action, target_id=tid, detail=str(exc), success=False)
                continue
            results.append(
                f"已将【{tid}-{name}】踢出本群并拉黑!"
                if reject
                else f"已将【{tid}-{name}】踢出本群"
            )
            await self.log(event, action, target_id=tid, detail=name)
        if truncated:
            results.append(f"（一次最多操作 {max_batch} 人，其余已忽略）")
        return "\n".join(results)

    async def _kick_batch(
        self,
        event: AstrMessageEvent,
        group_id: Any,
        targets: list[str],
        reject: bool,
        action: str,
    ) -> tuple[bool, str]:
        """尝试批量踢人。

        只有明确的“不支持”才回退逐个踢；权限错误、参数错误或部分失败
        不再次重试，避免把已经成功处理的成员重复操作一遍。
        """
        # llbot 的批量接口没有 reject_add_request / 黑名单语义；群拉黑必须
        # 逐个调用 set_group_kick，不能把参数错误地塞给批量动作。
        if reject:
            return False, ""
        try:
            user_ids = [int(tid) for tid in targets]
        except (TypeError, ValueError):
            return False, ""

        backend = await detect_backend(event.bot)
        if backend == LLBOT:
            action_name = _LLBOT_KICK_BATCH_ACTION
            params = {"group_id": int(group_id), "user_ids": user_ids}
        else:
            action_name = _KICK_BATCH_ACTION
            params = {
                "group_id": int(group_id),
                "user_id": user_ids,
                "reject_add_request": False,
            }

        result = await call_action(
            event,
            (action_name,),
            **params,
        )
        if not result.ok:
            if is_unsupported_error(result.error):
                logger.debug(f"{LOG_TAG} 批量踢人不可用，回退逐个处理：{result.error}")
                return False, ""
            detail = result.error or "协议端未返回明确结果"
            await self.log(event, action, detail=detail, success=False)
            return True, f"批量操作失败：{detail}"

        for tid in targets:
            await self.log(event, action, target_id=tid, detail="批量操作")
        verb = "踢出本群并拉黑" if reject else "踢出本群"
        return True, f"已将 {len(targets)} 人{verb}：" + "、".join(targets)

    # ------------------------------------------------------------ 全体成员 --- #
    async def at_all(self, event: AstrMessageEvent, message: str = "") -> str:
        """发一条 @全体成员 通知。

        发之前先查剩余次数：次数用完时 QQ 会把它降级成普通消息，一条重要通知就
        这么被淹掉了，这里直接拦下来并告知原因。
        """
        group_id = event.get_group_id()
        if not group_id:
            return "请在群里使用该指令"
        text = str(message or rest_of(event)).strip()
        if not text:
            return "未指定要通知的内容"

        remain_result = await call_action(
            event, _AT_ALL_REMAIN_ACTIONS, group_id=int(group_id)
        )
        if not remain_result.ok:
            await self.log(
                event,
                "at_all",
                detail=remain_result.error,
                success=False,
            )
            return (
                "发送 @全体成员 前查询剩余次数失败，为安全起见未发送："
                + explain_action_error(remain_result, "@全体成员次数")
            )

        remain = as_dict(remain_result.data)
        for key in ("remain", "at_all_remain", "atAllRemain", "data", "result"):
            nested = remain.get(key)
            if isinstance(nested, dict):
                remain = nested
                break

        can_at_all = parse_bool(
            remain.get("can_at_all")
            if "can_at_all" in remain
            else remain.get("canAtAll"),
            default=None,
        )
        group_left = parse_int(
            remain.get("remain_at_all_count_for_group")
            if "remain_at_all_count_for_group" in remain
            else remain.get("remainAtAllCountForGroup"),
            None,
        )
        self_left = parse_int(
            remain.get("remain_at_all_count_for_uin")
            if "remain_at_all_count_for_uin" in remain
            else remain.get("remainAtAllCountForUin"),
            None,
        )
        if not remain or (group_left is None and self_left is None):
            return "协议端没有返回可确认的 @全体成员剩余次数，为安全起见未发送"
        if can_at_all is False:
            return "当前账号无法 @全体成员（通常是没有管理员权限）"
        if group_left is not None and group_left <= 0:
            return "本群今日的 @全体成员次数已用完，明天再试"
        if self_left is not None and self_left <= 0:
            return "本账号今日的 @全体成员次数已用完，明天再试"

        result = await call_action(
            event,
            _SEND_GROUP_ACTIONS,
            group_id=int(group_id),
            message=[
                {"type": "at", "data": {"qq": "all"}},
                {"type": "text", "data": {"text": " " + text}},
            ],
        )
        if not result.ok:
            await self.log(event, "at_all", detail=result.error, success=False)
            return f"发送失败：{result.error}"

        await self.log(event, "at_all", detail=text[:60])
        if group_left is not None:
            return f"已发送 @全体成员（本群今日还剩 {max(group_left - 1, 0)} 次）"
        if self_left is not None:
            return f"已发送 @全体成员（本账号今日还剩 {max(self_left - 1, 0)} 次）"
        return "已发送 @全体成员"

    # -------------------------------------------------------------- 管理员 --- #
    async def set_admin(self, event: AstrMessageEvent, enable: bool) -> str:
        """设置 / 取消管理员。"""
        group_id = event.get_group_id()
        targets = resolve_targets(event)
        if not targets:
            return "未指定要操作的用户"

        results: list[str] = []
        action = "set_admin" if enable else "unset_admin"
        for index, tid in enumerate(targets):
            await self._throttle(index)
            name = await get_nickname(event, tid)
            try:
                await event.bot.set_group_admin(
                    group_id=int(group_id), user_id=int(tid), enable=enable
                )
            except Exception as exc:  # noqa: BLE001
                results.append(f"操作 {name} 失败：{exc}")
                await self.log(event, action, target_id=tid, detail=str(exc), success=False)
                continue
            results.append(
                f"{name}已被设为管理员" if enable else f"{name}的管理员身份已被取消"
            )
            await self.log(event, action, target_id=tid, detail=name)
            self._push_admin_undo(event, tid, name, enable)
        return "\n".join(results)

    def _push_admin_undo(
        self, event: AstrMessageEvent, target_id: str, name: str, enable: bool
    ) -> None:
        group_id = event.get_group_id()
        bot = event.bot

        async def revert() -> None:
            await bot.set_group_admin(
                group_id=int(group_id), user_id=int(target_id), enable=not enable
            )

        verb = "设为管理员" if enable else "取消管理员"
        self.undo.push(
            group_id,
            operator_id=event.get_sender_id(),
            action="set_admin",
            description=f"把 {name}({target_id}) {verb}",
            revert=revert,
        )

    # ------------------------------------------------------------ 群名头像 --- #
    async def set_group_name(self, event: AstrMessageEvent, group_name: Any = None) -> str:
        name = str(group_name or "").strip()
        if not name:
            return "未输入新群名"
        group_id = event.get_group_id()
        try:
            await event.bot.set_group_name(group_id=int(group_id), group_name=name)
        except Exception as exc:  # noqa: BLE001
            await self.log(event, "set_group_name", detail=str(exc), success=False)
            return f"修改群名失败：{exc}"
        await self.log(event, "set_group_name", detail=name)
        self.groups.invalidate(group_id)
        return f"本群群名更新为：{name}"

    async def set_portrait(self, event: AstrMessageEvent, image_url: str | None = None) -> str:
        url = image_url or extract_image_url(event)
        if not url:
            return "未获取到新头像，请在指令里附图或引用一张图片"
        group_id = event.get_group_id()
        try:
            await event.bot.set_group_portrait(group_id=int(group_id), file=url)
        except Exception as exc:  # noqa: BLE001
            await self.log(event, "set_portrait", detail=str(exc), success=False)
            return f"更新群头像失败：{exc}"
        await self.log(event, "set_portrait")
        return "群头像已更新"
