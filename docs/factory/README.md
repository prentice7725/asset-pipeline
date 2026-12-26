# Factory documents

Design documents for the production paths that exist today. Dated validation reports, research
notes and the removed nonpixel motion documents were archived on 2026-12-20 in the git tag
[`archive/pre-cleanup-20261220`](https://github.com/prentice7725/asset-pipeline/tree/archive/pre-cleanup-20261220/docs/factory).
Evidence records that code or configuration still reads are in [docs/evidence](../evidence/README.md).

## Production paths

| Path | Document |
| --- | --- |
| Pixel64 still (Krea2 64px, postprocess, region edits) | [PIXEL64_PRODUCTION.md](PIXEL64_PRODUCTION.md) |
| Pixel64 animation (walk, idle, attack from one motion video) | [PIXEL64_ANIMATION.md](PIXEL64_ANIMATION.md) |
| Pixel64 agent edits in Aseprite, human approval | [PIXEL64_AGENT_EDIT.md](PIXEL64_AGENT_EDIT.md) |
| Reference edits (expression, pose, cleanup, local fixes) | [IDENTITY_VARIANT.md](IDENTITY_VARIANT.md) |
| Multi-reference edits (MOSS-Image) | [MULTI_REFERENCE_EDIT.md](MULTI_REFERENCE_EDIT.md) |
| Style from one or two reference images (Krea-2 Style Reference) | [STYLE_REFERENCE.md](STYLE_REFERENCE.md) |
| Still and audio factory requests | [FACTORY_EXECUTION.md](FACTORY_EXECUTION.md) |
| SFX receipts and listening review | [M31_SFX_OFFLINE.md](M31_SFX_OFFLINE.md) |

## Engine and contracts

- [Factory architecture](FACTORY_ARCHITECTURE_V1.md), [offline contract](M30_OFFLINE_CONTRACT.md) and
  [workplan](M3_FACTORY_WORKPLAN.md).
- [Asset engine for AI hosts](asset-engine/README.md): [engine](asset-engine/engine.md),
  [host connections](asset-engine/hosts.md) and the result cases in
  [cases.json](asset-engine/cases.json).

Nonpixel motion sprites are a separate path outside the factory: [NONPIXEL_ANIMATION](../NONPIXEL_ANIMATION.md).
The archived nonpixel motion code is not revived.
