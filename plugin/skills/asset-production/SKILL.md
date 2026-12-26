---
name: asset-production
description: Create game visual and audio assets through the connected Asset Pipeline MCP tools using prompts, approved references, or project design sources. Use for Asset Pipeline production requests; requires its local MCP connection.
---

Read [production instructions](../../instructions/PRODUCTION.md) before production.
Use the Asset Pipeline MCP tools for high-level operations; the
installed `assetpipe` engine owns routing, deterministic compilation, execution,
QA, manifests, and review gates.

For a `NONPIXEL_IMAGE` request, follow the shared agent-led art direction,
model-aware PromptSpec authoring, independent semantic review, bounded correction,
and post-generation visual review in
[Agent Prompt Production](../../references/AGENT_PROMPT_WORKFLOW.md). Codex and
Claude use this same contract. Do not wait for human prompt approval during normal
production. Keep explicit human approval for Golden Assets and changes to final
project canon.

- For source extraction, consult [Asset Brief](../../references/ASSET_BRIEF_SCHEMA.md).
- To choose an output, consult [output classes](../../references/OUTPUT_CLASSES.md).
- For user-selected workflows, consult [routing rules](../../references/ROUTING_RULES.md)
  and [workflow status rules](../../references/WORKFLOW_STATUS_RULES.md).
- For pixel checks and adoption, consult [pixel contract](../../references/PIXEL_PIPELINE_CONTRACT.md).
- For visual style selection, read [Style Intelligence](../../references/STYLE_INTELLIGENCE.md).
  Preserve project Visual SOT locks, canonical traits, and explicit model choices.
- For offline recipe research and validation handoff, read [Style Routing](../../references/STYLE_ROUTING.md).

Pixel, NONPIXEL_ANIMATION, SFX, BGM, MODEL_3D and existing output-class gates keep their current
production contracts. Never substitute arbitrary shell execution, image editing,
or experimental recovery for the configured production path. When the local MCP
connection or required deterministic compiler is unavailable, report it and stop
before generation.

When project owners request **NONPIXEL_IMAGE** style selection, first read
[Agent Recipe Selection Guide v1](../../references/AGENT_RECIPE_SELECTION_GUIDE_v1.md)
and the workspace's `config/styles/style_menu_v1.yaml`. Read project ACTIVE/SOT;
select one of the 24 independent STYLE-101..124 styles via `art_style`.
Families are navigation only. STYLE-117 requires an explicit purpose policy.
Use the configured primary model, recipe and model-specific compiler/workflow;
retain known limitations, original images and all QA/human-review gates.
Runner-up is reference information, never automatic fallback or retry.
Menu selection does not authorize generation spend or imply Golden approval.

CAND IDs, legacy STYLE-001..012, `config/style_menu/candidates_v0.yaml` and
`nonpixel_prompt_research_v0.yaml` are research/history, not the production entrypoint.
Read them only when historical evidence or a separately authorized study is needed.
The operational nonpixel menu does not authorize pixel experiments or change
PIXEL/SFX routes. Project SOT identity and output contracts remain authoritative.

Project adaptations must include the registered `project_id`; set
`project_contract_required: true` when common-catalog fallback is prohibited.
The isekai examiner portrait binding is `project_id: isekai_examiner`,
`asset_type: character_portrait`; the project also registers
`environment_background_layer`. A request_text-only `asset_build_brief` returns
`asset_type: character` unless you pass `asset_type`, and this project does not register `character`: send the full Brief as
`prepared_brief`. Use the portrait subject class at `prompt_spec.subject_integrity`
and source-defined visible parts, not a full-character framing lock. Do not mix
the unchanged common structured STYLE-104 contract with project free-text style.
See [project portrait handoff](../../references/PROJECT_PORTRAIT_HANDOFF.md).
Krea2 native alpha, native negatives and arbitrary delivery dimensions stay unsupported;
the portrait's local mask delivery applies only with `project_contract_required: true`.
Never remove project requirements to route.

For a user asking how to design a project's own reference, model choice or style,
read [Style Intelligence](../../references/STYLE_INTELLIGENCE.md)
and the live model/workflow/style registries. The handbook is pipeline-side usage
knowledge, **not** a mandatory project reference-document schema. Project visual
SOT controls art identity and style choice; keep the existing Asset Brief/PromptSpec
as the tool interchange contract. Distinguish capability, comparative evidence and
human-approved Golden styles; never invent performance preferences.

Before recommending model, style, LoRA or workflow to a project, consult
[Style Routing](../../references/STYLE_ROUTING.md)
and run `assetpipe knowledge --model-id <model_variant>` or
`assetpipe knowledge --style-id <style_id>` if the local CLI is available.
The command reads checked-in registry and report metadata only; output
`art_quality=UNKNOWN` is **not** a score to optimize. Historical technical QA
or model-author marketing claims cannot be presented as comparative visual proof.
If knowledge validation fails, report the contradiction without silently choosing
another model. This query is optional metadata inspection and never overrides
project visual SOT, existing MCP tool schemas or runtime routing.

Research caution (2026-10-04): [Style Routing](../../references/STYLE_ROUTING.md)
records that the handbook remains INVENTORY_ONLY and model-specific art quality
is NOT established. The [benchmark protocol notes](../../references/STYLE_ROUTING.md)
is a proposal, not authorization to generate. Model/recipe recommendation requires
actual comparable outputs and reviewed evidence; never infer superiority from tags,
workflow ACTIVE status, partial smoke QA or offline-compiled prompts.
