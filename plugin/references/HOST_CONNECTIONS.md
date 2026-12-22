# Host connections (Codex, Claude Code, Gemini CLI, hf-game-studio)

How a local AI host reaches the same stdio server. This page is a set of examples
to check against the host you actually run; it does not register anything, and nothing here
grants generation, approval or game-write permission. Registering a server and being allowed
to write are separate decisions.

Checked against the vendors' pages on 2026-12-12. Option names change between releases:
confirm them in the linked page for your installed version before copying a sample.

## What every host uses

- One absolute executable and a separate argument array. Do not rely on the working folder,
  a shell string or whatever happens to be on `PATH`:
  `<python> -m integrations.mcp.server --config <adapter.yaml>` (or the approved pinned
  launcher from [Local host setup](LOCAL_HOST_SETUP.md)).
- An explicit `--config`. The YAML names `core_root`, `source_roots` and `output_root`.
- A read-only profile exposes only the four read tools: `asset_capabilities`,
  `asset_build_brief`, `asset_route`, `asset_inspect_run`. `asset_generate` and `asset_reprocess` start work and
  belong only in a profile the user chose for that.
- Web chat and cloud runtimes cannot be assumed to reach a stdio server or files on the
  user's PC.

## Samples

Codex ([MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)), `~/.codex/config.toml`
or a trusted project's `.codex/config.toml`:

```toml
[mcp_servers.asset_pipeline]
command = "C:/path/to/python.exe"
args = ["-m", "integrations.mcp.server", "--config", "C:/path/to/adapter.yaml"]
cwd = "C:/path/to/asset-pipeline"
enabled_tools = ["asset_capabilities", "asset_build_brief", "asset_route", "asset_inspect_run"]
```

Check in the app and in the CLI separately which entry is actually launched; a plugin-provided
server and a manual entry can both exist.

Claude Code ([MCP scopes](https://code.claude.com/docs/en/mcp#installation-scopes)), local
scope for a personal trial (stored in `~/.claude.json` for that project):

```text
claude mcp add --scope local asset_pipeline -- C:/path/to/python.exe -m integrations.mcp.server --config C:/path/to/adapter.yaml
```

A team-shared `.mcp.json` (project scope) is a separate distribution decision. Check for a
server of the same name at user scope and for an older plugin copy that registers it too.
Limit tools with the host's permission rules; the server itself always lists six.

Gemini CLI ([MCP servers](https://geminicli.com/docs/tools/mcp-server/)), `settings.json`:

```json
{
  "mcpServers": {
    "asset_pipeline": {
      "command": "C:/path/to/python.exe",
      "args": ["-m", "integrations.mcp.server", "--config", "C:/path/to/adapter.yaml"],
      "cwd": "C:/path/to/asset-pipeline",
      "includeTools": ["asset_capabilities", "asset_build_brief", "asset_route", "asset_inspect_run"],
      "trust": false
    }
  }
}
```

`excludeTools` wins over `includeTools`; stdio servers connect only in a trusted folder. A
direct Gemini API call is not the Gemini CLI and does not run MCP tools.

hf-game-studio starts the server itself from Node. In tests, point `HFGS_ASSET_MCP` at a
temporary command, and compare the path and version it found with the server the host
registered.

## Reading results

- `asset_capabilities` carries `capabilities_v1`: one row per output class, workflow,
  interface and operation. `CLI_ONLY` rows are not MCP calls. `environment: UNKNOWN` and
  `evidence` other than `REAL_VERIFIED` mean exactly that; `REAL_RUNS` means finished runs are on
  record without a validation record. A server that returns no
  `capabilities_v1` leaves the feature unconfirmed.
- `asset_route` returning `ROUTED` is not permission to generate; `BLOCKED` means zero
  generation calls.
- `asset_inspect_run` carries `result_v1`. Use `result_v1.artifacts` by role; `outputs` is
  kept for older consumers and is empty for failed and unconfirmed runs (their files are under
  `review_files`, for viewing only). `result_v1.review` is CANDIDATE until the person records
  ADOPTED or REJECTED with `assetpipe adopt|reject`; `game_ready` is true only for ADOPTED.
  Pass `wait_seconds` (up to 45) to wait for a RUNNING run instead of calling it in a loop;
  a result still RUNNING at the deadline is not a failure. Waiting never submits or retries.
- `status: FAILED` with `error_code: RUN_STATE_UNKNOWN` (`result_v1.execution: UNKNOWN`,
  `RECONCILE_ONLY`) means the run may still exist: inspect the same `run_id` again or check
  by hand. Never call `asset_generate` again for it.
- A tool error (`isError`) or malformed JSON stops the flow. Do not retry with another tool.
- Approval, Aseprite review, listening and Pixel64 animation are CLI or human
  steps. Describe the evidence and the command; do not run a shell for the user without
  asking.

## Verification status

| Check | Result |
|---|---|
| Generic stdio client: initialize, tools/list, read tools, prepared run | `integrations/mcp/tests/test_host_stdio.py` |
| Codex app / Codex CLI real connection with these samples | NOT_RUN |
| Claude Code real connection with these samples | NOT_RUN |
| Gemini CLI real connection with these samples | NOT_RUN |
| hf-game-studio with the changed server | NOT_RUN |

One passing test client does not stand for the three hosts.
