"""NONPIXEL_ANIMATION: one character image to a sprite animation in fixed cells, through one motion video.

This module holds what a brief may ask for and the prompt; ``frames`` does the image work."""
import copy
from pathlib import Path

# counts: allowed frame counts; frames, fps: defaults; fps_range: the default speed follows the video inside it.
# planted: the feet stay on one spot. cycle: loop lengths looked for, in frames of the 24 fps video.
ACTIONS = {
    'idle': {'counts': (4, 10), 'frames': 6, 'fps_range': (6, 10), 'loop': True, 'planted': True, 'cycle': (16, 44),
             'summary': 'breathing calmly in a relaxed idle pose',
             'motion': '<Subject 1> stands in a relaxed idle pose with both feet planted on one fixed horizontal floor '
                       'baseline and breathes calmly; the chest and shoulders rise and fall slightly and loose hair or '
                       'clothing sways gently while the feet stay still.'},
    'walk': {'counts': (4, 12), 'frames': 8, 'fps_range': (8, 12), 'loop': True, 'planted': False, 'cycle': (12, 40),
             'summary': 'walking steadily in place',
             'motion': '<Subject 1> walks steadily in place with full alternating strides, opposite counter-swinging arms '
                       'and smooth weight transfer, the feet meeting one fixed horizontal floor baseline, without '
                       'travelling across the frame.'},
    'run': {'counts': (4, 12), 'frames': 8, 'fps_range': (10, 14), 'loop': True, 'planted': False, 'cycle': (8, 32),
            'summary': 'running in place',
            'motion': '<Subject 1> runs in place at an even pace, the body leaning slightly forward, the knees lifting high '
                      'with full alternating strides and the arms swinging in opposition, each foot landing on one fixed '
                      'horizontal floor baseline, without travelling across the frame.'},
    'attack': {'counts': (4, 12), 'frames': 8, 'fps_range': (12, 14), 'loop': False, 'planted': True,
               'summary': 'performing one attack with the weapon already in hand',
               'motion': '<Subject 1> performs one attack with the weapon already in hand: a short wind-up, a fast strike '
                         'through empty air shown only by the body and the weapon, then a return to the starting pose, the feet staying on one fixed horizontal floor baseline.'},
    'hit': {'counts': (2, 6), 'frames': 4, 'fps_range': (12, 12), 'loop': False, 'planted': True,
            'summary': 'flinching once from a blow',
            'motion': '<Subject 1> first stands still in the exact pose of <Picture 1>. Then <Subject 1> is struck once from '
                      'the front: the head and torso are pushed backwards, the knees bend, and <Subject 1> gradually '
                      'straightens up through several in-between poses back to the starting pose, the feet staying on one fixed horizontal floor baseline. '
                      'The attacker is outside the frame and unseen.'},
    'downed': {'counts': (3, 10), 'frames': 6, 'fps_range': (10, 10), 'loop': False, 'planted': False, 'rest': True,
               'summary': 'collapsing to the floor and lying still',
               'motion': '<Subject 1> first stands still in the exact pose of <Picture 1>. Then <Subject 1> loses all strength, the knees give way, and <Subject 1> collapses onto the floor and '
                         'ends lying down, eyes closed, completely still.'},
}
ENDINGS = {'loop': 'The cycle repeats evenly, so the last frame returns to the same limb placement as the first frame.',
           'once': 'The action happens once, and the last frames hold the starting pose.',
           'rest': 'The action happens once, and the last frames hold the final lying pose.'}
DEFAULT_CELL = 192
MAX_NOTE = 300


def schema():
    integer = {'type': 'integer', 'minimum': 0}
    return {'type': 'object', 'additionalProperties': False, 'required': ['action'], 'properties': {
        'action': {'enum': list(ACTIONS)},
        'cell_size': {'type': 'integer', 'minimum': 64, 'maximum': 512},
        'pivot': {'type': 'array', 'items': integer, 'minItems': 2, 'maxItems': 2},
        'subject_height': {'type': 'integer', 'minimum': 24, 'maximum': 512},
        'frame_count': {'type': 'integer', 'minimum': 2, 'maximum': 12},
        'fps': {'type': 'number', 'minimum': 1, 'maximum': 30},
        'note': {'type': 'string', 'minLength': 1, 'maxLength': MAX_NOTE},
        # Points on plain background the figure encloses (between arm and body) that must become transparent.
        'holes': {'type': 'array', 'maxItems': 12, 'items': {'type': 'array', 'items': integer, 'minItems': 2, 'maxItems': 2}},
        # An earlier run's video: cut again without generating. frames picks its source frames by hand.
        'source_video': {'type': 'string', 'minLength': 1},
        'frames': {'type': 'array', 'items': integer, 'minItems': 2, 'maxItems': 12, 'uniqueItems': True}}}


def settings(brief):
    """The brief's motion settings with defaults filled in. The pivot is the point between the feet."""
    value = copy.deepcopy(brief['motion'])
    action, cell = ACTIONS[value['action']], value.setdefault('cell_size', DEFAULT_CELL)
    value.setdefault('pivot', [cell // 2, round(cell * 164 / 192)])
    # Room above the head for a helmet crest or a raised weapon.
    value.setdefault('subject_height', round(value['pivot'][1] * 0.8))
    value.setdefault('frame_count', len(value['frames']) if 'frames' in value else action['frames'])
    value['loop'] = action['loop']
    return value


def validate_brief(brief):
    """Class rules the JSON schema cannot express. Unsupported settings are refused, never ignored."""
    source, limits = brief['source'], brief['constraints']
    if 'motion' not in brief:
        raise ValueError(f"NONPIXEL_ANIMATION needs motion.action, one of {', '.join(ACTIONS)}")
    if source['type'] != 'REFERENCE_IMAGE' or len(source['paths']) != 1 or source['references']:
        raise ValueError('NONPIXEL_ANIMATION needs exactly one full-body character image in source.paths '
                         '(source.type REFERENCE_IMAGE)')
    if (brief.get('prompt_spec') or brief.get('negative_prompt') or brief['forbidden_elements']
            or limits['resolution'] or limits['transparency'] is False or limits['palette']):
        raise ValueError('NONPIXEL_ANIMATION: describe the movement in motion.note and the size in motion.cell_size; '
                         'prompt_spec, negative prompts, forbidden elements, resolution, palette and an opaque '
                         'background are not supported')
    value = settings(brief)
    low, high = ACTIONS[value['action']]['counts']
    if not low <= value['frame_count'] <= high:
        raise ValueError(f"NONPIXEL_ANIMATION: {value['action']} takes {low} to {high} frames")
    if not (0 < value['pivot'][0] < value['cell_size'] and 0 < value['pivot'][1] <= value['cell_size']):
        raise ValueError('NONPIXEL_ANIMATION: motion.pivot must lie inside the cell')
    if value['subject_height'] > value['pivot'][1]:
        raise ValueError('NONPIXEL_ANIMATION: motion.subject_height does not fit above the pivot')
    if 'frames' in value:
        if 'source_video' not in value:
            raise ValueError('NONPIXEL_ANIMATION: motion.frames picks frames of an existing video; give motion.source_video')
        if value['frames'] != sorted(value['frames']) or value['frame_count'] != len(value['frames']):
            raise ValueError('NONPIXEL_ANIMATION: motion.frames must be in time order and match frame_count')
    if 'source_video' in value and 'note' in value:
        raise ValueError('NONPIXEL_ANIMATION: motion.note only applies when a new video is generated')


def check_inputs(brief):
    """What can be checked before a run starts: the image can be cut out and the needed files and tools exist."""
    import shutil

    from . import frames
    if not shutil.which('ffmpeg'):
        raise ValueError('NONPIXEL_ANIMATION needs FFmpeg on PATH to read the motion video')
    video = brief['motion'].get('source_video')
    if video and not Path(video).is_file():
        raise ValueError('NONPIXEL_ANIMATION: motion.source_video does not exist')
    return frames.read_reference(brief['source']['paths'][0], brief['motion'].get('holes', ()))


def motion_prompt(action, key, note=None):
    """Ref2VA prompt in MiniMax H3's six sections, as for Pixel64, but keeping a drawn style instead of pixels."""
    spec = ACTIONS[action]
    backdrop = f'a solid, flat, pure {key} backdrop, the same single colour as the background of <Picture 1>'
    ending = ENDINGS['loop' if spec['loop'] else 'rest' if spec.get('rest') else 'once']
    return '\n'.join([
        'subject_definitions:',
        '<Subject 1> is the game character in <Picture 1>, with its face, hair or headgear, outfit, equipment, colours '
        'and body proportions.',
        '',
        'summary:',
        f'[reference generation] A static full-body 2D animation of <Subject 1> {spec["summary"]}, facing the same '
        f'direction as in <Picture 1>, on {backdrop}.',
        '',
        'retention_analysis:',
        '<Subject 1> (appears in [Shot 1]): fully_preserved - face, hair or headgear, outfit, equipment, colours, '
        'proportions, line work and shading from <Picture 1> stay the same.',
        '',
        'detailed_description:',
        f'The target video keeps the drawing style of <Picture 1>, with the same outlines, colours and shading and '
        f'soft, even, shadowless lighting on {backdrop}. [Shot 1] The camera holds a static, locked full-body shot that '
        'frames <Subject 1> centered with generous headroom and floor margin, at the same size and facing the same '
        f'direction as in <Picture 1>. {spec["motion"]} {ending} <Subject 1> is the only thing in the frame and the '
        'backdrop stays empty and unchanged. No dialogue or narration.' + (f' Motion detail: {note}' if note else ''),
        '',
        'overall_soundscape:',
        'N/A',
        '',
        'non_diegetic_music:',
        'N/A',
    ])
