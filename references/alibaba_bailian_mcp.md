# 阿里百炼 MCP 接入说明

本文档说明如何把当前仓库直接作为阿里百炼可运行的 MCP 服务接入。

## 方案概述

当前仓库原本是一个腾讯文档 Skill 包，核心业务能力已经通过远端 `baseUrl` 提供。

本次新增的 `bailian_mcp_server.py` 做了三件事：

1. 以标准 `stdio` MCP Server 方式对外提供 `initialize`、`tools/list`、`tools/call`
2. 复用现有 `scripts/mcp_proxy.py` 与 `scripts/local_tools.py`
3. 自动补齐 `_client_info`，避免阿里百炼侧调用时缺少腾讯文档 Skill 要求的客户端信息

## 百炼控制台推荐配置

适用场景：在百炼 MCP 管理中选择"脚本部署"，上传当前仓库 ZIP 包。

> 常见情况下，百炼会把上传的代码解压到 `./CODE` 目录，因此下面使用 `--with-editable ./CODE`。
> 如果你的实际解压目录不同，请同步替换该路径。

```json
{
  "mcpServers": {
    "tencent-docs-bailian-mcp": {
      "command": "uvx",
      "args": [
        "--with-editable",
        "./CODE",
        "tencent-docs-bailian-mcp",
        "--transport",
        "stdio"
      ],
      "transport": "stdio",
      "env": {
        "TENCENT_DOCS_TOKEN": "请填腾讯文档 Skill Token",
        "TENCENT_DOCS_AGENT": "aliyun-bailian",
        "TENCENT_DOCS_MODEL": "qwen-max"
      }
    }
  }
}
```

## Git 仓库方式

适用场景：你把当前仓库推到 Git 平台后，希望百炼直接通过 Git 安装。

```json
{
  "mcpServers": {
    "tencent-docs-bailian-mcp": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/LoganLxb/tencent-docs.git",
        "tencent-docs-bailian-mcp",
        "--transport",
        "stdio"
      ],
      "transport": "stdio",
      "env": {
        "TENCENT_DOCS_TOKEN": "请填腾讯文档 Skill Token",
        "TENCENT_DOCS_AGENT": "aliyun-bailian",
        "TENCENT_DOCS_MODEL": "qwen-max"
      }
    }
  }
}
```

## 需要的环境变量

- `TENCENT_DOCS_TOKEN`：必填，腾讯文档 Skill 鉴权 Token
- `TENCENT_DOCS_AGENT`：选填，默认 `aliyun-bailian`
- `TENCENT_DOCS_MODEL`：选填，默认 `qwen-max`
- `TENCENT_DOCS_BASE_URL`：选填，默认读取 `config.json`，未读取到时回退为腾讯文档 MCP 地址
- `TENCENT_DOCS_SKILL_VERSION`：选填，默认读取 `config.json`
- `TENCENT_DOCS_MCP_LOG_LEVEL`：选填，默认 `ERROR`

## 上传代码建议

打包 ZIP 时建议直接以仓库根目录为 ZIP 根目录，确保以下文件位于压缩包顶层：

- `pyproject.toml`
- `bailian_mcp_server.py`
- `scripts/`
- `config.json`
- `SKILL.md`
- `references/`

## 接入后验证

百炼中创建完成后，优先做以下验证：

1. 查看工具列表是否成功加载
2. 先调用 `manage.recent_online_file` 或 `manage.search_file` 等基础工具
3. 再调用 `create_smartcanvas_by_mdx` 之类的实际业务工具

如果工具列表加载失败，优先检查：

- `TENCENT_DOCS_TOKEN` 是否已正确配置
- 百炼配置中的启动命令是否为 `uvx`
- `args` 是否包含 `--with-editable ./CODE`
- 上传 ZIP 后解压目录是否确实为 `./CODE`
- 日志中是否出现 `TENCENT_DOCS_TOKEN 未设置`
