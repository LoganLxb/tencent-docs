[OPEN]

# Debug Session: mcp-init-timeout

## Symptom

- AI 侧无法正常调用腾讯文档 MCP。
- 当前已拿到 `debug.txt`，日志显示 `supergateway` 已启动并把 `initialize` 发给子进程，但未见明确成功返回。

## Scope

- Project: `tencent-docs`
- Entry: `bailian_mcp_server.py`
- Launch mode: `uvx --from git+https://github.com/LoganLxb/tencent-docs.git tencent-docs-bailian-mcp --transport stdio`

## Initial Hypotheses

1. `uvx --from git+...` 在函数环境里冷启动过慢，导致 `initialize` 超时。
2. `supergateway` 并发拉起多个 child，触发 uv git cache lock，后续 child 阻塞。
3. stdio framing 与客户端预期不一致，服务端已启动但响应未被正确读到。
4. 入口包安装成功，但运行后在 `initialize` 前后有隐性异常写入了 stderr/stdout，干扰 MCP 通信。
5. 环境变量或远端依赖在 `tools/list` 阶段才触发失败，表面看像“调用不起来”。

## Evidence To Collect

- `debug.txt` 中 `initialize` 之后是否有 child -> SSE 的返回。
- 本地直接对 `bailian_mcp_server.py` 发送 `initialize` 是否能立即返回。
- 是否存在 `tools/list` / `tools/call` 前就阻塞在安装或锁等待。

## Evidence Summary

- `initialize` 请求确实发到了 child。
- 前两次失败发生在 `uvx` 拉取 Git 构建阶段，不是在 Python MCP 入口内部。
- 失败原因明确包含 Git TLS 拉取失败与 uv cache lock 等待。
- 后续某次启动成功后，`initialize` 与 `tools/list` 都已成功返回，说明服务实现本身可工作。

## Hypothesis Status

1. Confirmed: `uvx --from git+...` 冷启动和构建过程会显著拖慢启动。
2. Confirmed: 并发 child 触发 uv git cache lock，放大了启动不稳定。
3. Rejected: 当前日志已看到标准 JSON `initialize` 返回，不是 framing 错误。
4. Rejected: 当前日志未见业务代码在 stdout 输出脏数据破坏协议。
5. Partially rejected: 至少在本次日志里，`tools/list` 已成功；是否后续 `tools/call` 失败，当前日志未覆盖。

## Current Assessment

- 当前更像“部署与冷启动问题”，不是 `bailian_mcp_server.py` 业务逻辑错误。
- 需要优先优化启动方式和并发策略，而不是继续改业务代码。
## Constraints

- 在拿到更明确运行证据前，不修改业务逻辑。
- 若需要改代码，第一步只加诊断性插桩。
