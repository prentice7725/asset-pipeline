# MCP tool contract

Six tools are advertised; tools and schemas may change when work needs it (AGENTS.md,
2026-12-15), with integrations/mcp/tests/fixtures/tool_schemas.json updated in the same PR.
Generated request schemas live under
integrations/mcp/schemas and match the server's advertised schemas. Unknown fields,
wrong types, unknown tools, and invalid briefs are rejected before execution.

| Tool | Inputs | Result |
| --- | --- | --- |
| asset_capabilities | none | Output/input classes, ACTIVE workflows, providers, actions, recovery policy, actual environment readiness, per-provider `provider_readiness` (AVAILABLE/BLOCKED/UNAVAILABLE, no paid request) and `external_cli_workflows`. |
| asset_build_brief | request_text; optional requested_output_type, asset_id, source_document_paths, reference_image, prepared_brief, workflow_id, project_id, duration_seconds, asset_type (default `character`; `background` for places), model_3d (MODEL_3D only: left_image, back_image, right_image and the settings in [MODEL_3D](../MODEL_3D.md); reference_image is the front), motion (NONPIXEL_ANIMATION only: action and the settings in [NONPIXEL_ANIMATION](../NONPIXEL_ANIMATION.md); reference_image is the character) | Validated brief, BRIEF_READY, unresolved review items; BLOCKED if output type is unknown. |
| asset_route | brief | Pipeline/workflow, reason, required capabilities, missing requirements, fallbacks; ROUTED or BLOCKED. `style_notes` lists gaps in a nonpixel brief's art direction, and for background briefs a missing light, viewpoint or foreground (advice, never a block); `reference_role: STYLE` means the images set the style only. |
| asset_generate | Exactly one of brief / brief_file; optional seed | Core CLI launch with run_id, RUNNING, manifest reference, and the route's `style_notes` and `project_style_reference`; missing requirements return BLOCKED without launch. |
| asset_reprocess | exactly one of run_id, external_image {path, asset_id, resolution, optional project_id, asset_type, max_file_kb} or rig_model {run_id or path; optional seed (0) and, with path, asset_id (file name) and project_id}; optional clean_enclosed_hair_gaps (default false) | Redoes only the local background removal of a finished NONPIXEL_IMAGE run from its kept source image, with the current model and settings, as a new run (`reprocess_of`). With the run_id of a finished BGM run, cuts a seamless loop out of its track instead. No generation; the earlier run is not changed. Refusals are tool errors with a `REPROCESS_*` or `IMPORT_*` code. With external_image it converts one opaque PNG, JPEG or WebP made elsewhere (plain white or light neutral backdrop, inside source_roots); the run keeps a copy and its SHA-256 (`imported_from`). With rig_model (EXPERIMENTAL) it adds a skeleton to a finished MODEL_3D run's GLB (`rig_of`) or to one GLB inside source_roots, as a new MODEL_3D run; the model is not changed. ComfyUI, the SkinTokens nodes, the checkpoint and Blender are checked before the run starts; refusals start with `MODEL_3D_RIG`, `COMFYUI_*` or `BLENDER_MISSING` and say what to do. `asset_capabilities.model_3d_rig` reports readiness, `asset_route` gives `skeleton_advice` for MODEL_3D briefs, and `asset_inspect_run` offers the call as `optional_next_step` on a finished MODEL_3D run. |
| asset_inspect_run | run_id; optional wait_seconds (0-45) | Read-only status, engine_status, route, workflow, manifest reference, QA summary, produced files, reviews, `error_code` and a `provider` summary for CLI-provider runs. With wait_seconds it re-reads while `result_v1.execution` is RUNNING and returns as soon as it is not, or the last reading at the deadline. |

`asset_continue_animation` was removed on 2026-12-20 together with the animation paths.

`runtime` in capabilities, generate, reprocess and inspect responses compares the revision this server runs with the
one deployed on disk. After a redeploy a server that is still open reports STALE and adds a `STALE_MCP_RUNTIME` entry to
`warnings`; it keeps working with the old code until the host session restarts. `qa[].warnings` lists alpha warnings of
a transparent delivery and `delivery_previews` its dark checkerboard previews. Neither blocks a candidate.

A project may have registered style images (`assetpipe style-reference set`, stored in `style_references.jsonl` beside the
adoption ledger). asset_route and asset_generate then draw text briefs of that `project_id` with `krea2_style_reference` and
return `project_style_reference` with status APPLIED or NOT_APPLIED and the reason. A changed or missing image is BLOCKED.

The server's instructions carry the short usage guide every connected host receives (steps, `project_id`, style images,
`style_notes`, backgrounds), so it reaches hosts without the plugin.

Responses are structuredContent objects. Details remain in manifest/file references;
logs and raw images are not embedded. REVIEW_REQUIRED retains raw engine_status.
`result_v1.review` is CANDIDATE until a person records ADOPTED or REJECTED in the adoption ledger
(`adoptions.jsonl` next to `output_root`, or `adoption_ledger` in the adapter config); `game_ready` is true
only for ADOPTED. Launch acceptance is not PASS. Malformed requests use MCP
tool errors; valid requests with missing production requirements return BLOCKED.

M1 adds fields to existing results only. CLI-provider runs
(codex_imagegen, grok_imagine) are EXPERIMENTAL and explicit_only. A run can end BLOCKED or UNAVAILABLE (provider not
signed in or not installed) in addition to FAILED and REVIEW_REQUIRED. `assetpipe-mcp` refuses to start inside a
provider CLI job (`ASSETPIPE_PROVIDER_DEPTH`) to stop recursive invocation.

Gemini API runs (`nano_banana_3`, `nano_banana_3_edit`) follow the same rules and are charged per call. Their capability
rows carry the `PAID_PER_CALL` requirement and `external_cli_workflows` lists the price per image. The run result's
`provider.cost_estimate` is an estimate for the output image only. No tool argument accepts an API key.
