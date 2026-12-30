import argparse
import json
from pathlib import Path
from ..brief import load, make, SCHEMA
from ..registry import load_registry
from ..router import route
from ..pipelines import create
from ..manifests import write, now

def _pixel_aseprite(args, output, result):
    """Optional exact-RGBA Aseprite round trip for a Pixel64 delivery or edit output."""
    if not args.aseprite:
        return
    from .._ported.config import load_config
    from ..manifests import write_new
    from ..providers.aseprite import AsepriteProvider
    export = AsepriteProvider(load_config(args.root / 'config/pipeline.yaml')).export(
        [Path(result['output'])], output / 'aseprite', output.name)
    write_new(output / 'aseprite_roundtrip.json', export)
    result['aseprite'] = {'status': export['status'], 'master': export['master']}


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='assetpipe', description='Workflow-driven game asset production; review gates are mandatory',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=('Recommended entry points:\n'
                '  create            still image / SFX / BGM / 3D model\n'
                '  factory           plans, still/audio execution and reference edits (variant-plan, variant-run)'))
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='Repository/config root')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('adopt', 'Record that a person adopted this file (any output class)'),
                       ('reject', 'Record that a person rejected this file (any output class)')):
        decide = commands.add_parser(name, help=text)
        decide.add_argument('file', type=Path)
        decide.add_argument('--reason', required=True)
        decide.add_argument('--by', default='user', help='Who decided (default: user)')
        decide.add_argument('--run', type=Path, help='Run folder the file came from (default: nearest folder with a run record)')
        decide.add_argument('--ledger', type=Path, help='Adoption ledger (default: workspace/adoptions.jsonl)')
    adoptions = commands.add_parser('adoptions', help='List adoption decisions')
    adoptions.add_argument('--ledger', type=Path, help='Adoption ledger (default: workspace/adoptions.jsonl)')
    style_reference = commands.add_parser('style-reference', help="Register the one or two images a project's text briefs are drawn in the style of")
    style_reference_commands = style_reference.add_subparsers(dest='style_reference_command', required=True)
    for name, text in (('set', 'Pin images for a project (replaces the earlier ones)'), ('clear', 'Stop using them'), ('list', 'Show what is registered')):
        sub = style_reference_commands.add_parser(name, help=text)
        if name == 'set':
            sub.add_argument('images', type=Path, nargs='+', help='One or two PNG/JPEG/WebP files')
        if name != 'list':
            sub.add_argument('--project', required=True, help='project_id the briefs carry')
            sub.add_argument('--asset-type', help='Only for briefs of this asset_type (default: every asset type of the project)')
            sub.add_argument('--by', default='user', help='Who chose the images (default: user)')
        sub.add_argument('--book', type=Path, help='Registration file (default: workspace/style_references.jsonl)')
    audio_review = commands.add_parser('sfx-review',help='Record explicit listening observations; no generation or game approval')
    audio_review.add_argument('--run',required=True,type=Path)
    audio_review.add_argument('--review',required=True,type=Path)
    audio_review.add_argument('--listened',required=True,action='store_true')
    library = commands.add_parser('sfx-library', help='rfxgen preset library: list, register a human-made .rfx, approve from a PASS listening record')
    library_commands = library.add_subparsers(dest='library_command', required=True)
    library_commands.add_parser('list')
    library_add = library_commands.add_parser('add', help='Register a human-made .rfx as CANDIDATE (no rendering)')
    library_add.add_argument('--id', required=True)
    library_add.add_argument('--rfx', required=True, type=Path)
    library_add.add_argument('--category', required=True)
    library_add.add_argument('--description', required=True)
    library_add.add_argument('--added-by', required=True)
    library_approve = library_commands.add_parser('approve', help='Approve a CANDIDATE from a run that rendered it and has a PASS listening record')
    library_approve.add_argument('--id', required=True)
    library_approve.add_argument('--run', required=True, type=Path)
    pixel_ledger = commands.add_parser('pixel-ledger', help='Pixel64 adoption-time ledger; human review minutes are entered by the reviewer, never inferred')
    pixel_ledger_commands = pixel_ledger.add_subparsers(dest='ledger_command', required=True)
    for name in ('init', 'add', 'review', 'summary'):
        sub = pixel_ledger_commands.add_parser(name)
        sub.add_argument('--ledger', required=True, type=Path)
        if name in {'add', 'review'}:
            sub.add_argument('--id', required=True)
            sub.add_argument('--candidate', required=True, type=Path)
    ledger_add = pixel_ledger_commands.choices['add']
    ledger_add.add_argument('--path-id', required=True)
    ledger_add.add_argument('--brief', required=True)
    ledger_add.add_argument('--generation-seconds', type=float, help='Omit when not measured')
    ledger_add.add_argument('--postprocess-seconds', type=float, help='Omit when not measured')
    ledger_add.add_argument('--added-by', required=True)
    ledger_review = pixel_ledger_commands.choices['review']
    ledger_review.add_argument('--decision', required=True, choices=['ADOPTED', 'REJECTED'])
    ledger_review.add_argument('--edit-minutes', required=True, type=float, help='Your actual Aseprite minutes on this candidate')
    ledger_review.add_argument('--reviewer', required=True)
    ledger_review.add_argument('--note', default='')
    ledger_review.add_argument('--agent-edit-report', type=Path, action='append', default=[])
    agent = commands.add_parser('pixel-agent-edit', help='Pixel64 불투명 마스터 복사본 편집')
    stages = agent.add_subparsers(dest='stage', required=True)
    begin = stages.add_parser('begin')
    begin.add_argument('--run', type=Path, required=True)
    begin.add_argument('--from-report', type=Path)
    begin.add_argument('--palette-file', type=Path)
    for field in ('reason', 'created-by', 'editor', 'editor-version'):
        begin.add_argument('--' + field, required=True)
    for field in ('allowed-rect', 'protected'):
        begin.add_argument('--' + field, action='append', default=[], metavar='X0,Y0,X1,Y1',
                           type=lambda value: list(map(int, value.split(','))))
    finish = stages.add_parser('finish')
    finish.add_argument('--session', type=Path, required=True)
    finish.add_argument('--edited', type=Path, required=True)
    finish.add_argument('--aseprite', action='store_true')
    pixel_transparent = commands.add_parser('pixel-transparent', help='Pixel64 binary-alpha delivery copy; enclosed background is cleared only at explicit --hole seeds')
    pixel_transparent.add_argument('--input', required=True, type=Path, help='Opaque generated candidate (left unchanged)')
    pixel_transparent.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    pixel_transparent.add_argument('--created-by', required=True)
    pixel_transparent.add_argument('--hole', action='append', default=[], metavar='X,Y', help='Seed inside an enclosed background region to clear')
    pixel_transparent.add_argument('--background', default='255,255,255', metavar='R,G,B')
    pixel_transparent.add_argument('--tolerance', type=float, default=10.0)
    pixel_transparent.add_argument('--aseprite', action='store_true', help='Also build an Aseprite master and require an exact RGBA round trip')
    motion_reference = commands.add_parser('pixel64-motion-reference', help='Pixel64 animation: nearest 12x reference image of an approved static master')
    motion_reference_master = motion_reference.add_mutually_exclusive_group(required=True)
    motion_reference_master.add_argument('--run', type=Path, help='approval_record.json이 있는 run 또는 수정 세션 폴더')
    motion_reference_master.add_argument('--master', type=Path, help='채택 장부에서 ADOPTED인 64px PNG')
    motion_reference.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    motion_reference.add_argument('--backdrop', default='master', choices=['master', 'auto', 'magenta', 'green', 'blue'],
                                  help="Background of the reference: the master's own (default) or a key colour, so gaps between the legs become transparent; auto picks the key furthest from the master's colours")
    motion_reference.add_argument('--hole', action='append', default=[], metavar='X,Y', help='With a key backdrop: seed inside an enclosed background region of the 64px master to clear')
    motion_video = commands.add_parser('pixel64-motion-video', help='Pixel64 animation: one local MiniMax H3 R2V video from a recorded reference (no retry)')
    motion_video.add_argument('--reference', required=True, type=Path, help='Folder written by pixel64-motion-reference')
    motion_video.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    motion_video.add_argument('--seed', required=True, type=int)
    motion_video.add_argument('--action', default='walk', choices=['walk', 'idle', 'attack'])
    motion_video.add_argument('--motion-note', help='Per-character motion detail appended to the prompt, e.g. which hand draws which weapon')
    motion_approve = commands.add_parser('pixel64-motion-approve', help='Pixel64 animation: human approval after Aseprite review; pins every delivered file by hash')
    motion_approve.add_argument('--run', required=True, type=Path, help='Folder written by pixel64-motion-build')
    motion_approve.add_argument('--reviewed-by', required=True)
    motion_approve.add_argument('--reason', required=True)
    motion_approve.add_argument('--aseprite-reviewed', action='store_true', required=True)
    motion_frames = commands.add_parser('pixel64-motion-frames', help='Pixel64 animation: decode a motion video and write a numbered contact sheet for human selection')
    motion_frames.add_argument('--video', required=True, type=Path)
    motion_frames.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    motion_frames.add_argument('--frames', type=int, default=56, help='Number of frames to decode')
    motion_frames.add_argument('--action', default='walk', choices=['walk', 'idle', 'attack'], help='walk and idle: also suggest one loop and star its frames; the selection stays with the reviewer')
    motion_build = commands.add_parser('pixel64-motion-build', help='Pixel64 animation: reviewed selection -> 64px frames, Pixel Gate, Aseprite and engine files (REVIEW_REQUIRED)')
    motion_build_master = motion_build.add_mutually_exclusive_group(required=True)
    motion_build_master.add_argument('--run', type=Path, help='approval_record.json이 있는 run 또는 수정 세션 폴더')
    motion_build_master.add_argument('--master', type=Path, help='채택 장부에서 ADOPTED인 64px PNG')
    motion_build.add_argument('--asset-id', help='--master일 때 에셋 ID (기본: 파일 이름)')
    motion_build.add_argument('--ledger', type=Path, help='Adoption ledger (default: workspace/adoptions.jsonl)')
    motion_build.add_argument('--video', required=True, type=Path)
    motion_build.add_argument('--selection', required=True, type=Path, help='Reviewed selection JSON (action walk, 4/6/8 frames, reviewed_by, source_video_sha256)')
    motion_build.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    pixel_edit = commands.add_parser('pixel-edit', help='Pixel64 masked edit from an explicit JSON spec; no pixel outside the mask may change')
    pixel_edit.add_argument('--input', required=True, type=Path, help='64px image with binary alpha (left unchanged)')
    pixel_edit.add_argument('--spec', required=True, type=Path, help='PIXEL64_MASKED_EDIT_SPEC JSON')
    pixel_edit.add_argument('--output', required=True, type=Path, help='New directory; must not exist')
    pixel_edit.add_argument('--created-by', required=True)
    pixel_edit.add_argument('--aseprite', action='store_true', help='Also build an Aseprite master and require an exact RGBA round trip')
    music_review = commands.add_parser('bgm-review',help='Record explicit BGM listening observations; no generation or game approval')
    music_review.add_argument('--run',required=True,type=Path)
    music_review.add_argument('--review',required=True,type=Path)
    music_review.add_argument('--listened',required=True,action='store_true')
    knowledge = commands.add_parser('knowledge', help='Offline model/style/evidence lookup; never generates or approves')
    knowledge.add_argument('--model-id', help='Known model variant key')
    knowledge.add_argument('--style-id', help='Known style key')
    knowledge.add_argument('--output', type=Path, help='Optional JSON report path; stdout by default')
    knowledge.add_argument('--models-root', type=Path, help='Only scan dependencies under this explicit ComfyUI models/ directory')
    knowledge.add_argument('--hash-models', action='store_true', help='Stream full SHA256 for present declared weights; slower')
    knowledge.add_argument('--discover-unregistered', action='store_true', help='Opt-in scan of unknown model-like filenames; no hashes')
    visual = commands.add_parser('visual-review', help='Create advisory previews for an existing technically passing candidate; no generation or approval')
    visual.add_argument('--run', required=True, type=Path)
    visual.add_argument('--image', type=Path, help='Select one output when the manifest has multiple outputs')
    visual.add_argument('--display-size', nargs=2, type=int, metavar=('WIDTH', 'HEIGHT'))
    visual.add_argument('--matte', nargs=3, type=int, default=(255, 255, 255), metavar=('R', 'G', 'B'))
    style_review = commands.add_parser('style-review', help='Record human Style Contract observations and failure codes; never approves')
    style_review.add_argument('--review-file', required=True, type=Path, help='visual_review.json containing the generated Style Contract checklist')
    style_review.add_argument('--observed-features', required=True, type=Path, help='JSON object mapping every feature code to true/false observed in the image')
    style_review.add_argument('--reviewed-by', required=True)
    style_review.add_argument('--reason', required=True)
    factory = commands.add_parser('factory', help='Factory plans, still/audio execution and reference edits')
    factory_commands = factory.add_subparsers(dest='factory_command', required=True)
    for name in ['plan', 'dry-run', 'inspect']:
        presentation = factory_commands.add_parser(name, help='Validate inputs and print a read-only factory plan')
        presentation.add_argument('--request', required=True, type=Path)
        presentation.add_argument('--allowed-root', action='append', type=Path, help='Explicit source roots; repository root is the default')
    execution = factory_commands.add_parser('execute', help='One authorized still/audio attempt; no retry or approval')
    execution.add_argument('--request', required=True, type=Path)
    execution.add_argument('--seed', required=True, type=int)
    execution.add_argument('--authorize-generation', required=True, action='store_true')
    execution.add_argument('--allowed-root', action='append', type=Path)
    for name in ['variant-plan', 'variant-run']:
        variant = factory_commands.add_parser(name, help='Reference edit (expression/pose/cleanup/detail) of one selected base image; one authorized attempt')
        variant.add_argument('--job', required=True, type=Path)
        variant.add_argument('--allowed-root', action='append', type=Path)
        if name == 'variant-run':
            variant.add_argument('--plan-sha256', required=True)
            variant.add_argument('--authorization', required=True, type=Path)
            variant.add_argument('--authorize-generation', required=True, action='store_true')
    route_parser = commands.add_parser('route', help='Resolve a brief to a workflow without generating')
    route_parser.add_argument('--brief', type=Path, required=True)
    route_parser.add_argument('--output', type=Path, default=Path('route_decision.json'))
    rescue = commands.add_parser('rescue-plan', help='Propose at most three subject rescue candidates; never generates')
    rescue.add_argument('--brief', type=Path, required=True)
    rescue.add_argument('--output', type=Path, required=True)
    rescue.add_argument('--inspect-installation', action='store_true', help='Read live ComfyUI node/model inventories; no generation')
    prompt_parser = commands.add_parser('compile-prompt', help='Compile canonical PromptSpec for the selected workflow without generating')
    prompt_parser.add_argument('--brief', required=True, type=Path)
    prompt_parser.add_argument('--output', required=True, type=Path)
    loop_cut = commands.add_parser('bgm-loop', help='Cut a seamless loop out of a finished BGM run as a new run; no generation')
    loop_cut.add_argument('--run', type=Path, required=True, help='BGM run folder or its run_manifest.json; it is not changed')
    loop_cut.add_argument('--output', type=Path)
    again = commands.add_parser('reprocess', help='Remove only the background, of a finished image run or of an image made elsewhere, as a new run; no generation')
    kept = again.add_mutually_exclusive_group(required=True)
    kept.add_argument('--run', type=Path, help='Finished run folder or its run_manifest.json')
    kept.add_argument('--image', type=Path, help='Opaque PNG, JPEG or WebP made outside the pipeline, on a plain light backdrop; needs --asset-id and --size')
    again.add_argument('--asset-id', help='--image only: asset id of the new run')
    again.add_argument('--size', type=int, nargs=2, metavar=('W', 'H'), help='--image only: delivered canvas in px')
    again.add_argument('--project', help='--image only: project id (default: default)')
    again.add_argument('--asset-type', help='--image only: asset type (default: character)')
    again.add_argument('--max-file-kb', type=int, help='--image only: fail the check when the PNG is larger')
    again.add_argument('--output', type=Path, help='New run folder (default: next to the earlier run, or workspace/PROJECT/runs/ASSET_ID)')
    again.add_argument('--clean-enclosed-hair-gaps', action='store_true',
                       help='Also remove backdrop enclosed between hair strands near the outline; review the listed regions')
    rig = commands.add_parser('model-3d-rig', help='EXPERIMENTAL: add a skeleton to a finished GLB as a new run (SkinTokens in ComfyUI); the model itself is not changed')
    rig.add_argument('--model', required=True, type=Path, help='GLB without a skeleton; A-pose, props not fused to the body')
    rig.add_argument('--seed', required=True, type=int)
    rig.add_argument('--asset-id', help='Default: the file name')
    rig.add_argument('--project', default='default')
    rig.add_argument('--output', type=Path, help='New directory; must not exist')
    run = commands.add_parser('create', help='Create one candidate (image/animation/SFX/BGM/3D model)')
    run.add_argument('--brief', type=Path)
    run.add_argument('--type', choices=['pixel-static', 'nonpixel-image', 'sfx', 'bgm', 'model-3d', 'nonpixel-animation'])
    run.add_argument('--duration', type=float, help='SFX duration in seconds (1–30; default 5) or BGM maximum duration (10–300; default 60)')
    run.add_argument('--rfx-preset', help='SFX only: render a registered sfx-library entry (CANDIDATE or APPROVED) with sfx_rfxgen')
    run.add_argument('--rfx', type=Path, help='SFX only: render this rfxgen .rfx with the explicit sfx_rfxgen workflow; length comes from the file')
    run.add_argument('--lyrics', help='BGM only: sung lyrics; omitted means instrumental (default)')
    run.add_argument('--tempo-bpm', type=int, help='BGM only: tempo hint (40–240)')
    run.add_argument('--mood', help='BGM only: intended mood hint')
    run.add_argument('--no-loop', action='store_true', help='BGM only: one-shot cue; skips loop seam QA (looping is the default)')
    for view in ('left', 'back', 'right'):
        run.add_argument(f'--view-{view}', type=Path, help=f"MODEL_3D only: the {view} view; --reference is the front"
                         + (" (left is the character's own left side)" if view == 'left' else ''))
    run.add_argument('--triangles', type=int, help='MODEL_3D only: target triangle count (500–100000; default 10000)')
    run.add_argument('--texture-size', type=int, choices=[256, 512, 1024, 2048], help='MODEL_3D only: base color texture size (default 1024)')
    run.add_argument('--no-view-projection', action='store_true', help='MODEL_3D only: keep the generated texture; do not paint the input views onto it')
    run.add_argument('--motion', metavar='ACTION', help='NONPIXEL_ANIMATION only: idle, walk, run, attack, hit or downed; --reference is the character')
    run.add_argument('--motion-note', help='NONPIXEL_ANIMATION only: one detail of the movement, e.g. which hand holds the weapon')
    run.add_argument('--cell', type=int, help='NONPIXEL_ANIMATION only: square cell size in px (64–512; default 192)')
    run.add_argument('--pivot', type=int, nargs=2, metavar=('X', 'Y'), help='NONPIXEL_ANIMATION only: point between the feet in the cell (default 96 164 in a 192 cell)')
    run.add_argument('--subject-height', type=int, help='NONPIXEL_ANIMATION only: standing height in px (default: four fifths of the pivot height)')
    run.add_argument('--frame-count', type=int, help='NONPIXEL_ANIMATION only: frames in the sprite')
    run.add_argument('--fps', type=float, help='NONPIXEL_ANIMATION only: playing speed (default: the video speed inside the usual range)')
    run.add_argument('--hole', type=int, nargs=2, action='append', metavar=('X', 'Y'), help='NONPIXEL_ANIMATION only: a point on plain background enclosed by the figure that must become transparent (repeatable)')
    run.add_argument('--source-video', type=Path, help='NONPIXEL_ANIMATION only: cut this earlier video again; nothing is generated')
    run.add_argument('--frames', type=int, nargs='+', help='NONPIXEL_ANIMATION only: frame numbers of --source-video to use')
    run.add_argument('--prompt', default='')
    run.add_argument('--reference', type=Path)
    run.add_argument('--asset-id')
    run.add_argument('--project', help='Project folder ID; otherwise use brief project_id or default')
    run.add_argument('--workflow')
    run.add_argument('--style-id', help='Style Catalog/Project Style Pack ID (NONPIXEL_IMAGE)')
    run.add_argument('--model-profile', help='Explicit configured model profile')
    run.add_argument('--style-references', type=Path, help='Project style image registrations (default: workspace/style_references.jsonl)')
    run.add_argument('--preset')
    run.add_argument('--seed', type=int, help='ComfyUI only; external providers (codex_cli, grok_cli, gemini_api) record seed as unsupported')
    run.add_argument('--allow-experimental', action='store_true', help='Allow an EXPERIMENTAL workflow that was requested explicitly by --workflow')
    run.add_argument('--palette-file', type=Path, help='PIXEL_STATIC: explicit project palette (.gpl, .hex, .txt); fills the brief palette and pins the file hash')
    run.add_argument('--output', type=Path)
    providers = commands.add_parser('providers', help='Diagnose generation providers without any paid request')
    providers.add_argument('--provider', choices=['comfyui', 'codex_cli', 'grok_cli', 'gemini_api'], action='append', help='Limit diagnosis to these providers (default: all)')
    providers.add_argument('--output', type=Path)
    brief_parser = commands.add_parser('brief')
    briefs = brief_parser.add_subparsers(dest='brief_command', required=True)
    schema = briefs.add_parser('schema')
    schema.add_argument('--output', type=Path, default=Path('schemas/asset_brief.schema.json'))
    docs = briefs.add_parser('from-docs', help='Validate a Codex-prepared brief against its source paths; no automatic canon inference')
    docs.add_argument('sources', nargs='+', type=Path)
    docs.add_argument('--prepared', required=True, type=Path)
    docs.add_argument('--output', required=True, type=Path)
    resume = commands.add_parser('export-static')
    resume.add_argument('--run', required=True, type=Path)
    resume.add_argument('--resolution-review', required=True, type=Path)
    approve = commands.add_parser('approve-static', help='Approve only a validated static export after explicit Aseprite review')
    approve.add_argument('--run', required=True, type=Path)
    approve.add_argument('--edit-report', type=Path, action='append', default=[])
    approve.add_argument('--reviewed-by', required=True)
    approve.add_argument('--reason', required=True)
    approve.add_argument('--aseprite-reviewed', action='store_true', required=True)
    approve.add_argument('--transparent', type=Path, help='Also approve this transparent delivery copy (transparent.png beside its report)')
    approve.add_argument('--accept-possible-holes', action='store_true', help='Reviewer accepts enclosed regions hinted as possible holes')
    resolution_review = commands.add_parser('review-resolution', help='Record the human resolution selection that export-static needs (not art approval)')
    resolution_review.add_argument('--run', required=True, type=Path)
    resolution_review.add_argument('--resolution', required=True, type=int)
    resolution_review.add_argument('--reviewed-by', required=True)
    resolution_review.add_argument('--reason', required=True)
    mining = commands.add_parser('mining', help='Offline prompt research; no generation, downloads or approval')
    mining_commands = mining.add_subparsers(dest='mining_command', required=True)
    mining_validate = mining_commands.add_parser('validate')
    mining_validate.add_argument('--candidates', type=Path)
    mining_validate.add_argument('--output', type=Path, required=True)
    mining_compile = mining_commands.add_parser('compile')
    mining_compile.add_argument('--candidate-id', required=True)
    mining_compile.add_argument('--brief', type=Path, required=True)
    mining_compile.add_argument('--workflow', required=True)
    mining_compile.add_argument('--output', type=Path, required=True)
    ingest = mining_commands.add_parser('ingest-civitai', help='Validate saved public API JSON; no network calls')
    ingest.add_argument('--input', type=Path, required=True)
    ingest.add_argument('--versions', type=Path, required=True)
    ingest.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command in ('adopt', 'reject', 'adoptions'):
            from .. import adoption
            book = args.ledger or args.root / adoption.DEFAULT
            if args.command == 'adoptions':
                print(json.dumps(adoption.entries(book), ensure_ascii=False, indent=2))
            else:
                print(json.dumps(adoption.decide(book, args.file, 'ADOPTED' if args.command == 'adopt' else 'REJECTED',
                                                 reason=args.reason, by=args.by, run=args.run), ensure_ascii=False, indent=2))
            return 0
        if args.command == 'style-reference':
            from .. import style_references
            book = args.book or args.root / style_references.DEFAULT
            if args.style_reference_command == 'set':
                result = style_references.register(book, args.project, args.images, args.root, asset_type=args.asset_type, by=args.by)
            elif args.style_reference_command == 'clear':
                result = style_references.clear(book, args.project, asset_type=args.asset_type, by=args.by)
            else:
                result = list(style_references.current(book).values())
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == 'sfx-library':
            from ..audio import rfx_library
            if args.library_command == 'list':
                result = rfx_library.load(args.root)
            elif args.library_command == 'add':
                result = rfx_library.add_candidate(args.root, args.id, args.rfx, category=args.category,
                                                   description=args.description, added_by=args.added_by)
            else:
                from ..paths import RootResolver
                resolver = RootResolver([args.root], base=args.root)
                result = rfx_library.approve(args.root, args.id, resolver(args.run), resolver=resolver)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'pixel-ledger':
            from ..paths import RootResolver
            from ..pixel import ledger
            resolver = RootResolver([args.root], base=args.root)
            book = resolver(args.ledger, strict=args.ledger_command != 'init')
            if args.ledger_command == 'init':
                result = ledger.create(book)
            elif args.ledger_command == 'add':
                result = ledger.add_candidate(book, args.id, resolver(args.candidate), path_id=args.path_id,
                                              brief=args.brief, generation_seconds=args.generation_seconds,
                                              postprocess_seconds=args.postprocess_seconds, added_by=args.added_by)
            elif args.ledger_command == 'review':
                result = ledger.record_review(book, args.id, resolver(args.candidate), decision=args.decision,
                                              edit_minutes=args.edit_minutes, reviewer=args.reviewer, note=args.note,
                                              agent_edit_reports=[resolver(p) for p in args.agent_edit_report], resolver=resolver)
            else:
                result = ledger.summarize(book)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command in ('pixel64-motion-reference', 'pixel64-motion-build'):
            from .. import adoption as ledger_module
            from ..pixel import motion64
            if args.run is not None:
                run = args.run.resolve()
                record = json.loads((run / 'approval_record.json').read_text(encoding='utf-8'))
                master, approval, adopted = Path(record['approved_export']), run / 'approval_record.json', None
                asset_id = record['asset_id']
            else:
                master, approval = args.master.resolve(), None
                book = getattr(args, 'ledger', None) or args.root / ledger_module.DEFAULT
                sha = motion64._sha(master)
                adopted = next((row for row in reversed(ledger_module.entries(book)) if row['sha256'] == sha), None)
                asset_id = getattr(args, 'asset_id', None) or master.stem
            motion64.check_master(master, approval, adopted)
            if args.command == 'pixel64-motion-reference':
                result = motion64.build_reference(master, args.output, backdrop=args.backdrop,
                                                  holes=[tuple(int(v) for v in item.split(',')) for item in args.hole])
            else:
                from .._ported.config import load_config
                result = motion64.build_animation(master=master, approval_record=approval, adoption=adopted,
                                                  video=args.video, selection_path=args.selection, output=args.output,
                                                  config=load_config(args.root / 'config/pipeline.yaml'), asset_id=asset_id)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'pixel64-motion-video':
            from .._ported.config import load_config
            from ..pixel import motion64
            print(json.dumps(motion64.submit_video(args.reference, args.output, seed=args.seed, action=args.action, motion_note=args.motion_note,
                                                   config=load_config(args.root / 'config/pipeline.yaml')), ensure_ascii=False, indent=2))
        elif args.command == 'pixel64-motion-approve':
            from ..pixel import motion64
            record = motion64.approve_animation(args.run, reviewed_by=args.reviewed_by, reason=args.reason, aseprite_reviewed=args.aseprite_reviewed)
            print(json.dumps({k: record[k] for k in ('status', 'asset_id', 'action', 'fps', 'frames_selected', 'reviewed_by')}, ensure_ascii=False, indent=2))
        elif args.command == 'pixel64-motion-frames':
            import hashlib
            from ..motion.extractor import decode_direct_reference
            from ..pixel import motion64
            decode = decode_direct_reference(args.video, args.output / 'frames', args.frames - 1)
            video_sha = hashlib.sha256(args.video.read_bytes()).hexdigest()
            suggestion = None
            if args.action in motion64.CYCLE_FRAMES:
                suggestion = {**motion64.suggest_cycle(args.output / 'frames', args.action), 'source_video_sha256': video_sha}
                (args.output / 'cycle_suggestion.json').write_text(json.dumps(suggestion, ensure_ascii=False, indent=2), encoding='utf-8')
            marked = (suggestion or {}).get('frames', {}).get('8', ())
            sheet = motion64.contact_sheet(args.output / 'frames', args.output / 'contact_sheet.png', marked=marked)
            print(json.dumps({**sheet, 'cycle_suggestion': suggestion, 'decoder': decode, 'source_video_sha256': video_sha}, ensure_ascii=False, indent=2))
        elif args.command == 'pixel-transparent':
            from ..paths import RootResolver
            from ..pixel.transparent import make_transparent
            resolver = RootResolver([args.root], base=args.root)
            output = resolver(args.output, strict=False)
            seeds = [tuple(int(v) for v in item.split(',')) for item in args.hole]
            result = make_transparent(resolver(args.input), output, created_by=args.created_by, hole_seeds=seeds,
                                      background_rgb=tuple(int(v) for v in args.background.split(',')),
                                      tolerance=args.tolerance)
            _pixel_aseprite(args, output, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'pixel-agent-edit':
            from ..pixel import agent_edit
            if args.stage == 'begin':
                print(agent_edit.begin(args.root / args.run, reason=args.reason, editor=args.editor, editor_version=args.editor_version,
                                       created_by=args.created_by, allowed_rects=args.allowed_rect, protected=args.protected,
                                       from_report=args.root / args.from_report if args.from_report else None,
                                       palette_file=args.root / args.palette_file if args.palette_file else None))
            else:
                result = agent_edit.finish(args.root / args.session, args.root / args.edited, aseprite=args.aseprite, root=args.root)
                print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'pixel-edit':
            from ..paths import RootResolver
            from ..pixel.edit import apply_edit
            resolver = RootResolver([args.root], base=args.root)
            output = resolver(args.output, strict=False)
            result = apply_edit(resolver(args.input), resolver(args.spec), output, created_by=args.created_by)
            _pixel_aseprite(args, output, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command in {'sfx-review', 'bgm-review'}:
            from ..paths import RootResolver
            from importlib import import_module
            record_review = import_module('..audio.' + args.command.split('-')[0], __package__).record_review
            resolver = RootResolver([args.root],base=args.root)
            run = resolver(args.run)
            review = json.loads(resolver(args.review).read_text(encoding='utf-8'))
            print(record_review(run,review,listened=args.listened,resolver=resolver))
        elif args.command == 'factory':
            from ..api import factory_plan, factory_execute
            if args.factory_command.startswith('variant-'):
                from ..factory.variant import plan_variant, run_variant
                from ..factory.provenance import fingerprint
                if args.factory_command == 'variant-plan':
                    result = plan_variant(args.job, args.root, allowed_roots=args.allowed_root)
                else:
                    path = run_variant(args.job, args.plan_sha256, args.authorization, args.root,
                                       authorize_generation=args.authorize_generation, allowed_roots=args.allowed_root)
                    result = {'receipt_path': str(path), 'receipt_sha256': fingerprint(path),
                              'identity_review': 'HUMAN_REQUIRED', 'review_state': 'REVIEW_REQUIRED', 'game_ready': False}
                print(json.dumps(result, indent=2, ensure_ascii=False))
            elif args.factory_command == 'execute':
                print(factory_execute(args.request, args.root, authorize_generation=args.authorize_generation,
                                      seed=args.seed, allowed_roots=args.allowed_root))
            else:
                print(json.dumps(factory_plan(args.request, args.root, allowed_roots=args.allowed_root), indent=2, ensure_ascii=False))
        elif args.command == 'rescue-plan':
            from ..styles.overrides import propose_rescue
            write(args.output, propose_rescue(load(args.brief), args.root, inspect_installation=args.inspect_installation))
            print(args.output)
        elif args.command == 'knowledge':
            from ..knowledge import build_snapshot, inspect, scan_expected_weights
            if (args.hash_models or args.discover_unregistered) and not args.models_root:
                raise ValueError('--hash-models/--discover-unregistered require explicit --models-root')
            result = inspect(build_snapshot(args.root), args.model_id, args.style_id)
            if args.models_root:
                result['local_weight_scan'] = scan_expected_weights(args.root, args.models_root, hash_files=args.hash_models, discover_unregistered=args.discover_unregistered)
            if args.output:
                write(args.output, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'visual-review':
            from ..visual_review import build_review
            print(build_review(args.run, image=args.image, display_size=args.display_size, matte=args.matte))
        elif args.command == 'style-review':
            from ..styles.review import record_style_contract_review
            outcomes = json.loads(args.observed_features.read_text(encoding='utf-8'))
            record_style_contract_review(args.review_file, outcomes,
                                         reviewed_by=args.reviewed_by, reason=args.reason)
            print(args.review_file)
        elif args.command == 'mining':
            from ..prompt_mining import load_candidates, library, compile_candidate, normalize_civitai
            if args.mining_command == 'validate':
                candidates = load_candidates(args.root, args.candidates)
                recipes = library(args.root)
                report = {'status': 'OFFLINE_SCHEMA_VALID', 'candidates': len(candidates), 'recipes': len(recipes),
                    'generation_requests': 0, 'golden_approved': 0}
            elif args.mining_command == 'compile':
                report = compile_candidate(args.root, args.candidate_id, load(args.brief), args.workflow)
            else:
                saved = json.loads(args.input.read_text(encoding='utf-8'))
                versions = json.loads(args.versions.read_text(encoding='utf-8'))
                if not isinstance(saved, dict) or not isinstance(saved.get('items'), list) or not isinstance(versions, dict):
                    raise ValueError('Saved public API responses must be objects with items and version-id mappings')
                report = normalize_civitai(saved['items'], versions)
            write(args.output, report)
            print(args.output)
        elif args.command == 'brief':
            if args.brief_command == 'schema':
                write(args.output, SCHEMA)
            else:
                brief = load(args.prepared)
                sources = {str(p.resolve()) for p in args.sources}
                if any(not p.is_file() for p in args.sources) or brief['source']['type'] != 'DOCUMENTS' or set(brief['source']['paths']) != sources:
                    raise ValueError('Prepared document brief must identify exactly the existing supplied sources')
                for note in brief['source_notes']:
                    if note['source'] not in sources:
                        raise ValueError('Every document source note must identify an existing supplied source')
                write(args.output, brief)
        elif args.command == 'compile-prompt':
            from ..prompts import compile_prompt, workflow_values
            from ..style_references import DEFAULT as style_book, bind
            brief, _ = bind(load(args.brief), args.root, args.root / style_book)
            registry = load_registry(args.root)
            workflow = registry[route(brief, registry)['selected_workflow']]
            compiled = compile_prompt(brief, workflow, args.root)
            if workflow.get('engine', 'comfyui') == 'comfyui':
                compiled['workflow_inputs'] = workflow_values(compiled, workflow, brief)
                compiled['workflow_name'] = workflow['workflow_name']
            else:
                compiled.update({'workflow_inputs': {}, 'workflow_name': None, 'engine': workflow['engine']})
            write(args.output, compiled)
            print(args.output)
        elif args.command == 'providers':
            from ..providers import ENGINES, diagnose_providers
            from .._ported.config import load_config
            report = diagnose_providers(load_config(args.root / 'config/pipeline.yaml'), tuple(args.provider or ENGINES))
            if args.output:
                write(args.output, report)
            print(json.dumps(report, indent=2, ensure_ascii=False))
        elif args.command == 'route':
            from ..style_references import DEFAULT as style_book, bind
            brief, note = bind(load(args.brief), args.root, args.root / style_book)
            decision = route(brief, load_registry(args.root))
            if note:
                decision['project_style_reference'] = note
            write(args.output, decision)
            print(json.dumps(decision, indent=2))
        elif args.command == 'reprocess':
            from uuid import uuid4
            from ..pipelines.nonpixel_image.reprocess import import_image, reprocess_run
            only_image = {'--asset-id': args.asset_id, '--size': args.size, '--project': args.project,
                          '--asset-type': args.asset_type, '--max-file-kb': args.max_file_kb}
            if args.image:
                if not args.asset_id or not args.size:
                    raise ValueError('reprocess --image needs --asset-id and --size')
                project = args.project or 'default'
                print(import_image(args.image, args.root, args.output or args.root / 'workspace' / project / 'runs' / args.asset_id / uuid4().hex[:12],
                                   asset_id=args.asset_id, resolution=args.size, project_id=project, asset_type=args.asset_type or 'character',
                                   max_file_kb=args.max_file_kb, clean_enclosed_hair_gaps=args.clean_enclosed_hair_gaps))
                return 0
            if any(value is not None for value in only_image.values()):
                raise ValueError(f'{", ".join(name for name, value in only_image.items() if value is not None)} only applies to reprocess --image')
            manifest = args.run / 'run_manifest.json' if args.run.is_dir() else args.run
            print(reprocess_run(manifest, args.root, args.output or manifest.resolve().parent.parent / uuid4().hex[:12],
                                clean_enclosed_hair_gaps=args.clean_enclosed_hair_gaps))
        elif args.command == 'bgm-loop':
            from uuid import uuid4
            from ..pipelines.bgm.loop import cut
            manifest = args.run / 'run_manifest.json' if args.run.is_dir() else args.run
            print(cut(manifest, args.output or manifest.resolve().parent.parent / uuid4().hex[:12]))
        elif args.command == 'model-3d-rig':
            from uuid import uuid4
            from .._ported.config import load_config
            from ..pipelines.model_3d.rig import rig as rig_model
            asset_id = args.asset_id or args.model.stem
            print(rig_model(args.model, args.output or args.root / 'workspace' / args.project / 'runs' / asset_id / uuid4().hex[:12],
                            load_config(args.root / 'config/pipeline.yaml'), seed=args.seed, asset_id=asset_id, project_id=args.project))
        elif args.command == 'approve-static':
            from ..pipelines.pixel_static.approval import approve_static
            print(approve_static(args.run, reviewed_by=args.reviewed_by, reason=args.reason, aseprite_reviewed=args.aseprite_reviewed,
                                 transparent=args.transparent, accept_possible_holes=args.accept_possible_holes,
                                 edit_reports=args.edit_report))
        elif args.command == 'review-resolution':
            from ..pipelines.pixel_static.approval import write_resolution_review
            print(write_resolution_review(args.run, resolution=args.resolution, reviewed_by=args.reviewed_by, reason=args.reason))
        elif args.command == 'export-static':
            from ..pipelines.pixel_static import export_reviewed
            from .._ported.config import load_config
            manifest_path = args.run.resolve() / 'run_manifest.json'
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            try:
                export_reviewed(load_config(args.root / 'config/pipeline.yaml'), args.run, args.resolution_review, manifest)
                manifest['timestamps']['reviewed_export'] = now()
            except Exception as exc:
                manifest['pipeline_steps'].append({'step': 'reviewed_static_export', 'status': 'FAILED', 'error': str(exc), 'timestamp': now()})
                raise
            finally:
                write(manifest_path, manifest)
            print(manifest_path)
        else:
            if args.brief and (args.type or args.prompt or args.reference):
                raise ValueError('Use a prepared brief or direct input flags separately')
            if not args.brief and not args.type:
                raise ValueError('--type is required for direct input')
            motion = {k: v for k, v in {'action': args.motion, 'note': args.motion_note, 'cell_size': args.cell, 'pivot': args.pivot,
                                        'subject_height': args.subject_height, 'frame_count': args.frame_count, 'fps': args.fps, 'holes': args.hole,
                                        'source_video': str(args.source_video.resolve()) if args.source_video else None,
                                        'frames': args.frames}.items() if v is not None}
            if motion and args.brief:
                raise ValueError('Put motion settings in the prepared brief')
            brief = load(args.brief) if args.brief else make(asset_id=args.asset_id or 'asset', output_class=args.type.upper().replace('-', '_'), prompt=args.prompt, reference=args.reference, motion=motion or None)
            if args.workflow:
                brief['workflow_preferences']['id'] = args.workflow
            if args.style_id:
                brief['style_id'] = args.style_id
            if args.model_profile:
                brief['workflow_preferences']['model_profile'] = args.model_profile
            if args.project:
                brief['project_id'] = args.project
            music = {k: v for k, v in {'lyrics': args.lyrics, 'tempo_bpm': args.tempo_bpm, 'mood': args.mood}.items() if v is not None}
            if music or args.no_loop:
                if brief['output_class'] != 'BGM':
                    raise ValueError('--lyrics, --tempo-bpm, --mood and --no-loop are only supported for BGM')
                if 'lyrics' in music:
                    music['instrumental'] = False
                if args.no_loop:
                    music['loop'] = False
                brief['bgm'] = {**brief.get('bgm', {'duration_seconds': 60}), **music}
            if args.duration is not None:
                if brief['output_class'] == 'BGM':
                    brief['bgm'] = {**brief.get('bgm', {}), 'duration_seconds': args.duration}
                elif brief['output_class'] == 'SFX':
                    brief['audio'] = {'duration_seconds': args.duration}
                else:
                    raise ValueError('--duration is only supported for SFX and BGM')
            views = {v: str(p.resolve()) for v in ('left', 'back', 'right') if (p := getattr(args, f'view_{v}')) is not None}
            model = {k: v for k, v in {'target_triangles': args.triangles, 'texture_size': args.texture_size}.items() if v is not None}
            if args.no_view_projection:
                model['view_projection'] = False
            if views or model:
                from ..model3d import apply
                apply(brief, views=views, **model)
            if args.rfx is not None or args.rfx_preset is not None:
                if brief['output_class'] != 'SFX' or args.duration is not None or (args.rfx and args.rfx_preset):
                    raise ValueError('--rfx/--rfx-preset are SFX-only, exclusive, and cannot be combined with --duration')
                if args.rfx_preset:
                    from ..audio.rfx_library import resolve
                    entry = resolve(args.root, args.rfx_preset)
                    brief['synth'] = {'engine': 'rfxgen', 'params_path': str(entry['path']),
                                      'params_sha256': entry['sha256'], 'library_id': args.rfx_preset}
                else:
                    import hashlib
                    params = args.rfx.resolve(strict=True)
                    brief['synth'] = {'engine': 'rfxgen', 'params_path': str(params),
                                      'params_sha256': hashlib.sha256(params.read_bytes()).hexdigest()}
                brief['workflow_preferences'].update(id=args.workflow or 'sfx_rfxgen', allow_experimental=True)
            if args.preset:
                brief['workflow_preferences']['preset'] = args.preset
            if args.allow_experimental:
                brief['workflow_preferences']['allow_experimental'] = True
            palette_source = None
            if args.palette_file is not None:
                from ..pixel.palette import load_palette_file
                if brief['output_class'] != 'PIXEL_STATIC':
                    raise ValueError('--palette-file is only supported for PIXEL_STATIC')
                palette_source = load_palette_file(args.palette_file)
                current = brief['constraints']['palette']
                if current and [c.upper() for c in current] != palette_source['colors']:
                    raise ValueError('PALETTE_CONFLICT: the brief already declares a different palette')
                brief['constraints']['palette'] = list(palette_source['colors'])
                if 'palette' in brief.get('unspecified_elements', []):
                    brief['unspecified_elements'].remove('palette')
            extra = {'palette_source': palette_source} if palette_source is not None else {}
            if brief['output_class'] == 'NONPIXEL_IMAGE':
                from ..style_references import DEFAULT as style_book
                extra['style_book'] = args.style_references or args.root / style_book
            print(create(brief, args.root, args.output, args.seed, **extra))
        return 0
    except Exception as exc:
        print(f'assetpipe: {exc}', file=__import__('sys').stderr)
        return 1
