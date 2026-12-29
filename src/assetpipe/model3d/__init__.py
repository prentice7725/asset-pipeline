"""MODEL_3D: directional reference images to one light, textured GLB with a review sheet."""
import copy

VIEWS = ('left', 'back', 'right')  # the front image is source.paths[0]
DEFAULTS = {'target_triangles': 10000, 'texture_size': 1024, 'max_silhouette_difference_percent': 2.0, 'view_projection': True}
MAX_SEED = 2**63 - 1  # the graph shares one PrimitiveInt seed between its samplers


def settings(brief):
    """The brief's model_3d settings with defaults filled in."""
    value = {**DEFAULTS, 'reference_views': [], **copy.deepcopy(brief.get('model_3d', {}))}
    focus = value.get('texture_focus')
    if focus:
        focus.setdefault('density', 2.0)
    return value


def view_paths(brief):
    """{'front': path, 'left': path, ...} in rig order."""
    named = dict(zip(settings(brief)['reference_views'], brief['source']['references']))
    return {'front': brief['source']['paths'][0], **{view: named[view] for view in VIEWS if view in named}}


def apply(brief, *, views=None, **values):
    """Add view images ({'left': path, ...}) and settings to a MODEL_3D brief, keeping what it already has."""
    if brief['output_class'] != 'MODEL_3D':
        raise ValueError('Model views and settings are only supported for MODEL_3D')
    unknown = set(views or {}) - set(VIEWS)
    if unknown:
        raise ValueError(f"MODEL_3D views are {', '.join(VIEWS)}; got {', '.join(sorted(unknown))}")
    named = {**{k: v for k, v in view_paths(brief).items() if k != 'front'}, **(views or {})}
    order = [view for view in VIEWS if view in named]
    brief['source']['references'] = [str(named[view]) for view in order]
    brief['model_3d'] = {**brief.get('model_3d', {}), **values, 'reference_views': order}
    return brief


def validate_brief(brief):
    """Class rules the JSON schema cannot express. Unsupported settings are refused, never ignored."""
    source, limits = brief['source'], brief['constraints']
    if source['type'] != 'REFERENCE_IMAGE' or len(source['paths']) != 1:
        raise ValueError('MODEL_3D needs exactly one front image in source.paths (source.type REFERENCE_IMAGE)')
    views = brief.get('model_3d', {}).get('reference_views', [])
    if len(views) != len(source['references']):
        raise ValueError('MODEL_3D: model_3d.reference_views must name each image in source.references (left, back or right)')
    if (brief.get('prompt_spec') or brief.get('negative_prompt') or brief['forbidden_elements']
            or limits['resolution'] or limits['transparency'] is not None or limits['palette']):
        raise ValueError('MODEL_3D is built from images only: prompt_spec, negative prompts, forbidden elements, '
                         'resolution, transparency and palette are not supported')
    focus = brief.get('model_3d', {}).get('texture_focus')
    if focus and not (focus['box'][0] < focus['box'][2] and focus['box'][1] < focus['box'][3]):
        raise ValueError('MODEL_3D: texture_focus.box must be [left, top, right, bottom] as fractions of the front view')
