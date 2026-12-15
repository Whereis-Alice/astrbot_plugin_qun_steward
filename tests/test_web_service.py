"""WebUI 数据服务层里的值规整逻辑。"""

from __future__ import annotations

from typing import Any

import pytest
from astrbot_plugin_qun_steward.web.service import (
    SETTING_SCALARS,
    SETTING_SECTIONS,
    _coerce,
)


class TestCoerceBool:
    @pytest.mark.parametrize("raw", [True, "true", "on", "开", "1", 1])
    def test_truthy(self, raw: Any) -> None:
        assert _coerce({"type": "bool"}, raw) is True

    @pytest.mark.parametrize("raw", [False, "false", "off", "关", "0", None, "乱写"])
    def test_falsy_or_unparsable(self, raw: Any) -> None:
        # 前端传来任何看不懂的值都收敛成 False，绝不让开关处于半开状态
        assert _coerce({"type": "bool"}, raw) is False


class TestCoerceNumbers:
    @pytest.mark.parametrize(("raw", "expected"), [("60", 60), (60, 60), ("-5", -5)])
    def test_int(self, raw: Any, expected: int) -> None:
        assert _coerce({"type": "int"}, raw) == expected

    @pytest.mark.parametrize("raw", ["abc", None, "", "1.5"])
    def test_int_invalid_becomes_zero(self, raw: Any) -> None:
        assert _coerce({"type": "int"}, raw) == 0

    @pytest.mark.parametrize(("raw", "expected"), [("0.5", 0.5), (2, 2.0), ("-1.25", -1.25)])
    def test_float(self, raw: Any, expected: float) -> None:
        assert _coerce({"type": "float"}, raw) == expected

    @pytest.mark.parametrize("raw", ["abc", None, ""])
    def test_float_invalid_becomes_zero(self, raw: Any) -> None:
        assert _coerce({"type": "float"}, raw) == 0.0


class TestCoerceList:
    def test_list_input_is_trimmed(self) -> None:
        assert _coerce({"type": "list"}, [" a ", "b", "", "  "]) == ["a", "b"]

    @pytest.mark.parametrize(
        "raw",
        ["a b", "a,b", "a，b", " a  b ", "a, b"],
    )
    def test_text_input_is_split(self, raw: str) -> None:
        assert _coerce({"type": "list"}, raw) == ["a", "b"]

    @pytest.mark.parametrize(
        "raw",
        ["第一句 保留空格||第二句", "第一句 保留空格\n第二句", " 第一句 保留空格 || 第二句 "],
    )
    def test_text_list_input_preserves_spaces(self, raw: str) -> None:
        meta = {"type": "list", "list_style": "text"}
        assert _coerce(meta, raw) == ["第一句 保留空格", "第二句"]

    @pytest.mark.parametrize("raw", [None, 0, {}])
    def test_other_types_become_empty(self, raw: Any) -> None:
        assert _coerce({"type": "list"}, raw) == []


class TestCoerceTemplateList:
    def test_keeps_list_of_objects(self) -> None:
        rows = [{"group_id": "1", "album_name": "日常"}]
        assert _coerce({"type": "template_list"}, rows) == rows

    def test_non_list_becomes_empty(self) -> None:
        assert _coerce({"type": "template_list"}, "坏数据") == []


class TestCoerceString:
    def test_default_type_is_string(self) -> None:
        assert _coerce({}, 123) == "123"

    def test_none_becomes_empty_string(self) -> None:
        assert _coerce({"type": "string"}, None) == ""

    def test_unknown_type_is_treated_as_string(self) -> None:
        assert _coerce({"type": "没见过的类型"}, "值") == "值"


class TestSettingMaps:
    def test_sections_exist_in_schema(self, plugin_dir: Any) -> None:
        import json

        schema = json.loads((plugin_dir / "_conf_schema.json").read_text(encoding="utf-8"))
        for key in SETTING_SECTIONS:
            assert key in schema, "WebUI 声明的配置分区在模板里不存在：" + key
            assert schema[key].get("type") == "object"

    def test_scalars_exist_in_schema(self, plugin_dir: Any) -> None:
        import json

        schema = json.loads((plugin_dir / "_conf_schema.json").read_text(encoding="utf-8"))
        for key in SETTING_SCALARS:
            assert key in schema, "WebUI 声明的顶层配置在模板里不存在：" + key

    def test_titles_are_non_empty(self) -> None:
        assert all(SETTING_SECTIONS.values())
        assert all(SETTING_SCALARS.values())


@pytest.fixture
def service(store: Any, plugin_dir: Any) -> Any:
    import json
    from types import SimpleNamespace

    from astrbot_plugin_qun_steward.core.config import StewardConfig
    from astrbot_plugin_qun_steward.web.service import StewardWebService

    def defaults(items: dict[str, Any]) -> dict[str, Any]:
        return {
            key: defaults(meta["items"]) if meta["type"] == "object" else meta.get("default")
            for key, meta in items.items()
        }

    schema = json.loads((plugin_dir / "_conf_schema.json").read_text(encoding="utf-8"))
    config = object.__new__(StewardConfig)
    config._raw = defaults(schema)
    config.plugin_dir = plugin_dir
    store.set_defaults(config.build_group_defaults())
    return StewardWebService(SimpleNamespace(config=config, store=store), object())


class TestNestedConfigWrites:
    async def test_global_defaults_keep_existing_group_overrides(self, service: Any) -> None:
        await service.store.set("100", "welcome_templates", ["本群欢迎词"])
        result = await service.save_defaults(
            {"welcome_templates": ["新的默认欢迎词"], "admin_audit": True}
        )
        assert service.config.raw["default"]["welcome"]["welcome_templates"] == ["新的默认欢迎词"]
        assert service.config.raw["basic"]["admin_audit"] is True
        assert result["values"]["welcome_templates"] == ["新的默认欢迎词"]
        assert service.store.value("100", "welcome_templates") == ["本群欢迎词"]
        assert service.store.value("200", "admin_audit") is True

    async def test_group_metadata_retains_types(self, service: Any) -> None:
        await service.save_group_config("100", {"admin_audit": "关", "level_threshold": "80"})
        assert service.store.value("100", "admin_audit") is False
        assert service.store.value("100", "level_threshold") == 80
        assert service.field_schema["welcome_templates"]["list_style"] == "text"

    def test_permission_write_updates_runtime_group_defaults(self, service: Any) -> None:
        service.save_perms({"set_group_card": "群主"})
        assert service.config.raw["perms"]["members"]["set_group_card"] == "群主"
        assert service.store.value("100", "perms")["set_group_card"] == "群主"
        assert len(service.perms()["rows"]) >= 40

    def test_invalid_permission_does_not_partially_update(self, service: Any) -> None:
        previous = service.config.perms
        with pytest.raises(ValueError, match="未知权限"):
            service.save_perms({"set_group_card": "群主", "set_group_kick": "不存在"})
        assert service.config.perms == previous

    def test_settings_update_group_defaults_immediately(self, service: Any) -> None:
        service.save_settings("basic", {"level_threshold": 70, "admin_audit": True})
        assert service.config.level_threshold == 70
        assert service.store.value("100", "level_threshold") == 70
        assert service.store.value("100", "admin_audit") is True

    def test_invalid_options_do_not_partially_update(self, service: Any) -> None:
        previous = dict(service.config.raw["output"])
        with pytest.raises(ValueError, match="无效选项"):
            service.save_settings("output", {"node_lines": 30, "card_style": "不存在"})
        assert service.config.raw["output"] == previous


def test_numeric_settings_reject_non_finite_values() -> None:
    for value in ("nan", "inf", "-inf"):
        with pytest.raises(ValueError, match="有限数字"):
            _coerce({"type": "float"}, value)


def test_numeric_settings_respect_schema_bounds() -> None:
    meta = {"type": "int", "slider": {"min": 1, "max": 100}}
    assert _coerce(meta, -1) == 1
    assert _coerce(meta, 999) == 100
