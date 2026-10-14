# agentic-ctl-base

Zero-dependency Python foundation for agent-first command-line utilities (`*ctl`), implementing the [Agentic CTL Manifest](https://github.com/pikerr/agentic-ctl-manifest).

## Features

- **POSIX Exit Codes**: Standardized 14-code matrix (0 to 13, plus 130 for SIGINT/cancelled) mapping clean failure reasons.
- **Zero-Noise Streams**: Strict stdout/stderr separation. Stdout carries pure structured JSON payload for agents and pipes; stderr carries human diagnostics and hints.
- **Field Projection (`--fields`)**: Dot-notation CLI-GraphQL projection (`host.ip,metrics.cpu`) with envelope preservation (`items`, `total`, `traceId`) and prototype pollution safety.
- **Secret Redaction**: Deterministic recursive redaction of credentials in JSON payloads and streaming regex sanitization for diagnostic stderr.
- **Skill Distribution**: Runtime self-documentation via `skill show` and `skill install` with automated environment discovery (`~/.gemini`, `~/.claude`, `~/.agents`) and daily non-intrusive `skillHint`.
- **Declarative CLI**: Zero-dependency `@cli.command` registry compiling to standard command parsers and structured `Command Schema`.
