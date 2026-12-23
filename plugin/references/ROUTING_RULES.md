# Routing rules

Call asset_route with the validated brief. The core router owns selection:
output class, required capabilities, matching tags, eligible status, then priority.
A compatible explicit workflow ID wins. Unsupported references/negative prompts
or output capabilities block execution. Routing never generates an image.

Return selected_pipeline, selected_workflow, reason, required_capabilities,
missing_requirements, and fallback_candidates. Do not implement a second router.

CLI providers (codex_imagegen, grok_imagine) are EXPERIMENTAL and explicit_only: they are never selected
automatically. Use one only when the user names it, by workflow ID with allow_experimental=true. They cannot honor
seed, exact resolution, transparency, or in-image text, so the router blocks briefs that need them. Native negative
prompts are unavailable there; forbidden elements go in as natural-language instructions that are not guaranteed.
Gemini API workflows (nano_banana_3 for text, nano_banana_3_edit for one edit source plus up to 13 references) follow the
same rules and are charged per call. Tell the user the price from asset_capabilities and get their OK before spending.
Never ask for the API key in chat; the user sets GEMINI_API_KEY on their own computer.
krea2_style_reference (EXPERIMENTAL, explicit_only, local) takes one or two images as style references, not as an edit
source: the prompt describes the subject. Do not use it to keep a character's identity. Use only images the user has rights to.
A project can have registered style images: keep `project_id` in the brief and leave the workflow unset, and the route applies
them (`project_style_reference`: APPLIED). Naming a workflow or style skips them (NOT_APPLIED); tell the user when that happens.
Register images only when the user picks them, with `assetpipe style-reference set <image> --project <project_id>`.
A provider failure never falls back to another provider and is never retried automatically; report the error code.
