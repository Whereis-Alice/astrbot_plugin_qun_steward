[返回首页](../README.md) · [配置与权限](configuration.md) · [兼容与排错](compatibility.md)

# 开发指南

```bash
pip install -r requirements.txt
pip install astrbot ruff pytest pytest-asyncio

ruff check .            # 代码风格
pytest tests/           # 单元测试
python tools/make_logo.py   # 重新生成 logo
```

测试通过真实 AstrBot SDK 导入插件，但消息事件和协议端调用使用离线替身，不连接 QQ，也不需要启动机器人。

目录结构：

```text
core/        配置、数据库、权限、协议适配、审计、撤销、群信息缓存、卡片渲染、绘图原语、字体
features/    各业务模块（禁言、精华、违禁词、进群、欢迎、文件、相册、群情报、声聊…）
web/         WebUI 接口层（service 组织数据，api 暴露路由）
pages/       WebUI 前端（原生 JS，无构建步骤）
tools/       辅助脚本
```

欢迎提 Issue 和 PR。改动业务逻辑请顺手补一个测试。
