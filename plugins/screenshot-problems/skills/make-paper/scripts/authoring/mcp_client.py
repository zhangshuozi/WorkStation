"""Problem Studio 统一 OJ MCP HTTP 客户端。

所有与 codefun2000 主站的读写操作均通过本地/配置的 OJ MCP Streamable HTTP 网关
（默认 http://127.0.0.1:8787/mcp）发起无状态 JSON-RPC `tools/call` 调用，
不再直接拼装主站 HTTP REST 请求。
"""
import json
import os
import threading
from urllib.parse import urlsplit

import requests

from . import config

_id_lock = threading.Lock()
_req_id = 0


def _next_id() -> int:
    global _req_id
    with _id_lock:
        _req_id += 1
        return _req_id


class McpError(ValueError):
    """MCP 工具调用返回业务错误或网关异常（继承 ValueError 以兼容各业务路由的 400 错误转换）。"""

    def __init__(self, message: str, *, status: int = 0, code: str = "", details=None):
        super().__init__(message)
        self.status = int(status or 0)
        self.code = str(code or "")
        self.details = details


class ToolError(McpError):
    """The gateway reached the named OJ tool and returned a business error."""


def mcp_url() -> str:
    return (os.environ.get("OJ_MCP_URL") or config.OJ_MCP_URL or "http://127.0.0.1:8787/mcp").strip()


def _parse_rpc_response(resp: requests.Response):
    """同时兼容 application/json 与 Streamable HTTP 的 text/event-stream (SSE) 响应。"""
    ct = (resp.headers.get("content-type") or "").lower()
    raw_bytes = getattr(resp, "content", None)
    if isinstance(raw_bytes, (bytes, bytearray)):
        text = raw_bytes.decode("utf-8", "replace")
    else:
        text = resp.text or ""
    if "text/event-stream" in ct:
        messages = []
        data_lines = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                if data_lines:
                    payload = "\n".join(data_lines)
                    data_lines = []
                    try:
                        messages.append(json.loads(payload))
                    except ValueError:
                        pass
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            try:
                messages.append(json.loads("\n".join(data_lines)))
            except ValueError:
                pass
        for msg in reversed(messages):
            if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                return msg
        raise McpError(f"MCP SSE 响应中未找到结果（HTTP {resp.status_code}）", status=resp.status_code)
    try:
        return json.loads(text) if text else resp.json()
    except ValueError as exc:
        raise McpError(
            f"MCP 返回了非 JSON 内容（HTTP {resp.status_code}）：{text[:240]}",
            status=resp.status_code,
        ) from exc


def _rpc(method, params, api_key, timeout, url):
    name = params.get("name", method)
    key = (api_key or "").strip()
    if not key:
        raise PermissionError("请先在「设置」里填写 CodeFun2000 秘钥（CF_API_KEY）")
    endpoint = (url or mcp_url()).strip()
    payload = {
        "jsonrpc": "2.0",
        "id": _next_id(),
        "method": method,
        "params": params,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Api-Key": key,
    }
    try:
        # The local gateway should remain reachable when a system proxy is offline.
        local_gateway = urlsplit(endpoint).hostname in {"127.0.0.1", "localhost", "::1"}
        proxies = {"http": "", "https": "", "all": ""} if local_gateway else None
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout, proxies=proxies, allow_redirects=False)
    except requests.RequestException as exc:
        raise McpError(
            f"无法连接 OJ MCP 网关（{endpoint}）：{type(exc).__name__}: {exc}",
            status=503,
        ) from exc

    if 300 <= resp.status_code < 400:
        raise McpError("OJ 网关返回重定向，请检查 OJ_MCP_URL。")

    if resp.status_code in (401, 403):
        msg = ""
        try:
            err_body = resp.json()
            if isinstance(err_body, dict):
                msg = str(err_body.get("error") or err_body.get("message") or "")
        except ValueError:
            msg = (resp.text or "")[:200]
        raise PermissionError(msg or f"CF 秘钥无效或没有调用 {name} 的权限（HTTP {resp.status_code}），请到设置里更新")

    if resp.status_code >= 400:
        detail = ""
        try:
            err_body = resp.json()
            if isinstance(err_body, dict):
                detail = str(err_body.get("error") or err_body.get("message") or "")
        except ValueError:
            detail = (resp.text or "")[:240]
        raise McpError(
            detail or f"MCP 网关调用 {name} 失败（HTTP {resp.status_code}）",
            status=resp.status_code,
        )

    rpc = _parse_rpc_response(resp)
    if not isinstance(rpc, dict):
        raise McpError(f"MCP 响应格式异常：{str(rpc)[:200]}")

    if rpc.get("error"):
        err = rpc["error"]
        msg = str(err.get("message") if isinstance(err, dict) else err)
        raise McpError(f"MCP 工具 {name} 调用出错：{msg}", status=400, details=err)

    return rpc.get("result")


def list_tools(api_key):
    names, seen = set(), set()
    params = {}
    while True:
        result = _rpc("tools/list", params, api_key, 20, "")
        if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
            raise McpError("工具列表格式异常，请检查副机配置的 OJ MCP 网关地址和版本")
        names.update(t["name"] for t in result["tools"] if isinstance(t, dict) and isinstance(t.get("name"), str))
        cursor = result.get("nextCursor")
        if not cursor:
            return names
        if not isinstance(cursor, str) or cursor in seen:
            raise McpError("工具列表分页异常，请检查 OJ MCP 网关版本")
        seen.add(cursor)
        params = {"cursor": cursor}


def call_tool(name: str, arguments: dict, api_key: str, *, timeout: int = 120, url: str = ""):
    result = _rpc("tools/call", {"name": name, "arguments": arguments or {}}, api_key, timeout, url)
    if not isinstance(result, dict):
        return result

    text_payload = ""
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            text_payload = str(block.get("text") or "")
            break

    parsed = None
    if text_payload:
        try:
            parsed = json.loads(text_payload)
        except ValueError:
            parsed = text_payload

    if result.get("isError"):
        if isinstance(parsed, dict):
            status = int(parsed.get("status") or 0)
            code = str(parsed.get("code") or "")
            msg = str(parsed.get("message") or parsed.get("error") or text_payload[:300])
            details = parsed.get("details")
            if name == "oj_submit_code" and parsed.get("rid"):
                details = {**(details if isinstance(details, dict) else {}), "rid": parsed["rid"]}
            if status in (401, 403):
                raise PermissionError(msg)
            raise ToolError(msg, status=status, code=code, details=details)
        raise McpError(str(parsed or f"MCP 工具 {name} 执行失败"))

    return parsed
