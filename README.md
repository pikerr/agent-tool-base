# agent-tool-base

Zero-dependency Python foundation for agent-first command-line tools, implementing the [Agentic Tool Manifest](https://github.com/pikerr/agentic-tool-manifest).

## Features

- **POSIX Exit Codes**: Standardized 14-code matrix (0 to 13, plus 130 for SIGINT/cancelled) mapping clean failure reasons (`ToolError`).
- **Zero-Noise Streams**: Strict stdout/stderr separation. Stdout carries pure structured JSON payload for agents and pipes; stderr carries human diagnostics and hints.
- **Diagnostic Sentry & Aliases**: Built-in support for primary `diag` command with `doctor` alias and multi-alias resolution.
- **Field Projection (`--fields`)**: Dot-notation CLI-GraphQL projection (`host.ip,metrics.cpu`) with envelope preservation (`items`, `total`, `traceId`) and prototype pollution safety.
- **Secret Redaction**: Deterministic recursive redaction of credentials in JSON payloads and streaming regex sanitization for diagnostic stderr.
- **Skill Distribution**: Runtime self-documentation via direct `skill show` and `skill install` with automated environment discovery (`~/.gemini`, `~/.claude`, `~/.agents`) and daily non-intrusive `skillHint`.
- **Declarative CLI**: Zero-dependency `@cli.command` registry compiling to standard command parsers and structured `Command Schema` (`tool schema --json`).
