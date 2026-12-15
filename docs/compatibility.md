[返回首页](../README.md) · [完整指令](commands.md) · [配置与权限](configuration.md) · [功能指南](features.md) · [兼容与排错](compatibility.md)

# 兼容与排错

## 支持范围

- **AstrBot**：4.30.0 及以上，支持按主题折叠插件配置。
- **消息平台**：仅 `aiocqhttp`（QQ）。其他平台及私聊不会执行群管理操作。
- **协议端**：自动识别并适配
  - [NapCat](https://napneko.github.io/)
  - [LLOneBot / llbot](https://luckylillia.com/guide/introduction)
  - [SnowLuma](https://github.com/SnowLuma/SnowLuma)

  插件启动后会探测一次协议端类型（读 get_version_info 的 app_name），相册等「非标准接口」会按识别结果选择动作名与参数；探测失败时按 NapCat 兼容路径降级，不影响群管功能。

### 高级接口的协议差异

群待办和群管理策略不是 OneBot 11 的基础标准接口，是否可用取决于协议端版本和账号权限。插件会在调用前后做能力判断；**不支持时会明确提示，不会把失败说成成功**。

| 能力 | NapCat（较新版本） | LLOneBot / llbot | SnowLuma |
| --- | --- | --- | --- |
| 群待办 | `get_group_todo_list` 等扩展动作 | 当前版本通常不提供 | 支持扩展动作 |
| 加群方式 / 入群问题 | 支持扩展动作 | 当前版本通常不提供 | 支持 |
| 群搜索、成员邀请、新成员历史 | 支持扩展动作 | 当前版本通常不提供 | 支持 |
| 群文件夹删除 / 改名 | `delete_group_file_folder`（兼容旧别名）/ 扩展改名 | 改名取决于版本，删除取决于实现 | 支持 |
| 批量踢人 | `set_group_kick_members` | `batch_delete_group_member` | `set_group_kick_members` |

即使协议端声明支持，机器人也通常需要群主或管理员权限；QQ 侧权限不足时会返回具体失败原因。`群搜索`还可能受 QQ 客户端/账号状态影响，遇到“不支持”可继续使用其他群管功能。

进群申请查询也存在版本差异：插件优先调用 `get_group_system_msg`；只有该动作不可用时，才依次尝试 `get_group_ignored_notifies` 与 `get_group_ignore_add_request`。其中 `get_group_ignore_add_request` 在部分实现里只是兼容存根或兜底入口，不是首选数据源；最终能否列出申请仍以协议端实际返回为准。

### 群相册的协议端差异

插件适配以下群相册接口，具体可用性取决于协议端实现、版本及账号权限：

| 协议端 | 列出相册 | 列出相册内媒体 | 上传图片 | 单图删除 |
| --- | --- | --- | --- | --- |
| NapCat | `get_qun_album_list` | `get_group_album_media_list` | `upload_image_to_qun_album`（`file`） | `del_group_album_media`（`lloc`） |
| LLOneBot / llbot | `get_group_album_list` | `get_group_album_media_list` | `upload_group_album`（`files` 数组，无 `album_name`） | 当前官方清单未确认，插件会提示不支持 |
| SnowLuma | `get_qun_album_list` | `get_group_album_media_list` | `upload_image_to_qun_album`（`file` + `album_name`） | 视版本提供，失败会明确提示 |

- 返回字段命名不统一（llbot 是 album_id / name，SnowLuma 是 id / name），插件内部会抹平成同一结构。
- LLOneBot / llbot 的 `get_group_album_list` 当前只接受 `group_id`；插件不会向它附加分页游标。NapCat / SnowLuma 版本若返回游标，则按 `next_has_more` 继续读取，并检测游标不变来避免死循环。
- 列图接口可能返回嵌套的 `image.lloc` / `image.sloc`、`photo_url`、`default_url` 与 `next_has_more`，插件会优先拿到可用的原图地址，并在明确还有下一页时继续翻页。
- 图片参数各端接受的形式不同（本地路径 / file:// / base64://），插件按该协议端最可能成功的顺序逐个尝试。
- llbot 的上传接口**失败时也返回 status: ok**，真正结果藏在 fail_count / fail_indexes 里；插件会检查这两个字段，不会把失败报成成功。
- 如果配置里写了默认相册名、群里却还没有这个相册，在支持新建的协议端（llbot）上会自动创建后再上传。
- `删相册图` 只删除选中的一张图片/一个视频，不提供“一键删除整本相册”，避免误操作造成不可逆的大范围删除。
- 协议端完全没有相册接口时，相册指令会给出明确提示，其余功能照常。

## 常见问题

**为什么指令没反应？**
先确认：机器人所在平台是 aiocqhttp；插件已启用；没有和原插件（`astrbot_plugin_qqadmin` / `astrbot_plugin_qun_album`）同时安装；发指令的人身份够。

**提示「我不是管理员」怎么办？**
把机器人设为群管理员。群主专属能力（改头衔、上下管）必须机器人是群主。

**相册指令报「不支持」？**
协议端没有实现相册接口。请升级到 NapCat 4.8.100 以上，或换用支持该接口的实现。

**群待办或群管理策略提示「当前协议端不支持」？**
这几项属于协议端扩展能力，不是 OneBot 11 基础接口。SnowLuma 和较新的 NapCat 通常可用；LLOneBot / llbot 当前通常没有群待办与策略写入接口。插件会明确提示，其他指令不受影响。

**设置群待办为什么必须引用消息？**
群待办本质上绑定 QQ 的真实消息 ID。请先引用目标消息，再发送 `设群待办`；只发送一段文字无法建立可靠关联。

**删除群文件夹会不会误删？**
空文件夹可以直接删除；非空文件夹会先读取内容并要求在 3 分钟内发送 `删除群文件夹 确认`。如果协议端无法读取目录内容，插件会拒绝删除，不会把“读取失败”当成空目录。

**群搜索开了但别人仍搜不到？**
群搜索受 QQ 账号、群状态和协议端实现共同影响；不同协议端可能只支持群指纹搜索或群号搜索其中一项。插件只能报告协议端返回的状态，不能绕过 QQ 侧限制。

**配置改了不生效？**
面板保存后即时生效，无需重启。如果改的是「默认模板」，注意已经单独覆写过的群不会被覆盖——去「群配置」看看该群是否带「已覆写」标记。

**安装时报 `Conflicting modules: pilmoji`？**
完整报错形如 `module 'emoji.unicode_codes' has no attribute 'get_emoji_unicode_dict'`。这是残留的 `pilmoji` / `emoji` 依赖与 AstrBot 运行环境冲突。当前插件不依赖这两个包；请检查同名旧插件是否残留，并通过 AstrBot 的插件更新或重新安装处理插件私有依赖，不要直接改动整个 AstrBot 的共享依赖。当前依赖为 `aiosqlite` / `apscheduler` / `aiohttp` / `pillow`。

**`声聊` 没反应 / 提示不支持？**
AI 声聊依赖协议端的 `get_ai_characters` 与 `send_group_ai_record` 接口，NapCat 与 SnowLuma 较新版本支持，部分实现（或较老版本）没有。插件探测到不支持时会直接告诉你，不会静默失败。另外音色是**按群拉取**的，换群要重新 `声聊音色` 看一次。

**贴表情投票点了没反应？**
先看公告文案：如果写的是「发 `赞同禁言` / `反对禁言`」，说明协议端不支持贴表情接口，已自动退回指令计票。表情计票靠轮询同步，最长可能有几秒延迟。默认只有管理员能发起投票，但所有群成员都能参与表态；两项权限可在 WebUI 分开调整。

**数据存在哪？**
`data/plugin_data/astrbot_plugin_qun_steward/` 下的 `qun_steward.db`（群配置、审计、待审队列）以及公告图、群文件、相册备份等子目录。卸载插件不会自动删除，可手动清理。
