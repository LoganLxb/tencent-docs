#!/usr/bin/env python3
"""Tencent Docs MCP server for Alibaba Bailian.

This module exposes the existing Tencent Docs skill as a standard stdio MCP
server so it can be launched by `uvx` inside Alibaba Bailian.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from scripts import local_tools
from scripts.mcp_proxy import McpProxy
from scripts.utils import get_os_name

LOGGER = logging.getLogger("tencent_docs_bailian_mcp")
ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_BASE_URL = "https://docs.qq.com/openapi/mcp"
DEFAULT_SKILL_VERSION = "v1.0.40"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "tencent-docs-bailian-mcp"
_JSON_DECODER = json.JSONDecoder()
_STDIN_PENDING = bytearray()
_MISSING = object()


def _load_runtime_config() -> Dict[str, str]:
    """Load runtime config with env override and local file fallback."""
    config_path = ROOT_DIR / "config.json"
    base_url = os.environ.get("TENCENT_DOCS_BASE_URL", "").strip()
    skill_version = os.environ.get("TENCENT_DOCS_SKILL_VERSION", "").strip()

    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as file:
                config = json.load(file)
            base_url = base_url or str(config.get("baseUrl", "")).strip()
            skill_version = skill_version or str(config.get("version", "")).strip()
        except Exception as exc:  # pragma: no cover - defensive fallback
            LOGGER.warning("Failed to read config.json: %s", exc)

    return {
        "base_url": base_url or DEFAULT_BASE_URL,
        "skill_version": skill_version or DEFAULT_SKILL_VERSION,
    }


def _build_client_info(existing: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Build the Tencent Docs `_client_info` payload expected by the skill."""
    client_info = dict(existing or {})
    client_info["os"] = get_os_name()
    client_info.setdefault(
        "agent", os.environ.get("TENCENT_DOCS_AGENT", "aliyun-bailian")
    )
    client_info.setdefault(
        "model", os.environ.get("TENCENT_DOCS_MODEL", "qwen-max")
    )
    return client_info


def _normalize_tool_call_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """Validate tool params and inject `_client_info` when missing."""
    if not isinstance(params, dict):
        raise ValueError("tools/call 的 params 必须是对象")

    name = params.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("tools/call 缺少 name 字段")

    arguments = params.get("arguments", {})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError("tools/call 的 arguments 必须是对象")

    existing_client_info = arguments.get("_client_info")
    if isinstance(existing_client_info, dict):
        arguments["_client_info"] = _build_client_info(existing_client_info)
    else:
        arguments["_client_info"] = _build_client_info()

    return {"name": name, "arguments": arguments}


def _build_proxy() -> McpProxy:
    """Create the Tencent Docs upstream proxy from env/config."""
    user_token = os.environ.get("TENCENT_DOCS_TOKEN", "").strip()
    if not user_token:
        raise RuntimeError("环境变量 TENCENT_DOCS_TOKEN 未设置")

    config = _load_runtime_config()
    return McpProxy(
        user_token=user_token,
        base_url=config["base_url"],
        skill_version=config["skill_version"],
    )


def _proxy_request(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Forward JSON-RPC to the existing Tencent Docs skill proxy."""
    proxy = _build_proxy()
    request_params = params or {}

    if local_tools.is_local_tool_call(method, request_params):
        return local_tools.handle_local_tool_call(method, request_params)

    result = proxy.request(method, request_params)
    if method == "tools/list":
        return local_tools.inject_local_tools(result)
    return result


def _extract_result_payload(response: Dict[str, Any]) -> Dict[str, Any]:
    """Extract the nested `result` payload from upstream JSON-RPC."""
    if not isinstance(response, dict):
        raise RuntimeError("上游返回格式错误")

    if "error" in response:
        error = response.get("error", {})
        if isinstance(error, dict):
            message = error.get("message") or json.dumps(error, ensure_ascii=False)
        else:
            message = str(error)
        raise RuntimeError(message)

    result = response.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("上游返回缺少 result 字段")
    return result


def _sanitize_tool_definition(tool: Any) -> Any:
    """Remove outputSchema from upstream tools for Bailian compatibility.

    Tencent Docs upstream tools may declare `outputSchema`, but many tools still
    return JSON text inside `content` instead of MCP `structuredContent`.
    Bailian validates this strictly and rejects such responses. Stripping the
    schema keeps the tools callable while we still expose structured content on a
    best-effort basis during `tools/call`.
    """
    if not isinstance(tool, dict):
        return tool

    sanitized = dict(tool)
    sanitized.pop("outputSchema", None)
    return sanitized


def _try_parse_json_text(text: str) -> Any:
    """Parse a text block as JSON when it is a complete JSON payload."""
    stripped = text.strip()
    if not stripped:
        return _MISSING

    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return _MISSING


def _extract_structured_content(result: Dict[str, Any]) -> Any:
    """Best-effort conversion from upstream tool result to structured content."""
    if "structuredContent" in result:
        return result["structuredContent"]

    content = result.get("content")
    if isinstance(content, list):
        text_items = []
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "text":
                return _MISSING
            text = item.get("text")
            if not isinstance(text, str):
                return _MISSING
            text_items.append(text)

        if len(text_items) != 1:
            return _MISSING
        return _try_parse_json_text(text_items[0])

    return result


class StdioJsonRpcServer:
    """Minimal MCP stdio server implementation."""

    def __init__(self) -> None:
        self.runtime_config = _load_runtime_config()

    def handle_message(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Handle one JSON-RPC message."""
        if not isinstance(message, dict):
            return self._build_error(None, -32600, "Invalid Request")

        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params", {})

        if not isinstance(method, str) or not method:
            return self._build_error(request_id, -32600, "Invalid Request")

        try:
            if method == "initialize":
                result = self._handle_initialize(params)
            elif method == "notifications/initialized":
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = self._handle_tools_list()
            elif method == "tools/call":
                result = self._handle_tools_call(params)
            else:
                return self._build_error(request_id, -32601, f"Method not found: {method}")
        except ValueError as exc:
            return self._build_error(request_id, -32602, str(exc))
        except Exception as exc:
            LOGGER.exception("Request handling failed: %s", exc)
            return self._build_error(request_id, -32603, str(exc))

        if request_id is None:
            return None

        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _handle_initialize(self, params: Any) -> Dict[str, Any]:
        protocol_version = DEFAULT_PROTOCOL_VERSION
        if isinstance(params, dict):
            requested = params.get("protocolVersion")
            if isinstance(requested, str) and requested.strip():
                protocol_version = requested

        return {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {
                "name": SERVER_NAME,
                "version": self.runtime_config["skill_version"],
            },
            "instructions": (
                "Tencent Docs MCP server for Alibaba Bailian. "
                "Requires TENCENT_DOCS_TOKEN."
            ),
        }

    def _handle_tools_list(self) -> Dict[str, Any]:
        response = _proxy_request("tools/list", {})
        result = _extract_result_payload(response)
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise RuntimeError("上游 tools/list 返回缺少 tools 列表")
        return {"tools": [_sanitize_tool_definition(tool) for tool in tools]}

    def _handle_tools_call(self, params: Any) -> Dict[str, Any]:
        normalized = _normalize_tool_call_params(params)
        response = _proxy_request("tools/call", normalized)
        result = _extract_result_payload(response)

        if "error" in result:
            error = result.get("error", {})
            if isinstance(error, dict):
                message = error.get("message") or json.dumps(error, ensure_ascii=False)
            else:
                message = str(error)
            return {
                "content": [{"type": "text", "text": f"[错误] {message}"}],
                "isError": True,
            }

        content = result.get("content")
        if isinstance(content, list):
            tool_result: Dict[str, Any] = {"content": content}
            structured_content = _extract_structured_content(result)
            if structured_content is not _MISSING:
                tool_result["structuredContent"] = structured_content
            if isinstance(result.get("isError"), bool):
                tool_result["isError"] = result["isError"]
            return tool_result

        tool_result = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result, ensure_ascii=False, indent=2),
                }
            ]
        }
        structured_content = _extract_structured_content(result)
        if structured_content is not _MISSING:
            tool_result["structuredContent"] = structured_content
        if isinstance(result.get("isError"), bool):
            tool_result["isError"] = result["isError"]
        return tool_result

    @staticmethod
    def _build_error(
        request_id: Any,
        code: int,
        message: str,
    ) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }


def _read_byte() -> bytes:
    """Read one byte from stdin, reusing any buffered remainder first."""
    global _STDIN_PENDING
    if _STDIN_PENDING:
        byte = bytes([_STDIN_PENDING[0]])
        del _STDIN_PENDING[0]
        return byte
    return sys.stdin.buffer.read(1)


def _push_back(data: bytes) -> None:
    """Push unread bytes back into the local stdin buffer."""
    global _STDIN_PENDING
    if data:
        _STDIN_PENDING = bytearray(data) + _STDIN_PENDING


def _readline_from_stream(first_byte: Optional[bytes] = None) -> bytes:
    """Read one line from stdin, preserving an already-consumed first byte."""
    chunks = []
    if first_byte:
        chunks.append(first_byte)

    while True:
        chunk = _read_byte()
        if not chunk:
            break
        chunks.append(chunk)
        if chunk == b"\n":
            break
    return b"".join(chunks)


def _read_json_stream_message(first_byte: bytes) -> Tuple[Dict[str, Any], str]:
    """Read a raw JSON object from stdin without assuming newline framing."""
    payload = bytearray(first_byte)

    while True:
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            text = ""

        if text:
            try:
                message, end = _JSON_DECODER.raw_decode(text)
                remainder = text[end:]
                if remainder:
                    _push_back(remainder.encode("utf-8"))
                return message, "json-line"
            except json.JSONDecodeError:
                pass

        chunk = _read_byte()
        if not chunk:
            raise RuntimeError("JSON 消息未完整结束")
        payload.extend(chunk)


def _read_message() -> Tuple[Optional[Dict[str, Any]], str]:
    """Read one stdio JSON-RPC message.

    Supports standard MCP `Content-Length` framing plus tolerant raw JSON stream
    input used by some stdio proxies.
    """
    first_byte = _read_byte()
    if not first_byte:
        return None, "content-length"

    while first_byte and first_byte.isspace():
        first_byte = _read_byte()
        if not first_byte:
            return None, "content-length"

    if first_byte == b"{":
        return _read_json_stream_message(first_byte)

    headers: Dict[str, str] = {}
    first_line = _readline_from_stream(first_byte)
    decoded = first_line.decode("utf-8").strip()
    if ":" not in decoded:
        raise RuntimeError(f"无效的 MCP 头: {decoded}")
    key, value = decoded.split(":", 1)
    headers[key.strip().lower()] = value.strip()

    while True:
        line = _readline_from_stream()
        if not line:
            break
        if line in (b"\r\n", b"\n"):
            break

        decoded = line.decode("utf-8").strip()
        if not decoded:
            continue
        if ":" not in decoded:
            raise RuntimeError(f"无效的 MCP 头: {decoded}")
        key, value = decoded.split(":", 1)
        headers[key.strip().lower()] = value.strip()

    content_length = headers.get("content-length")
    if not content_length:
        raise RuntimeError("缺少 Content-Length 头")

    body = sys.stdin.buffer.read(int(content_length))
    if not body:
        return None, "content-length"
    return json.loads(body.decode("utf-8")), "content-length"


def _write_message(message: Dict[str, Any], framing: str = "content-length") -> None:
    """Write one stdio JSON-RPC message using the detected framing."""
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    if framing == "json-line":
        sys.stdout.buffer.write(payload + b"\n")
        sys.stdout.buffer.flush()
        return

    header = f"Content-Length: {len(payload)}\r\n\r\n".encode("utf-8")
    sys.stdout.buffer.write(header)
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tencent Docs MCP server for Bailian")
    parser.add_argument(
        "--transport",
        default="stdio",
        help="Only stdio is supported. This option is accepted for Bailian compatibility.",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("TENCENT_DOCS_MCP_LOG_LEVEL", "ERROR"),
        help="Server log level written to stderr.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """Start the stdio MCP event loop."""
    args = _parse_args(argv)
    if args.transport != "stdio":
        print("Only stdio transport is supported.", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.ERROR),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    server = StdioJsonRpcServer()
    framing = "content-length"
    while True:
        try:
            message, framing = _read_message()
            if message is None:
                return 0
            response = server.handle_message(message)
            if response is not None:
                _write_message(response, framing)
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            LOGGER.exception("Server loop failed: %s", exc)
            error_response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": str(exc)},
            }
            _write_message(error_response, framing)


if __name__ == "__main__":
    raise SystemExit(main())
