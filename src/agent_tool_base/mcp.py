from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from .exit_codes import ToolError
from .redaction import redact_data, redact_text
from .skill import FRONTMATTER_REGEX, extract_skill_name

MCP_PROTOCOL_VERSION = "2025-06-18"
SKILLS_EXTENSION_ID = "io.modelcontextprotocol/skills"

_SCALAR_DESC_REGEX = re.compile(r"^[ \t]*description:[ \t]*[\"']?([^\"'\r\n]+)[\"']?[ \t]*$", re.MULTILINE)


def _extract_skill_description(content: str) -> str:
    match = FRONTMATTER_REGEX.search(content)
    if not match:
        return ""
    fm_body = match.group(1) or ""
    desc_match = _SCALAR_DESC_REGEX.search(fm_body)
    return desc_match.group(1).strip() if desc_match else ""


def _command_to_mcp_tool(cmd: dict[str, Any]) -> dict[str, Any]:
    """Convert a Command Schema entry into an MCP Tool definition."""
    tool_name = cmd["name"].replace(" ", "_").replace("-", "_")
    properties: dict[str, Any] = {}
    required: list[str] = []

    for arg in cmd.get("arguments", []):
        prop_type = arg.get("type", "string")
        if prop_type not in ("string", "integer", "number", "boolean"):
            prop_type = "string"
        properties[arg["name"]] = {
            "type": prop_type,
            "description": arg.get("description", ""),
        }
        if arg.get("mandatory", True):
            required.append(arg["name"])

    for opt in cmd.get("options", []):
        key = opt["name"].lstrip("-").replace("-", "_")
        prop_type = "string" if opt.get("takesValue", True) else "boolean"
        properties[key] = {
            "type": prop_type,
            "description": opt.get("description", ""),
        }
        if opt.get("mandatory", False):
            required.append(key)

    mutates = bool(cmd.get("mutates", False))
    return {
        "name": tool_name,
        "description": cmd.get("description", ""),
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
        },
        "annotations": {
            "readOnlyHint": not mutates,
            "destructiveHint": mutates,
        },
    }


class McpStdioServer:
    """Zero-dependency stdio JSON-RPC 2.0 MCP server with SEP-2640 (io.modelcontextprotocol/skills)."""

    def __init__(
        self,
        name: str,
        version: str,
        schema: dict[str, Any],
        tool_executor: Callable[[str, dict[str, Any]], Any],
        skill_content: str | None = None,
        skill_dir: Path | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.schema = schema
        self.tool_executor = tool_executor
        self.skill_content = skill_content
        self.skill_dir = skill_dir
        self._tool_map: dict[str, str] = {
            cmd["name"].replace(" ", "_").replace("-", "_"): cmd["name"]
            for cmd in schema.get("commands", [])
        }

    def _collect_skill_files(self) -> dict[str, tuple[str, bytes]]:
        """Collect SKILL.md and optional references/* as {rel_path: (uri, bytes)}."""
        skill_name = extract_skill_name(self.skill_content or "") or self.name
        files: dict[str, tuple[str, bytes]] = {}

        if self.skill_dir is not None and self.skill_dir.is_dir():
            for path in sorted(self.skill_dir.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(self.skill_dir).as_posix()
                    uri = f"skill://{skill_name}/{rel}"
                    files[rel] = (uri, path.read_bytes())
        elif self.skill_content:
            uri = f"skill://{skill_name}/SKILL.md"
            files["SKILL.md"] = (uri, self.skill_content.encode("utf-8"))

        return files

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request and return the response dict (or None for notifications)."""
        method = request.get("method", "")
        req_id = request.get("id")
        params = request.get("params") or {}

        # Notifications have no id
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                capabilities: dict[str, Any] = {
                    "tools": {},
                    "resources": {},
                }
                if self.skill_content or (self.skill_dir and self.skill_dir.is_dir()):
                    capabilities["experimental"] = {
                        SKILLS_EXTENSION_ID: {"directoryRead": True},
                    }
                return self._ok(req_id, {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": capabilities,
                    "serverInfo": {"name": self.name, "version": self.version},
                })

            if method == "ping":
                return self._ok(req_id, {})

            if method == "tools/list":
                tools = [_command_to_mcp_tool(c) for c in self.schema.get("commands", [])]
                return self._ok(req_id, {"tools": tools})

            if method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments") or {}
                cmd_name = self._tool_map.get(tool_name)
                if cmd_name is None:
                    return self._error(req_id, -32602, f"Unknown tool: {tool_name}")
                try:
                    result = self.tool_executor(cmd_name, arguments)
                    clean = redact_data(result) if isinstance(result, (dict, list)) else result
                    text = (
                        json.dumps(clean, ensure_ascii=False, indent=2)
                        if isinstance(clean, (dict, list))
                        else redact_text(str(clean))
                    )
                    return self._ok(req_id, {
                        "content": [{"type": "text", "text": text}],
                        "isError": False,
                    })
                except ToolError as err:
                    return self._ok(req_id, {
                        "content": [{"type": "text", "text": json.dumps(err.to_error_dict(), ensure_ascii=False)}],
                        "isError": True,
                    })

            if method == "skills/list":
                files = self._collect_skill_files()
                if not files:
                    return self._ok(req_id, {"skills": []})
                skill_md_bytes = files.get("SKILL.md", ("", b""))[1]
                skill_md_text = skill_md_bytes.decode("utf-8", errors="replace")
                skill_name = extract_skill_name(skill_md_text) or self.name
                return self._ok(req_id, {
                    "skills": [
                        {
                            "name": skill_name,
                            "description": _extract_skill_description(skill_md_text),
                            "uri": f"skill://{skill_name}/SKILL.md",
                        }
                    ]
                })

            if method == "skills/get":
                files = self._collect_skill_files()
                if not files:
                    return self._error(req_id, -32602, "No skills available on this server")
                skill_md_text = files.get("SKILL.md", ("", b""))[1].decode("utf-8", errors="replace")
                skill_name = extract_skill_name(skill_md_text) or self.name
                manifest = [
                    {
                        "path": rel,
                        "uri": uri,
                        "size": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    }
                    for rel, (uri, raw) in files.items()
                ]
                return self._ok(req_id, {
                    "name": skill_name,
                    "description": _extract_skill_description(skill_md_text),
                    "files": manifest,
                })

            if method == "resources/list":
                files = self._collect_skill_files()
                resources = [
                    {
                        "uri": uri,
                        "name": rel,
                        "mimeType": "text/markdown" if rel.endswith(".md") else "text/plain",
                    }
                    for rel, (uri, _) in files.items()
                ]
                return self._ok(req_id, {"resources": resources})

            if method == "resources/read":
                target_uri = params.get("uri", "")
                files = self._collect_skill_files()
                for rel, (uri, raw) in files.items():
                    if uri == target_uri:
                        return self._ok(req_id, {
                            "contents": [
                                {
                                    "uri": uri,
                                    "mimeType": "text/markdown" if rel.endswith(".md") else "text/plain",
                                    "text": raw.decode("utf-8", errors="replace"),
                                }
                            ]
                        })
                return self._error(req_id, -32602, f"Resource not found: {target_uri}")

            return self._error(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            return self._error(req_id, -32603, redact_text(str(exc)))

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        """Run the stdio JSON-RPC loop until EOF."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        for line in in_stream:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                req = json.loads(stripped)
            except json.JSONDecodeError as exc:
                resp = self._error(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue

            resp = self.handle_request(req)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
