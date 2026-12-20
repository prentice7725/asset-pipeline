# Evidence records

Records that code, configuration or the README sample builder reads. They keep their dated names
because the date is part of the record. Everything else from the dated reports is in the git tag
`archive/pre-cleanup-20261220`.

| Record | Read by |
| --- | --- |
| `KREA2_PIXEL64_VALIDATION_20261108.json`, `KREA2_DORA_LOADER_AB_20261107.json`, `KREA2_PIXEL64_SMOKE_20261003.md` | `config/workflow_registry.yaml` (Krea2 Pixel64 entries) |
| `PIXEL_ROOT_CAUSE_AUDIT_20261001.md`, `KREA2_PIXEL64_SMOKE_20261003.md` | `config/knowledge/experiment_evidence.yaml` |
| `PROJECT_REFERENCE_EDIT_EVIDENCE_20261030.json`, `CODEX_PROJECT_*_EVIDENCE_20261030.json` | `scripts/build_readme_samples.py` (sample hashes) |

Style evidence paths in `config/styles/*.yaml` still name `research/` and `workspace/`: those strings are
part of each style's hash, and the files are in the archive tag.
