# Asset Pipeline contributor instructions

## Current focus (read first)

The active workstream is the M3 Factory NONPIXEL production path, decided by the user on
2026-10-27. Read docs/factory/NONPIXEL_PRODUCTION_PLAN_20261027.md and docs/factory/MOTION_JOB.md.
The goal is one general path: NONPIXEL still → explicit motion job → frames/alpha/loop →
atlas and native Godot/Phaser export → human review. Work on that path's implementation order only.

Frozen until the user explicitly reopens them in a new request:
- 32px research. (Krea2 / Pixel64 / LoRA / DoRA loader research and pixel postprocessing
  were reopened on 2026-11-07; see below.)
- Per-sample polishing of existing fox/rabbit candidates (extra alpha, loop, timing reports).
- New providers and new styles (except the single pixel-native generator comparison reopened
  on 2026-11-07). MCP tools and their input schemas are no longer frozen; see Change discipline.
Do not start frozen work because a document lists it as "remaining"; ask the user instead.

Reopened by the user on 2026-10-28 (identity variants only): read docs/factory/IDENTITY_VARIANT.md.
A selected T2I base image is edited once by an explicit reference-edit provider to change expression
or pose. This permits the variant job contract, Codex CLI reference input and an Antigravity (AGY)
Nano Banana adapter following docs/m1/ANTIGRAVITY_NANO_BANANA_PROVIDER_DESIGN_20261014.md. Keep fixed
preserve lists, one attempt, no retry/fallback, HUMAN_REQUIRED identity review and the six MCP tools.

Reopened by the user on 2026-10-30 (BGM only): BGM output class via ComfyUI YuE2, offline contract first.
Read docs/BGM.md. Instrumental by default, vocals and loop seams are listening review items; MiniMax Music
and other paid cloud nodes are not used. Real generation needs a separate request.

Reopened by the user on 2026-11-01 (general reference edits): reference-edit contracts per asset class
and general edit kinds (e.g. CLEANUP for text/watermark/artifact removal), using the existing
codex_imagegen/grok_imagine providers. Read docs/factory/IDENTITY_VARIANT.md. Same rules as identity
variants: explicit workflow id, one attempt, no retry/fallback, HUMAN_REQUIRED review, six MCP tools.

Reopened by the user on 2026-11-03 (rfxgen SFX only): an rfxgen synth option inside the SFX output class,
offline contract first. Read docs/SFX_RFXGEN.md. Render only explicit human-made .rfx files (no --generate
presets), EXPERIMENTAL explicit_only, one attempt, no retry/fallback, listening review required, six MCP
tools. Real rfxgen execution needs a separate request; no layering/mixing with other sources.

Reopened by the user on 2026-11-07 (Pixel64 only): read docs/factory/PIXEL64_PRODUCTION_PLAN_20261107.md.
Scope: the Krea2 64px generation path toward M3.5 D1, the LoRA `.magnitude` loader fix, 64px-native
postprocessing/region edits, and one pixel-native generator compared on the same Brief. 32px stays
frozen. Never blind-rename `.magnitude` to `.dora_scale` or patch weights; a new provider stays
EXPERIMENTAL explicit_only and paid cloud use needs a separate budget. One attempt per reserved run,
no retry/fallback, HUMAN_REQUIRED Aseprite review, six MCP tools. Path choice uses the measured
total time per adopted sprite, including human edit minutes recorded by the user.

Reopened by the user on 2026-11-08 (Pixel64 animation, walk only): read docs/factory/PIXEL64_ANIMATION_PLAN_20261108.md.
An approved 64px Static Master → one local MiniMax H3 R2V motion video → human frame selection → new 64px
pixelization locked to the master palette → per-frame Pixel Gate → Aseprite `walk` tag and existing Godot/Phaser
export → HUMAN_REQUIRED review. New code only: do not modify legacy `_ported` code, the existing PIXEL_ANIMATION
path or the blue-tunic direct profile, and never apply that profile to 64px characters. New registry entries stay
EXPERIMENTAL explicit_only; one attempt per reserved run, no retry/fallback, six MCP tools.
On 2026-11-08 the user also opened idle and attack on the same path (same rules; attack plays once, not looped).

Decided by the user on 2026-12-12 (Pixel64 agent edits, P3 scope): the agent makes pixel fixes (aseprite-ai-artist in
Aseprite on the user's PC) and the user only reviews by eye and approves. Read docs/factory/PIXEL64_AGENT_EDIT_DIRECTIVE_20261212.md.
Edit session copies only and record source/output hashes and gates; never overwrite pinned files or existing approval records.
Approval stays human. Keep `validate_approval` and the legacy PIXEL_ANIMATION path unchanged and the six MCP tools (no input
schema change). Never use the tool's gallery `submit` or from-scratch drawing, and do not commit its plugin config.

Reopened by the user on 2026-12-15 (MOSS-Image i2i edits): read docs/factory/MULTI_REFERENCE_EDIT.md. A local ComfyUI
MOSS-Image edit workflow (`moss_image_edit`) takes one edit source in `source.paths` plus ordered extra references in
`source.references`, up to the workflow's `max_reference_images`. asset_route and generation share one reference check
and record order, role and SHA-256. The user approved extending the `_ported` ComfyUI runner/loader for reference slots
(fill in order, remove empty slots). EXPERIMENTAL explicit_only, one attempt per reserved run, no retry/fallback,
HUMAN_REQUIRED review. CLI editors stay at one image until verified. The edit LoRA's weight license is unconfirmed:
no production use until the user confirms it.

Change discipline:
- One topic per branch/PR. Do not bundle research commits into a feature PR.
- Prefer code plus tests over new dated reports. Add a dated validation document only when
  real execution evidence must be preserved, and link it from docs/factory/README.md, not README.md.
- Keep README.md a usage guide; keep CHANGELOG entries to a few lines.
- User decision (2026-12-15): MCP tools and their input schemas may change when the work needs it.
  This supersedes "six MCP tools" and "no input schema change" in the scopes below. Prefer an optional,
  backward-compatible argument over a new tool, and a new tool over changing an existing argument.
  In the same PR, update integrations/mcp/tests/fixtures/tool_schemas.json, the tool-set tests and the
  plugin references that list the tools. A change never weakens review gates, explicit workflow choice,
  one attempt per reserved run or path restrictions. Hosts see it only after a runtime redeploy, which
  still needs the user's approval.
- Production/operational generation needs a separately authorized budget in the current request.
- User decision (2026-10-29): verification of the authorized pipeline has no fixed generation
  budget/count cap. Do not request approval again solely for additional verification trials.
  Keep each run explicit, individually reserved and logged; never reuse a spent authorization
  or hide retries/fallback. Failed gates still block downstream execution: diagnose/correct
  the failure before a distinct, justified validation run. This does not reopen frozen work
  or authorize production use, human art approval, deployment or live MCP replacement.
- Keep new run outputs, images, videos and zip evidence out of git (workspace/ is ignored; never
  force-add). Commit only small JSON/Markdown summaries with hashes. tests/unit/test_repository_size_guard.py
  rejects new tracked files over 1 MB and new tracked workspace paths.
- Exception (user decision 2026-11-11): docs/samples/ holds small README sample images built by
  scripts/build_readme_samples.py from human-approved or user-accepted results only, each listed with
  its source hash in docs/samples/samples.json. Never add an unreviewed candidate there.

## Baseline rules

Read docs/bootstrap_directive.md and docs/migration_inventory.json before pipeline changes.
The legacy pixel-pipeline is read-only migration source; do not rename, delete, or refactor it.
Keep Python CLI primary, workflows in config/workflows, and all run artifacts outside source modules.
Do not rewrite verified algorithms or add GUI, web UI, MCP, DB, model research, or cloud deployment.
Never advance past a failed gate. Verify external tools with real executions before reporting PASS.
Preserve intermediates, source hashes, generation parameters, QA reports, and explicit review states.
Generated images/animations remain candidates until required Aseprite review.
Safe operations must not redesign identity, clothing, equipment, or silhouette semantics.
The verified direct profile requires explicit blue-tunic/white-background compatibility; never infer it.
Run `.venv/Scripts/python -m pip install -e ".[dev,motion,mcp]"`, `.venv/Scripts/python -m pytest`, and `assetpipe --help`.
(`mcp` is required because pytest collects integrations/mcp/tests.)
The v0.1 bootstrap stopped at ASSET_PIPELINE_V0_1_BOOTSTRAP_PASS. New features require a separate user request.

## Historical milestone scopes

The sections below record earlier authorizations. Their rules still apply to the code they
introduced; their "stop" points describe those milestones, not the current focus above.

The user-authorized Plugin M0 milestone permits a local thin MCP adapter under
integrations/mcp and instructions/reference packaging under plugin. Read
docs/plugin/M0_DIRECTIVE.md for this milestone. Keep production algorithms in
assetpipe, expose exactly six high-level tools, restrict model paths to configured
roots, and preserve all QA/review gates. No public plugin publishing or cloud service.
Do not claim Plugin Creator validation passed unless the official creator actually ran.

The user-authorized M1 milestone permits NONPIXEL_IMAGE multi-provider generation (comfyui, codex_cli,
grok_cli) under src/assetpipe/providers. Read docs/m1/M1_DIRECTIVE.md and docs/m1/PROVIDERS.md. Pixel/SFX paths and
the six MCP tool contracts stay unchanged. CLI providers stay EXPERIMENTAL and explicit_only until
scripts/provider_e2e.py has recorded real-generation evidence; the registry loader rejects ACTIVE without it.
Never add API-key bypasses, implicit provider fallback, automatic retries, or fabricated images. Report a missing or
unauthenticated CLI as BLOCKED/UNAVAILABLE and do not declare M1 complete without real E2E evidence.

The user-authorized M2 milestone permits shared NONPIXEL_IMAGE Style Intelligence under
config/styles and assetpipe.styles. Read docs/m2/STYLE_INTELLIGENCE.md. Preserve Visual SOT
locks, explicit model choices, all QA gates and six MCP tools. Never fabricate style approval,
quality scores or evidence; M2 tests cannot replace provider real-generation E2E.

The user-authorized M2.6 milestone permits offline prompt mining, candidate recipes and source analysis. Read docs/style/PROMPT_MINING_METHOD.md and RECIPE_VALIDATION.md. Submit zero generations in this milestone; M2.5 real image and full pipeline validation follows with a separately authorized budget. Preserve production defaults, six MCP contracts, legacy pixel baseline and all review gates.

The user-authorized M2.5 resumption permits existing-candidate static revalidation and a resumable local style lab. Separate historical equivalence from current approved-master E2E. Never synthesize human Aseprite review; stop at REVIEW_REQUIRED until actual approval. The initial 12-sample PIXEL_STATIC/NONPIXEL_IMAGE cohort executes independently through its own model/workflow preflight and output-specific QA, with persistent pre-reserved budget and no retries or fallback. Only PIXEL_ANIMATION E2E requires a currently approved compatible Static Master. Preserve explicit legacy art rejection and never promote the legacy fixture. Read docs/style/M25_BLOCKER.md.

The user-authorized M2.7 subject-first Visual Hierarchy change is NONPIXEL_IMAGE
offline Gate A only. Read docs/style/M27_SUBJECT_FIRST.md. Integrate explicit
subject integrity and art direction through the existing PromptSpec compiler,
M2 styles and M2.6 mining path. Preserve canon, camera, counts, style fingerprints,
all QA/review gates and six MCP contracts. Generate zero images; Gate B needs a
separate request budget. Stop at OFFLINE_CONTRACT_PASS / GENERATION_NOT_RUN.
