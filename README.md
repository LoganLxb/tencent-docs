# Tencent Docs Bailian MCP

把当前腾讯文档 Skill 仓库封装为可在阿里百炼中运行的 `stdio MCP server`。

## 这个仓库解决什么问题

原始仓库已经具备腾讯文档 Skill 的核心业务代理能力：

- 远端腾讯文档 MCP 转发
- 本地伪工具注入
- 版本偏好管理

本仓库新增了一层标准 MCP Server 入口，使其可以直接被阿里百炼通过 `uvx` 启动并识别为一个 MCP 服务。

## 核心入口

- `bailian_mcp_server.py`
  - 实现 `initialize`、`tools/list`、`tools/call`
  - 使用 `stdio` 传输
  - 自动补齐腾讯文档 Skill 要求的 `_client_info`
- `pyproject.toml`
  - 提供 `uvx` 启动入口 `tencent-docs-bailian-mcp`
- `references/alibaba_bailian_mcp.md`
  - 提供阿里百炼控制台配置示例

## 本地运行

先配置腾讯文档 Token：

```bash
export TENCENT_DOCS_TOKEN="your_token_here"
```

然后在仓库根目录运行：

```bash
python3 bailian_mcp_server.py --transport stdio
```

如果你本地安装了 `uvx`，也可以直接按包入口方式运行：

```bash
uvx --with-editable . tencent-docs-bailian-mcp --transport stdio
```

## 阿里百炼接入

推荐直接使用"脚本部署 + 上传仓库 ZIP"方式。

百炼 MCP 服务配置示例：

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

详细说明见：[references/alibaba_bailian_mcp.md](references/alibaba_bailian_mcp.md)

## Git 仓库方式

如果阿里百炼支持直接从 Git 拉取，可使用当前仓库地址：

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
        "TENCENT_DOCS_TOKEN": "请填腾讯文档 Skill Token"
      }
    }
  }
}
```

## 环境变量

- `TENCENT_DOCS_TOKEN`：必填
- `TENCENT_DOCS_AGENT`：选填，默认 `aliyun-bailian`
- `TENCENT_DOCS_MODEL`：选填，默认 `qwen-max`
- `TENCENT_DOCS_BASE_URL`：选填，默认读取 `config.json`
- `TENCENT_DOCS_SKILL_VERSION`：选填，默认读取 `config.json`
- `TENCENT_DOCS_MCP_LOG_LEVEL`：选填，默认 `ERROR`

## 验证建议

部署完成后，建议先在百炼控制台测试以下工具：

1. `manage.recent_online_file`
2. `manage.search_file`
3. `create_smartcanvas_by_mdx`

如果工具列表加载失败，优先检查：

- Token 是否已配置
- 启动命令是否为 `uvx`
- ZIP 解压目录是否为 `./CODE`
- 日志中是否出现 `TENCENT_DOCS_TOKEN 未设置`
