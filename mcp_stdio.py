"""Zero-dependency Python stdlib MCP (Model Context Protocol) stdio server.

Implements JSON-RPC 2.0 over newline-delimited UTF-8 stdio for:
- initialize / notifications/initialized / ping
- tools/list / tools/call (with _meta, structuredContent, and Context._meta)
- resources/list / resources/templates/list / resources/read (with SEP-1865 _meta)
"""

from __future__ import annotations

import concurrent.futures
import inspect
import io
import json
import sys
import threading
import types as pytypes
from dataclasses import dataclass, field
from typing import Any, Callable, Union, get_args, get_origin, get_type_hints


@dataclass
class TextContent:
    type: str = "text"
    text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "text": self.text}


@dataclass
class CallToolResult:
    content: list[TextContent] = field(default_factory=list)
    structuredContent: dict[str, Any] | None = None
    isError: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "content": [
                c.to_dict() if hasattr(c, "to_dict") else dict(c)
                for c in self.content
            ],
            "isError": bool(self.isError),
        }
        if self.structuredContent is not None:
            out["structuredContent"] = self.structuredContent
        return out


@dataclass
class RequestContext:
    meta: dict[str, Any] | None = None


@dataclass
class Context:
    request_context: RequestContext = field(default_factory=RequestContext)


def _schema_for_annotation(ann: Any) -> dict[str, Any]:
    """Convert a Python type annotation into a compact JSON Schema snippet."""
    if ann is inspect.Parameter.empty or ann is Any:
        return {}
    if isinstance(ann, str):
        s = ann.strip()
        parts = [p.strip() for p in s.split("|")]
        if len(parts) > 1:
            non_none = [p for p in parts if p != "None"]
            has_none = len(non_none) < len(parts)
            if len(non_none) == 1:
                base = _schema_for_annotation(non_none[0])
                if has_none:
                    return {"anyOf": [base, {"type": "null"}]} if base else {}
                return base
            schemas = [_schema_for_annotation(p) for p in non_none]
            if has_none:
                schemas.append({"type": "null"})
            return {"anyOf": [x for x in schemas if x]}
        mapping = {
            "str": {"type": "string"},
            "int": {"type": "integer"},
            "float": {"type": "number"},
            "bool": {"type": "boolean"},
            "dict": {"type": "object"},
            "list": {"type": "array"},
            "None": {"type": "null"},
        }
        return mapping.get(s, {})

    origin = get_origin(ann)
    if origin in (Union, pytypes.UnionType):
        args = list(get_args(ann))
        non_none = [a for a in args if a is not type(None)]
        has_none = len(non_none) < len(args)
        if len(non_none) == 1:
            base = _schema_for_annotation(non_none[0])
            if has_none:
                return {"anyOf": [base, {"type": "null"}]} if base else {}
            return base
        schemas = [_schema_for_annotation(a) for a in non_none]
        if has_none:
            schemas.append({"type": "null"})
        return {"anyOf": [x for x in schemas if x]}

    if ann is str:
        return {"type": "string"}
    if ann is int:
        return {"type": "integer"}
    if ann is float:
        return {"type": "number"}
    if ann is bool:
        return {"type": "boolean"}
    if ann is dict or origin is dict:
        return {"type": "object"}
    if ann is list or origin is list:
        return {"type": "array"}
    if ann is type(None):
        return {"type": "null"}
    return {}


def _is_context_param(name: str, ann: Any) -> bool:
    if name == "ctx":
        return True
    if ann is Context:
        return True
    if isinstance(ann, str) and "Context" in ann:
        return True
    origin = get_origin(ann)
    if origin in (Union, pytypes.UnionType):
        if any(a is Context for a in get_args(ann)):
            return True
    return False


def _matches_schema(val: Any, schema: dict[str, Any]) -> bool:
    """Validate a runtime JSON value against a compact JSON Schema node."""
    if not schema:
        return True
    if "anyOf" in schema:
        return any(_matches_schema(val, sub) for sub in schema["anyOf"])
    stype = schema.get("type")
    if stype is None:
        return True
    if stype == "string":
        return isinstance(val, str)
    if stype == "boolean":
        return isinstance(val, bool)
    if stype == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if stype == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if stype == "object":
        return isinstance(val, dict)
    if stype == "array":
        return isinstance(val, list)
    if stype == "null":
        return val is None
    return True


def _build_input_schema(fn: Callable[..., Any]) -> tuple[dict[str, Any], str | None, set[str]]:
    """Build JSON Schema for a tool handler and detect its Context parameter name (if any)."""
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}

    properties: dict[str, Any] = {}
    required: list[str] = []
    ctx_param_name: str | None = None
    param_names: set[str] = set()

    for pname, param in sig.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        ann = hints.get(pname, param.annotation)
        if _is_context_param(pname, ann):
            ctx_param_name = pname
            continue
        param_names.add(pname)
        prop = _schema_for_annotation(ann)
        prop["title"] = pname.replace("_", " ").title()
        if param.default is inspect.Parameter.empty:
            required.append(pname)
        else:
            prop["default"] = param.default
        properties[pname] = prop

    schema: dict[str, Any] = {
        "type": "object",
        "title": f"{fn.__name__}Arguments",
        "properties": properties,
    }
    if required:
        schema["required"] = required
    return schema, ctx_param_name, param_names


@dataclass
class _ToolEntry:
    name: str
    title: str | None
    description: str
    meta: dict[str, Any] | None
    fn: Callable[..., Any]
    input_schema: dict[str, Any]
    ctx_param_name: str | None
    param_names: set[str]

    def validate_arguments(self, raw_args: dict[str, Any]) -> str | None:
        required = self.input_schema.get("required") or []
        for req in required:
            if req not in raw_args:
                return f"Missing required parameter: {req}"
        properties = self.input_schema.get("properties") or {}
        for k, v in raw_args.items():
            if k not in self.param_names:
                continue
            prop_schema = properties.get(k) or {}
            if not _matches_schema(v, prop_schema):
                return f"Invalid type for parameter '{k}': got {type(v).__name__}"
        return None

    def descriptor(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.title is not None:
            out["title"] = self.title
        if self.meta is not None:
            out["_meta"] = self.meta
        return out


@dataclass
class _ResourceEntry:
    uri: str
    name: str
    title: str | None
    description: str
    mime_type: str
    meta: dict[str, Any] | None
    fn: Callable[[], str]

    def descriptor(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }
        if self.title is not None:
            out["title"] = self.title
        if self.meta is not None:
            out["_meta"] = self.meta
        return out


class StdioMCPServer:
    """Minimal, thread-safe, zero-dependency MCP stdio server."""

    SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
        "2025-06-18",
        "2025-03-26",
        "2024-11-05",
    )
    DEFAULT_PROTOCOL_VERSION = "2025-03-26"

    def __init__(self, name: str, version: str = "1.2.10") -> None:
        self.name = name
        self.version = version
        self._tools: dict[str, _ToolEntry] = {}
        self._resources: dict[str, _ResourceEntry] = {}
        self._write_lock = threading.Lock()

    def tool(
        self,
        *,
        name: str | None = None,
        title: str | None = None,
        description: str = "",
        meta: dict[str, Any] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            tname = name or fn.__name__
            schema, ctx_param_name, param_names = _build_input_schema(fn)
            self._tools[tname] = _ToolEntry(
                name=tname,
                title=title,
                description=description or (inspect.getdoc(fn) or ""),
                meta=meta,
                fn=fn,
                input_schema=schema,
                ctx_param_name=ctx_param_name,
                param_names=param_names,
            )
            return fn

        return decorator

    def resource(
        self,
        uri: str,
        *,
        name: str | None = None,
        title: str | None = None,
        description: str = "",
        mime_type: str = "text/plain",
        meta: dict[str, Any] | None = None,
    ) -> Callable[[Callable[[], str]], Callable[[], str]]:
        def decorator(fn: Callable[[], str]) -> Callable[[], str]:
            self._resources[uri] = _ResourceEntry(
                uri=uri,
                name=name or fn.__name__,
                title=title,
                description=description or (inspect.getdoc(fn) or ""),
                mime_type=mime_type,
                meta=meta,
                fn=fn,
            )
            return fn

        return decorator

    def handle_message(self, msg: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Process a parsed JSON-RPC 2.0 message or batch and return response(s) (or None for notifications)."""
        if isinstance(msg, list):
            if not msg:
                return self._error(None, -32600, "Invalid Request: empty batch")
            responses: list[dict[str, Any]] = []
            for item in msg:
                res = self._handle_single_message(item)
                if res is not None:
                    responses.append(res)
            return responses if responses else None
        return self._handle_single_message(msg)

    def _handle_single_message(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict):
            return self._error(None, -32600, "Invalid Request")

        if msg.get("jsonrpc") != "2.0":
            raw_id = msg.get("id")
            safe_id = raw_id if (raw_id is None or (isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool))) else None
            return self._error(safe_id, -32600, "Invalid Request: jsonrpc must be '2.0'")

        has_id = "id" in msg
        req_id = msg.get("id")
        if has_id and not (req_id is None or (isinstance(req_id, (str, int)) and not isinstance(req_id, bool))):
            return self._error(None, -32600, "Invalid Request: id must be string, integer, or null")

        method = msg.get("method")
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            if has_id:
                return self._error(req_id, -32602, "Invalid params")
            return None

        if not isinstance(method, str):
            # Ignore stray responses without a method
            if has_id and "result" not in msg and "error" not in msg:
                return self._error(req_id, -32600, "Invalid Request")
            return None

        # Notifications have no id and must not receive a response
        if not has_id or method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                client_proto = params.get("protocolVersion")
                proto = (
                    client_proto
                    if isinstance(client_proto, str) and client_proto in self.SUPPORTED_PROTOCOL_VERSIONS
                    else self.DEFAULT_PROTOCOL_VERSION
                )
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": proto,
                        "capabilities": {
                            "experimental": {},
                            "resources": {
                                "subscribe": False,
                                "listChanged": False,
                            },
                            "tools": {
                                "listChanged": False,
                            },
                        },
                        "serverInfo": {
                            "name": self.name,
                            "version": self.version,
                        },
                    },
                )

            if method == "ping":
                return self._ok(req_id, {})

            if method == "tools/list":
                return self._ok(
                    req_id,
                    {"tools": [entry.descriptor() for entry in self._tools.values()]},
                )

            if method == "tools/call":
                tname = params.get("name")
                if not isinstance(tname, str) or tname not in self._tools:
                    return self._error(req_id, -32602, f"Unknown tool: {tname!r}")
                entry = self._tools[tname]
                raw_args = params.get("arguments")
                if raw_args is None:
                    raw_args = {}
                if not isinstance(raw_args, dict):
                    return self._error(req_id, -32602, "Tool arguments must be an object")

                val_err = entry.validate_arguments(raw_args)
                if val_err is not None:
                    return self._error(req_id, -32602, val_err)

                call_kwargs = {k: v for k, v in raw_args.items() if k in entry.param_names}
                if entry.ctx_param_name is not None:
                    req_meta = params.get("_meta")
                    call_kwargs[entry.ctx_param_name] = Context(
                        request_context=RequestContext(
                            meta=req_meta if isinstance(req_meta, dict) else None
                        )
                    )
                try:
                    res = entry.fn(**call_kwargs)
                except TypeError as exc:
                    return self._error(req_id, -32602, f"Invalid tool parameters: {exc}")
                except Exception as exc:
                    err_res = CallToolResult(
                        content=[TextContent(type="text", text=f"Tool error: {exc}")],
                        isError=True,
                    )
                    return self._ok(req_id, err_res.to_dict())

                if isinstance(res, CallToolResult):
                    return self._ok(req_id, res.to_dict())
                if isinstance(res, dict) and "content" in res:
                    return self._ok(req_id, res)
                return self._ok(
                    req_id,
                    CallToolResult(
                        content=[TextContent(type="text", text=str(res))]
                    ).to_dict(),
                )

            if method == "resources/list":
                return self._ok(
                    req_id,
                    {"resources": [entry.descriptor() for entry in self._resources.values()]},
                )

            if method == "resources/templates/list":
                return self._ok(req_id, {"resourceTemplates": []})

            if method == "resources/read":
                uri = params.get("uri")
                if not isinstance(uri, str) or uri not in self._resources:
                    return self._error(req_id, -32002, f"Resource not found: {uri!r}")
                entry = self._resources[uri]
                text = entry.fn()
                item: dict[str, Any] = {
                    "uri": entry.uri,
                    "mimeType": entry.mime_type,
                    "text": text,
                }
                if entry.meta is not None:
                    item["_meta"] = entry.meta
                return self._ok(req_id, {"contents": [item]})

            return self._error(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            return self._error(req_id, -32603, f"Internal error: {exc}")

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def _send(self, out_stream: Any, payload: dict[str, Any] | list[dict[str, Any]]) -> None:
        raw = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            out_stream.write(raw)
            out_stream.flush()

    def run(self, transport: str = "stdio") -> None:
        if transport != "stdio":
            raise ValueError(f"Unsupported transport: {transport}")

        import time as _time

        in_stream = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
        out_stream = sys.stdout.buffer
        max_inflight = 32
        inflight_sem = threading.BoundedSemaphore(max_inflight)

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="mcp-stdio")
        futures: set[concurrent.futures.Future[Any]] = set()

        def _dispatch(message: Any, release_sem: bool = False) -> None:
            try:
                resp = self.handle_message(message)
                if resp is not None:
                    try:
                        self._send(out_stream, resp)
                    except (BrokenPipeError, OSError):
                        pass
            finally:
                if release_sem:
                    inflight_sem.release()

        try:
            for line in in_stream:
                s = line.strip()
                if not s:
                    continue
                try:
                    msg = json.loads(s)
                except json.JSONDecodeError as exc:
                    self._send(out_stream, self._error(None, -32700, f"Parse error: {exc}"))
                    continue

                # Keep initialize synchronous so handshake finishes before any subsequent tool call
                if isinstance(msg, dict) and msg.get("method") == "initialize":
                    _dispatch(msg, release_sem=False)
                else:
                    inflight_sem.acquire()
                    fut = pool.submit(_dispatch, msg, True)
                    futures.add(fut)
                    if len(futures) > max_inflight:
                        futures = {f for f in futures if not f.done()}
        except (KeyboardInterrupt, BrokenPipeError):
            pass
        finally:
            deadline = _time.monotonic() + 2.0
            for fut in list(futures):
                if fut.done():
                    continue
                rem = deadline - _time.monotonic()
                if rem <= 0:
                    fut.cancel()
                    continue
                try:
                    fut.result(timeout=rem)
                except Exception:
                    pass
            pool.shutdown(wait=False, cancel_futures=True)
