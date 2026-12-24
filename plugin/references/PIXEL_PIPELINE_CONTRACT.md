# Pixel pipeline contract

Static: candidate → analyzer → binary-alpha-only automatic refinement → Pixel Gate (reported in
`technical_qa`) → opaque master and transparent copy as candidates. A person adopts or rejects them
with `assetpipe adopt|reject FILE --reason ...`. Resolution review, `export-static` and
`approve-static` still exist for an Aseprite master and an older-style approval record; they are not
required for adoption.

Pixel64 animation: adopted 64px master (`--master FILE`, or `--run` with an older approval record) → one
local MiniMax H3 R2V video → human frame selection → 64px pixelization locked to the master palette →
per-frame Pixel Gate → Aseprite tag and Godot/Phaser export → candidate. CLI only (`pixel64-motion-*`).
`pixel64-motion-reference --backdrop auto` puts the figure on a key colour, so gaps between the legs become
transparent. `pixel64-motion-frames` suggests one walk or idle loop; the person still selects the frames.

Do not automatically reconstruct body parts, recreate poses, or invoke Pixel Art Fixer. Report a failed
check as failed. Never write an adoption or approval record on a person's behalf.
