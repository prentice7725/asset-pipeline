# Asset Pipeline — agent instructions

This repository makes game asset candidates (images, 64px pixel sprites and animations, sound effects,
music, 3D models) that a person then adopts or rejects. Production must not be held up by process. If a gate,
state or approval step stops work without protecting one of the three safeguards below, say so and
propose removing it instead of working around it.

## Three safeguards

1. **No silent fallback.** A run uses the workflow and provider that were chosen, explicitly or by the
   router's recorded decision. If that one is unavailable, report it; never switch provider or model quietly.
2. **No hidden retry.** One attempt per reserved run. Another attempt is a new, logged run.
3. **Hashes in and out.** Every run records its inputs (sources, references, workflow, parameters) and
   outputs with SHA-256.

Results are candidates until the user adopts or rejects them (`assetpipe adopt|reject FILE`, one ledger for
every output). Checks are reported, not used to hide candidates. Adoption is the user's: never write an
approval or adoption record for them, and never report a failed check as passed.

## What exists

| Output | Path | Document |
| --- | --- | --- |
| NONPIXEL_IMAGE | Text to image (ComfyUI, Codex CLI, Grok CLI, paid Gemini API), reference edits, MOSS-Image multi-reference edits | [IDENTITY_VARIANT](docs/factory/IDENTITY_VARIANT.md), [MULTI_REFERENCE_EDIT](docs/factory/MULTI_REFERENCE_EDIT.md) |
| PIXEL_STATIC | Krea2 64px, postprocessing, agent edits in Aseprite | [PIXEL64_PRODUCTION](docs/factory/PIXEL64_PRODUCTION.md), [PIXEL64_AGENT_EDIT](docs/factory/PIXEL64_AGENT_EDIT.md) |
| PIXEL_ANIMATION | Pixel64 walk, idle, attack from one motion video (`pixel64-motion-*` CLI) | [PIXEL64_ANIMATION](docs/factory/PIXEL64_ANIMATION.md) |
| NONPIXEL_ANIMATION | One character image to idle, walk, run, attack, hit or downed in 192px cells, through one local motion video | [NONPIXEL_ANIMATION](docs/NONPIXEL_ANIMATION.md) |
| SFX | Stable Audio, rfxgen | [SFX](docs/SFX.md), [SFX_RFXGEN](docs/SFX_RFXGEN.md) |
| BGM | YuE2, ACE Music | [BGM](docs/BGM.md) |
| MODEL_3D | Multi-view images to a light GLB (Pixal3D in ComfyUI, reduced in Blender); optional experimental skeleton (`model-3d-rig`), no animation | [MODEL_3D](docs/MODEL_3D.md) |

Not built: 32px pixel art. Do not revive the archived nonpixel motion code. Animation draws frames from a motion video, because frames
an agent draws one by one do not move naturally; do not propose replacing that.

Facts to keep in mind:
- The MOSS-Image edit LoRA's weight license is unconfirmed. No production use until the user confirms it.
- New providers and workflows start as EXPERIMENTAL `explicit_only`. The registry refuses ACTIVE for a
  CLI provider without real-generation evidence.
- Agent pixel edits work on edit-session copies and never overwrite pinned files or existing records.
  Do not use the Aseprite plugin's gallery `submit` and do not commit its plugin config.

## Spending and outside actions

- Local generation (ComfyUI, signed-in CLIs) needs no extra approval. Paid per-call cloud APIs need the
  user's OK before spending.
- The shared MCP runtime (`workspace/mcp_runtime`) is redeployed only with the user's approval. Hosts
  see code changes only after that.

## Code

- `assetpipe` (Python CLI) is the main interface. `integrations/mcp` is a thin adapter over
  `assetpipe.api`. Workflows live in `config/workflows`, their registry in `config/workflow_registry.yaml`.
- `src/assetpipe/_ported/` is ordinary code: change it when needed, with tests.
- MCP tools and input schemas may change. Prefer an optional argument over a new tool, and a new tool
  over changing an existing argument. In the same PR, update
  `integrations/mcp/tests/fixtures/tool_schemas.json`, the tool-set tests and the plugin references.
- Setup and checks (`mcp` is needed because pytest collects `integrations/mcp/tests`):

  ```
  .venv/Scripts/python -m pip install -e ".[dev,mcp]"
  .venv/Scripts/python -m pytest
  assetpipe --help
  ```

## Repository

- One topic per branch and PR.
- Prefer code and tests over reports. Do not add dated reports. Evidence that code or configuration
  reads goes in `docs/evidence/`. Older reports and experiments are in the git tag
  `archive/pre-cleanup-20261220`.
- Run outputs stay out of git: `workspace/` is ignored, never force-add it.
  `tests/unit/test_repository_size_guard.py` rejects tracked files over 1 MB and any tracked `workspace/` path.
- `docs/samples/` holds only human-approved or user-accepted results, built by
  `scripts/build_readme_samples.py` and listed with their source hash in `docs/samples/samples.json`.
- Keep README.md a usage guide and CHANGELOG entries to a few lines.

## Where to read

[README](README.md) for use, [docs/USAGE.md](docs/USAGE.md) for every command,
[docs/factory/README.md](docs/factory/README.md) for the production paths,
[MCP tool contract](docs/plugin/MCP_TOOL_CONTRACT.md) for the host tools.
