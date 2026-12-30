from __future__ import annotations

import argparse
import inspect
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .exit_codes import CtlError, ExitCode, ToolError, render_error
from .mcp import McpStdioServer
from .projection import project_fields
from .redaction import redact_data
from .skill import check_skill_hint, extract_skill_name, install_skill
from .streams import CapturedStreams, Streams, should_format_as_json


@dataclass
class CommandArg:
    name: str
    type_name: str = "string"
    mandatory: bool = True
    default: Any = None
    description: str = ""


@dataclass
class CommandOption:
    name: str
    short: str | None = None
    takes_value: bool = True
    mandatory: bool = False
    default: Any = None
    description: str = ""


@dataclass
class CommandMeta:
    name: str
    description: str
    handler: Callable[..., Any]
    aliases: list[str] = field(default_factory=list)
    mutates: bool = False
    local: bool = True
    args: list[CommandArg] = field(default_factory=list)
    options: list[CommandOption] = field(default_factory=list)


class AgenticApp:
    """Zero-dependency declarative CLI application engine for agentic tools."""

    def __init__(
        self,
        name: str,
        version: str = "0.1.0",
        description: str = "",
        skill_content: str | None = None,
        streams: Streams | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.description = description
        self.skill_content = skill_content
        self.skill_dir: Path | None = None
        self.streams = streams or Streams()
        self.commands: dict[str, CommandMeta] = {}

    def command(
        self,
        name: str | None = None,
        aliases: list[str] | None = None,
        description: str = "",
        mutates: bool = False,
        local: bool = True,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator to register a CLI subcommand."""

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            cmd_name = name or func.__name__.replace("_", "-")
            doc = description or (func.__doc__ or "").strip().split("\n")[0]

            # Inspect parameters to build schema
            sig = inspect.signature(func)
            args: list[CommandArg] = []
            options: list[CommandOption] = []

            for param_name, param in sig.parameters.items():
                if param_name in ("ctx", "self", "fields", "as_json"):
                    continue

                is_optional = param.default is not inspect.Parameter.empty
                type_name = "string"
                if param.annotation is int or param.default.__class__ is int:
                    type_name = "integer"
                elif param.annotation is bool or param.default.__class__ is bool:
                    type_name = "boolean"

                if type_name == "boolean" and is_optional:
                    options.append(
                        CommandOption(
                            name=f"--{param_name.replace('_', '-')}",
                            takes_value=False,
                            mandatory=False,
                            default=param.default,
                        )
                    )
                else:
                    args.append(
                        CommandArg(
                            name=param_name,
                            type_name=type_name,
                            mandatory=not is_optional,
                            default=None if not is_optional else param.default,
                        )
                    )

            meta = CommandMeta(
                name=cmd_name,
                description=doc,
                handler=func,
                aliases=aliases or [],
                mutates=mutates,
                local=local,
                args=args,
                options=options,
            )
            self.commands[cmd_name] = meta
            return func

        return decorator

    def _resolve_command(self, name: str | None) -> CommandMeta | None:
        """Resolve a command name or alias to its CommandMeta."""
        if not name:
            return None
        if name in self.commands:
            return self.commands[name]
        for meta in self.commands.values():
            if name in meta.aliases:
                return meta
        return None

    def build_schema(self) -> dict[str, Any]:
        """Generate structured Command Schema for LLM introspection."""
        cmds_schema: list[dict[str, Any]] = []
        for cmd in self.commands.values():
            cmds_schema.append({
                "name": cmd.name,
                "aliases": cmd.aliases,
                "description": cmd.description,
                "mutates": cmd.mutates,
                "local": cmd.local,
                "arguments": [
                    {
                        "name": a.name,
                        "type": a.type_name,
                        "mandatory": a.mandatory,
                        "default": a.default,
                    }
                    for a in cmd.args
                ],
                "options": [
                    {
                        "name": o.name,
                        "takesValue": o.takes_value,
                        "mandatory": o.mandatory,
                        "default": o.default,
                        "description": o.description,
                    }
                    for o in cmd.options
                ],
            })

        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "commands": cmds_schema,
        }

    def _setup_parser(self) -> argparse.ArgumentParser:
        common_parser = argparse.ArgumentParser(add_help=False)
        common_parser.add_argument("--json", action="store_true", help="Force JSON output on stdout")
        common_parser.add_argument("--fields", type=str, default=None, help="Project specific fields (dot-notation)")
        common_parser.add_argument("-q", "--quiet", action="store_true", help="Suppress diagnostic output on stderr")

        parser = argparse.ArgumentParser(
            prog=self.name,
            description=self.description,
            parents=[common_parser],
            add_help=True,
        )
        parser.add_argument("--version", action="version", version=f"{self.name} {self.version}")

        subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

        # Built-in 'schema' command
        schema_parser = subparsers.add_parser(
            "schema",
            parents=[common_parser],
            help="Output machine-readable command schema",
        )

        # Built-in 'skill' command if skill_content is provided
        if self.skill_content:
            skill_parser = subparsers.add_parser(
                "skill",
                parents=[common_parser],
                help="Manage agent skill documentation",
            )
            skill_sub = skill_parser.add_subparsers(dest="skill_action")

            show_parser = skill_sub.add_parser(
                "show",
                parents=[common_parser],
                help="Print SKILL.md content",
            )

            install_parser = skill_sub.add_parser(
                "install",
                parents=[common_parser],
                help="Install SKILL.md into agent skill directories",
            )
            install_parser.add_argument("--dir", type=Path, default=None, help="Custom installation target directory")
            install_parser.add_argument(
                "--link",
                action="store_true",
                default=False,
                help="Symlink to embedded skill directory (auto-updates on upgrade)",
            )
            install_parser.add_argument(
                "--target",
                choices=["gemini", "claude", "agents", "all"],
                default="all",
                help="Target agent environments",
            )

        # Built-in 'mcp' command
        mcp_parser = subparsers.add_parser(
            "mcp",
            parents=[common_parser],
            help="Run thin stdio MCP server (with SEP-2640 skills)",
        )
        mcp_sub = mcp_parser.add_subparsers(dest="mcp_action")
        mcp_sub.add_parser("serve", parents=[common_parser], help="Start stdio MCP server")

        # Register user commands
        for cmd_name, meta in self.commands.items():
            cmd_parser = subparsers.add_parser(
                cmd_name,
                aliases=meta.aliases,
                parents=[common_parser],
                help=meta.description,
            )
            for arg in meta.args:
                if arg.mandatory:
                    cmd_parser.add_argument(arg.name, type=str, help=arg.description)
                else:
                    cmd_parser.add_argument(
                        f"--{arg.name.replace('_', '-')}",
                        type=str,
                        default=arg.default,
                        help=arg.description,
                    )
            for opt in meta.options:
                if not opt.takes_value:
                    cmd_parser.add_argument(
                        opt.name,
                        action="store_true",
                        default=opt.default or False,
                        help=opt.description,
                    )

        return parser

    def run(self, argv: list[str] | None = None) -> int:
        """Execute the CLI application, returning the exit code."""
        args_list = sys.argv[1:] if argv is None else argv
        parser = self._setup_parser()

        if not args_list:
            parser.print_help(sys.stderr)
            return ExitCode.OK

        try:
            parsed = parser.parse_args(args_list)
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else ExitCode.GENERAL_ERROR

        subcmd = parsed.subcommand
        force_json = getattr(parsed, "json", False)
        fields_arg = getattr(parsed, "fields", None)

        # Passive skill hint on stderr
        if self.skill_content and subcmd not in ("skill", "schema"):
            hint = check_skill_hint(self.name, self.name, self.version)
            if hint and not getattr(parsed, "quiet", False):
                self.streams.diagnostic(hint)

        try:
            # Handle built-in schema
            if subcmd == "schema":
                schema_data = self.build_schema()
                self.streams.json_output(schema_data)
                return ExitCode.OK

            # Handle built-in skill
            if subcmd == "skill":
                action = getattr(parsed, "skill_action", None) or "show"
                if action == "show":
                    if force_json or getattr(parsed, "json", False):
                        self.streams.json_output({
                            "name": extract_skill_name(self.skill_content or "") or self.name,
                            "content": self.skill_content,
                        })
                    else:
                        self.streams.data(self.skill_content or "")
                    return ExitCode.OK
                if action == "install":
                    targets = (
                        None
                        if getattr(parsed, "target", "all") == "all"
                        else [getattr(parsed, "target", "all")]
                    )
                    custom_dir = getattr(parsed, "dir", None)
                    use_link = bool(getattr(parsed, "link", False))
                    written = install_skill(
                        app_name=self.name,
                        version=self.version,
                        skill_content=self.skill_content or "",
                        targets=targets,
                        custom_dir=custom_dir,
                        skill_dir=self.skill_dir,
                        link=use_link,
                    )
                    written_str = [str(p) for p in written]
                    if should_format_as_json(force_json):
                        self.streams.json_output({
                            "name": self.name,
                            "version": self.version,
                            "installed": written_str,
                        })
                    else:
                        self.streams.diagnostic(
                            f"{self.name} v{self.version} skill installed to: {', '.join(written_str)}"
                        )
                    return ExitCode.OK

            # Handle built-in mcp
            if subcmd == "mcp":
                action = getattr(parsed, "mcp_action", None) or "serve"
                if action == "serve":
                    def _exec_tool(cmd_name: str, arguments: dict[str, Any]) -> Any:
                        cmd_meta = self._resolve_command(cmd_name)
                        if cmd_meta is None:
                            raise ToolError(ExitCode.NOT_FOUND, f"Unknown command: {cmd_name}")
                        return cmd_meta.handler(**arguments)

                    server = McpStdioServer(
                        name=self.name,
                        version=self.version,
                        schema=self.build_schema(),
                        tool_executor=_exec_tool,
                        skill_content=self.skill_content,
                        skill_dir=self.skill_dir,
                    )
                    server.serve()
                    return ExitCode.OK

            # Handle user commands
            meta = self._resolve_command(subcmd)
            if meta is None:
                parser.print_help(sys.stderr)
                return ExitCode.VALIDATION_ERROR

            # Build handler kwargs
            handler_kwargs: dict[str, Any] = {}
            for arg in meta.args:
                if hasattr(parsed, arg.name):
                    handler_kwargs[arg.name] = getattr(parsed, arg.name)
            for opt in meta.options:
                opt_key = opt.name.lstrip("-").replace("-", "_")
                if hasattr(parsed, opt_key):
                    handler_kwargs[opt_key] = getattr(parsed, opt_key)

            # Invoke command handler
            result = meta.handler(**handler_kwargs)

            # Apply field projection if requested
            if fields_arg and result is not None:
                result = project_fields(result, fields_arg)

            # Format output
            if result is not None:
                if should_format_as_json(force_json):
                    self.streams.json_output(result)
                else:
                    if isinstance(result, (dict, list)):
                        self.streams.json_output(result)
                    else:
                        self.streams.data(str(result))

            return ExitCode.OK

        except (ToolError, CtlError) as err:
            self.streams.diagnostic(render_error(err, as_json=should_format_as_json(force_json)))
            return err.exit_code
        except Exception as exc:
            self.streams.diagnostic(render_error(exc, as_json=should_format_as_json(force_json)))
            return ExitCode.GENERAL_ERROR


def introspect_parser(
    parser: argparse.ArgumentParser,
    app_name: str,
    app_alias: str | None = None,
    version: str = "0.1.0",
    description: str = "",
    projection_map: dict[str, list[str]] | None = None,
    mutating_actions: set[str] | None = None,
    local_roots: set[str] | None = None,
    global_options: list[dict[str, Any]] | None = None,
    ignored_aliases: set[str] | None = None,
) -> dict[str, Any]:
    """Introspect an arbitrary (potentially nested) argparse.ArgumentParser into a structured JSON schema.

    Adheres strictly to AGENTIC_TOOL_MANIFEST.md section 5.5 for AI coding agents:
    - Dot-notation projection_fields for GraphQL-style token filtering (--fields)
    - Semantic safety markers: takesValue, mandatory, mutates, local
    """
    mutating = mutating_actions or {
        "create", "update", "enable", "disable", "set", "reset", "reset-traffic",
        "revoke", "delete", "remove", "rm", "restart", "restart-all", "reboot",
        "post", "patch", "put", "apply", "isolate", "block", "unblock",
    }
    local = local_roots or {"profile", "router", "skill", "schema", "config"}
    ignored = ignored_aliases or {"user", "node", "host", "squad", "inbound", "doctor", "rm"}
    proj_map = projection_map or {}

    commands: list[dict[str, Any]] = []

    def walk(p: argparse.ArgumentParser, prefix: str = "", help_map: dict[str, str] | None = None) -> None:
        for action in p._actions:
            if action.__class__.__name__ == "_SubParsersAction":
                sub_helps = {
                    choice_act.dest: (choice_act.help or "")
                    for choice_act in getattr(action, "_choices_actions", [])
                }
                for name, sub in action.choices.items():
                    if name in ignored:
                        continue
                    cmd_path = f"{prefix} {name}".strip()
                    has_sub = any(a.__class__.__name__ == "_SubParsersAction" for a in sub._actions)
                    if not has_sub:
                        args: list[dict[str, Any]] = []
                        opts: list[dict[str, Any]] = []
                        for a in sub._actions:
                            if a.dest == "help":
                                continue
                            if a.option_strings:
                                long_name = next(
                                    (opt for opt in a.option_strings if opt.startswith("--")),
                                    a.option_strings[-1],
                                )
                                short_name = next(
                                    (opt for opt in a.option_strings if not opt.startswith("--")),
                                    None,
                                )
                                takes_val = not (
                                    a.__class__.__name__ in ("_StoreTrueAction", "_StoreFalseAction", "_StoreConstAction")
                                    or a.nargs == 0
                                )
                                opts.append({
                                    "name": long_name,
                                    "short": short_name,
                                    "takesValue": takes_val,
                                    "mandatory": getattr(a, "required", False),
                                    "default": (
                                        a.default
                                        if a.default is not None and not str(a.default).startswith("==SUPPRESS==")
                                        else None
                                    ),
                                    "description": a.help or "",
                                })
                            else:
                                args.append({
                                    "name": a.dest,
                                    "type": "string",
                                    "mandatory": getattr(a, "required", True),
                                    "description": a.help or "",
                                })
                        last_part = cmd_path.split()[-1]
                        first_part = cmd_path.split()[0]
                        desc = sub_helps.get(name) or getattr(sub, "description", "") or ""
                        cmd_info: dict[str, Any] = {
                            "name": cmd_path,
                            "description": desc,
                            "mutates": last_part in mutating,
                            "local": first_part in local,
                            "arguments": args,
                            "options": opts,
                        }
                        if cmd_path in proj_map:
                            cmd_info["projection_fields"] = proj_map[cmd_path]
                        commands.append(cmd_info)
                    walk(sub, cmd_path, sub_helps)

    walk(parser)

    res: dict[str, Any] = {
        "name": app_name,
        "version": version,
        "description": description,
        "commands": commands,
    }
    if app_alias:
        res["alias"] = app_alias
    if global_options is not None:
        res["global_options"] = global_options
    return res

