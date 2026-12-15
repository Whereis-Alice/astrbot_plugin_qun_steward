"""折叠配置与既有平铺运行时字段之间的兼容契约。"""

from __future__ import annotations

from typing import Any

from astrbot_plugin_qun_steward.core.config import StewardConfig


def config_from(raw: dict[str, Any]) -> StewardConfig:
    config = object.__new__(StewardConfig)
    config._raw = raw
    return config


def test_nested_groups_keep_stable_runtime_fields() -> None:
    config = config_from(
        {
            "basic": {"admin_audit": False, "level_threshold": 40},
            "llm": {"enable_llm_tools": True},
            "default": {
                "welcome": {"welcome_enabled": True, "welcome_templates": ["欢迎 {nickname}"]},
                "words": {"word_action": "仅提醒"},
            },
            "perms": {"members": {"set_group_card": "管理员"}},
        }
    )
    defaults = config.build_group_defaults()
    assert defaults["welcome_templates"] == ["欢迎 {nickname}"]
    assert defaults["word_action"] == "仅提醒"
    assert defaults["perms"] == {"set_group_card": "管理员"}
    assert defaults["level_threshold"] == 40
    assert config.enable_llm_tools is True
    # 返回值不可修改原始全局配置。
    defaults["welcome_templates"].append("第二条")
    assert config.group_defaults["welcome_templates"] == ["欢迎 {nickname}"]


def test_legacy_flat_config_can_still_be_read() -> None:
    config = config_from(
        {
            "admin_audit": "false",
            "enable_llm_tools": True,
            "default": {"welcome_enabled": False},
            "perms": {"set_group_card": "群主"},
        }
    )
    assert config.admin_audit is False
    assert config.enable_llm_tools is True
    assert config.group_defaults == {"welcome_enabled": False}
    assert config.perms == {"set_group_card": "群主"}


def test_partial_vote_config_retains_unspecified_defaults() -> None:
    defaults = config_from({"vote_ban": {"threshold": 5}}).build_group_defaults()
    assert defaults["vote_ban"]["threshold"] == 5
    assert defaults["vote_ban"]["ttl"] == 120
    assert defaults["vote_ban"]["allow_self_vote"] is False
