# Pixel pipeline contract

Static: candidate → analyzer → binary-alpha-only automatic refinement → Pixel Gate
→ explicit Resolution Gate review → Aseprite → export. Failed gates lock export.

Pixel64 animation: approved 64px Static Master → one local MiniMax H3 R2V video → human frame
selection → 64px pixelization locked to the master palette → per-frame Pixel Gate → Aseprite
tag and Godot/Phaser export → human approval. CLI only (`pixel64-motion-*`).

Do not automatically reconstruct body parts, recreate poses, or invoke Pixel Art Fixer.
Exports still require final Aseprite/identity review. Preserve status and report
missing approval inputs instead of fabricating them.
# Static approval provenance

Pixel candidates must pass the production gates before approval. After reviewed
static export and explicit Aseprite review, use the core `approve-static` CLI with
reviewer and reason. Failed or pending-review runs cannot be approved.
Status/hash-only legacy records are rejected. No automatic approval or failure
bypass is allowed.
