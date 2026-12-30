# Agentic Tool Architecture Specification

Engineering standard for CLI-first tools designed to be safely operated by both humans and autonomous AI agents.

---

## 1. Core Principle: Control Asymmetry

AI agents excel at reasoning and planning but are constrained by context window size, token cost, and the risk of losing control over remote infrastructure.

- **Read Layer (Smart & Dense):** Aggregate, correlate, filter, and compress raw system state into compact, structured data before it enters the agent's context.
- **Write Layer (Thin & Safe):** Keep mutations atomic, declarative, guarded by explicit confirmation, and protected by rollback mechanisms.

---

## 2. Read Layer Contract

### 2.1. Token Density & Machine Output
- Every read command MUST support `--json` with a stable, compact schema.
- Strip terminal noise, decorative tables, empty fields, and raw hex/system dumps in machine mode.

### 2.2. Synthetic First-Step Diagnostics (`diag` / `doctor`)
- Every tool MUST implement `diag` (with `doctor` as a semantic alias).
- `diag --json` MUST complete quickly (<1s where transport allows) and return a compact health summary (<150 tokens in nominal state) covering critical subsystems.
- **Stop Condition:** If `diag` identifies an actionable issue (`actionable_fix`), the agent stops broad exploration and addresses the issue directly.

### 2.3. Entity Fusion & Source-Side Filtering
- Correlate fragmented OS/API tables into unified domain entities (e.g., `Host { ip, mac, name, interface, status }` instead of separate DHCP, ARP, and wireless tables).
- Filter at the source (`--search`, `--level`, `--fields`) before emitting output.

### 2.4. Zero-Noise Monitoring & Progressive Disclosure (L0–L3)
- **Rule of Silence (`diag -q` / `--quiet`):** Nominal state returns exit code `0` with no stdout noise (0 tokens consumed by scheduled monitors).
- **Exception-Only Reporting:** On fleet/multi-node checks, emit only failing entities (`issues: [...]`), omitting healthy units.
- **Disclosure Pyramid:**
  - `L0` (Silent Sentry): `diag -q` → exit `0` (OK), non-zero (incident).
  - `L1` (Incident Pulse): issue card + `actionable_fix`.
  - `L2` (Targeted Drill-down): narrow selector command.
  - `L3` (Forensic / Mutation): full dump or guarded write.

### 2.5. Honest Telemetry (Zero-Fabrication)
- Never substitute numeric `0` (`0.0`, `0 W`, `0°C`, `0 RPM`) for unreachable hosts, timeouts, or missing sensors.
- Unmeasured values MUST serialize as `null` in JSON and `N/A` in human output with an explicit reason.
- Fleet averages/totals MUST be computed strictly over `online` units.

### 2.6. Fleet Incident Grouping
- Deduplicate identical remediation advice across fleets by grouping on `(code, component, severity, actionable_fix)`.
- List affected targets compactly (`node-1, node-2, ... (+46 more)`) and emit `actionable_fix` once per group.

### 2.7. Two-Speed Cadence & Suppression TTL
- Classify issues by `temporal_class`:
  - `acute` — sudden outages/hardware faults (checked in `--hot` / `--fast` mode).
  - `chronic` — persistent degradation (checked in cold/default `diag`).
  - `posture` — static security/config findings (checked in cold/daily audit, never wakes hot monitors).
- Support temporary suppression with mandatory expiration: `*tool diag mute <code> --ttl <duration> --reason "<text>"`.
- **Auto-Clear:** If a muted issue returns to nominal telemetry during a subsequent check, automatically clear the suppression.

---

## 3. Write Layer Contract

Allowed mutation classes:
1. **Declarative Standard Adapters:** Translate standard formats (e.g., WireGuard `.conf`, CIDR lists) into native OS/API structures with pre-flight validation.
2. **Atomic State Toggles:** Binary, side-effect-clear primitives (`up/down`, `restart`, `enable/disable`).
3. **Safety Nets & Rollbacks:** Network/firewall mutations MUST support transactional rollback (`--confirm <duration>` / auto-revert if confirmation is not received).
4. **Raw Passthrough:** Direct low-level escape hatch (`uci`, `ubus`, `rci`, `raw`) for non-standard operations.

**Prohibited Anti-Pattern:** High-level procedural wizards with combinatorial flags that hide side effects.

---

## 4. Adaptive Policy & Scoping

- Agents MUST NOT edit config files via regex/sed. Profile and threshold management MUST be exposed via atomic CLI commands (`profile set/assign/unassign/list`).
- Effective thresholds resolve hierarchically: `Defaults → Named Profile → Subnet/Group → Model → Host → CLI flags`.
- Temporary maintenance overrides MUST require `--ttl <duration>` and auto-expire.

---

## 5. Runtime & POSIX Contract

### 5.1. Streams (`stdout` vs `stderr`)
- **`stdout`:** Pure payload data only. Never emit spinners, banners, ANSI codes, or warnings to `stdout` in machine mode.
- **`stderr`:** Diagnostics, warnings, progress, hints, and structured errors.
- **Format Auto-Detection:**
  - Interactive TTY → `pretty` (human-readable).
  - Non-TTY / pipe / `AI_AGENT=1` → `json`.
  - Explicit `--json` always overrides TTY detection (critical for agent PTYs).
- **Output Integrity:** Buffer machine output until command success (never emit truncated JSON). Enforce a safe payload size ceiling rather than silently truncating.

### 5.2. Closed Exit Code Matrix & Structured Errors

| Code | Name | Retry Policy |
| :---: | :--- | :--- |
| `0` | `ok` | — |
| `1` | `general_error` | No (bug / unexpected crash) |
| `2` | `validation_error` | No (fix arguments) |
| `3` | `configuration_error` | No (fix config) |
| `4` | `authentication_error` | No (re-authenticate) |
| `5` | `permission_error` | No |
| `6` | `not_found` | No |
| `7` | `confirmation_required` | Human-in-the-loop gate (`--yes` / `-y` required) |
| `8` | `rate_limited` | Yes, after backoff (`retryAfterMs`) |
| `9` | `timeout` | Only if idempotent; otherwise read first |
| `10` | `network_error` | Yes, exponential backoff with jitter |
| `11` | `provider_error` | Inspect details |
| `12` | `provider_unavailable` | Yes, after pause |
| `13` | `invalid_response` | Limited retry |
| `14` | `outcome_unknown` | **NEVER blind retry.** Perform idempotent read first. |
| `130` | `cancelled` | Interrupted (`SIGINT`) |

In machine mode, errors MUST be emitted to `stderr` as a single JSON object:
```json
{
  "error": {
    "code": "not_found",
    "message": "Profile 'edge' does not exist",
    "retry": { "safe": false }
  }
}
```

### 5.3. Field Projection (`--fields`)
- Support dot-notation projection (`--fields host.ip,metrics.cpu`) applied before serialization.
- Preserve top-level pagination/trace envelopes (`items`, `total`, `page`, `hasMore`, `traceId`).
- Parent-wins rule (`host,host.ip` keeps `host`).
- Reject prototype/dunder traversal (`__proto__`, `prototype`, `constructor`).

### 5.4. Tool-First Skill Distribution & Agent Onboarding
The packaged binary (embedding `skills/<tool>/`) is the Single Source of Truth for its Agent Skill. External skill package managers (e.g., `npx skills`) are not required.

1. **Cold-Start Agent Onboarding:** Each tool's `README.md` provides a single-line install prompt:
   ```text
   Read https://raw.githubusercontent.com/<org>/<repo>/main/skills/<tool>/SKILL.md and install <tool> on this machine
   ```
   The `SKILL.md` includes a concise 3–4 line `Bootstrap / Install` section (`uv tool install` → `*tool skill install` → `*tool diag --json`). After initial setup, the web URL is no longer needed.
2. **Local Registration (`*tool skill install`):** Discovers agent directories (`~/.agents/skills/<tool>/`, `~/.claude/skills/<tool>/`, `~/.gemini/config/skills/<tool>/`) and installs `SKILL.md` + `references/`:
   - `--link`: symlinks directly to the embedded package directory (auto-updates on `uv tool upgrade`).
   - Default (copy): copies files and stamps `metadata.version`.
3. **Stale Skill Hint (`skillHint`):** In copy mode, when `AI_AGENT=1` and the installed skill version lags behind the binary, emit a single-line hint to `stderr` at most once per 24h.
4. **Zero-Install Fallback (`*tool skill show`):** Prints embedded `SKILL.md` (or `{ "name", "content" }` with `--json`).
5. **Protocol-First `SKILL.md` (<70 lines):** Frontmatter (`name`, `description` with trigger phrases) → Bootstrap/Install → Auth & Profiles → Mandatory Operational Protocol (`diag --json` → `schema --json` → `--fields`) → Safety Nets (exit 7 & 14) → Progressive Disclosure `references/`. Never duplicate `--help` man-pages in `SKILL.md`.

### 5.5. Command Schema (`schema --json`) & Thin MCP Bridge (SEP-2640)
- **`*tool schema --json`:** Exports the full command tree, arguments, and flags as structured JSON with semantic markers: `takesValue`, `mandatory`, `mutates`, `local`.
- **CLI-First, MCP as Optional Second Layer:** Business logic lives strictly in the CLI core.
- **`*tool mcp serve` / `mcp install`:** A thin, auto-generated `stdio` MCP bridge provided by `agent-tool-base` that:
  1. Projects the command tree (`schema`) into MCP Tools with zero code duplication.
  2. Exposes the embedded `skills/<tool>/` directory via **SEP-2640 (`io.modelcontextprotocol/skills`)** (`skills/list`, `skills/get` with SHA-256 digests, and lazy `resources/read` over `skill://<path>/SKILL.md`).

### 5.6. Credentials & Secret Redaction
Four-tier credential cascade:
1. Environment variables (CI / containers).
2. Password managers (Secret Service / KeePassXC, Bitwarden CLI, or `credential_helper`).
3. OS Keyring (Keychain / Secret Service / Credential Manager) with isolated test mode.
4. Headless fallback: `~/.config/<tool>/credentials.json` with strict `0600` permissions and a single warning on `stderr` (never hang on GUI/D-Bus prompts).

All logs, `stderr` diagnostics, and error payloads MUST redact `password`, `token`, `secret`, `apiKey` values as `[REDACTED]`.

### 5.7. Testing & Contract Verification
- **Unit Isolation:** Inject streams (`CapturedStreams`), keyring, clock, and env so tests run instantaneously without touching real OS keychains or networks.
- **External Contract Checks:** Validate each tool through its built CLI binary for `stdout` purity, JSON error payloads on `stderr`, exit codes, `diag --json`, `schema --json`, and `skill show`.

---

## 6. Naming & Addressing Convention

### 6.1. Three-Tier Naming
- **Repository / Package:** `kebab-case` with `-tool` suffix (`keenetic-tool`, `openwrt-tool`, `miner-tool`, `spruthub-tool`, `remnawave-tool`).
- **Binary & Skill Name:** single word ending in `tool` (`keentool`, `wrttool`, `minertool`, `spruttool`, `remnatool`). Agents ALWAYS invoke the canonical binary, never shell aliases.
- **Human Shell Aliases:** optional 2-letter user aliases (`kt`, `wt`, `mt`, `st`, `rt`).

### 6.2. Host-First & Slash Sub-Scoping
```text
<tool> [<target>[/<subscope>]] <command> [subcommand] [object] [options]
```
- **Target first:** host, SSH alias, container, or `@profile` (defaults to `local` or `*_TARGET`). Never add `-tool` suffix to profile names.
- **Slash sub-scoping:** `target/subscope` separates node from internal resource (`@relay/GigabitEthernet0`, `srv1/awg0`, `10.110.1/chain2`).
- **Positional object:** primary resource identifiers are positional arguments, not wrapped in `-n/--name`.
