<p align="center">
  <img src="logo.png" width="112" alt="爱丽丝群工具" />
</p>

# 爱丽丝群工具

给 QQ 群用的日常工具：管理群员、处理入群申请、发送欢迎语，也能管理群文件和群相册。支持在 AstrBot 面板里配置，或直接在群里发送指令。

## 安装与开始使用

1. 在 AstrBot「插件管理」中从链接安装：`https://github.com/Whereis-Alice/astrbot_plugin_qun_steward`，也可在插件市场搜索「爱丽丝群工具」。
2. 使用 aiocqhttp 连接 QQ（NapCat、LLOneBot / llbot、SnowLuma），将机器人加入群聊。需要禁言、踢人等管理功能时，给机器人群管理员权限。
3. 在群里发送 `群务帮助` 查看指令；如果 AstrBot 设置了指令前缀，请加上该前缀。
4. 在插件配置中展开需要的分类，设置欢迎、审核等规则；打开插件的网页面板，可给个别群单独配置。

已安装 `astrbot_plugin_qqadmin` 或 `astrbot_plugin_qun_album` 时，请先停用或卸载，避免同名指令冲突。

## 常用功能

| 想做什么 | 发送什么 |
| --- | --- |
| 查看全部指令 | `群务帮助` |
| 禁言自己一分钟 | `禁我 60` |
| 禁言某人十分钟 | `禁言 600 @某人` |
| 设置新人欢迎语 | `欢迎模板 {at} 欢迎加入 {group_name}！` |
| 查看入群申请 | `待审进群`，再按提示批准或驳回 |
| 查看群文件 | `查看群文件` |
| 上传图片到群相册 | 附图发送 `上传群相册 日常` |
| 从相册随机发图 | `随机图 日常` |
| 查看操作记录 | `操作日志` |

还支持违禁词与刷屏处理、投票禁言、宵禁、退群告别、群公告、群待办、群荣誉和 AI 声聊。部分功能需要协议端提供对应接口。

## 用自然语言操作

在配置中开启「LLM 工具」后，可以对机器人说「禁我一分钟」「把我的群名片改成爱丽丝」；引用消息后说「撤回这条」也可以。

普通成员可以让模型修改自己的群名片。修改其他人的名片仍按配置的权限判断，模型不能关闭权限检查。其他管理操作同样受发起人的权限和机器人在 QQ 群内的身份限制。

禁言、全员禁言、改名片等部分操作可在有效期内发送 `撤销` 恢复；发送 `撤销 列表` 查看可撤销项。踢人、拉黑和删除内容无法恢复。

## 详细说明

- [完整指令表](docs/commands.md)
- [配置、权限与网页面板](docs/configuration.md)
- [欢迎、审核、相册和 LLM 等功能指南](docs/features.md)
- [兼容范围与常见问题](docs/compatibility.md)
- [开发指南](docs/development.md) · [更新日志](changelog.md)

基于 [astrbot_plugin_qqadmin](https://github.com/Zhalslar/astrbot_plugin_qqadmin) 与 [astrbot_plugin_qun_album](https://github.com/Zhalslar/astrbot_plugin_qun_album)，以 [GPL-3.0](LICENSE) 开源。更多来源见[致谢](docs/credits.md)。
