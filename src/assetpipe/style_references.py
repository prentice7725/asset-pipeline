"""One or two pinned style reference images per project.

A person registers the images once; text briefs of that project are then drawn in their style by
``krea2_style_reference``. Each registration is one JSON line with the files' SHA-256 and the latest
line wins. A changed or missing file stops the run instead of quietly changing the style, and every
decision, applied or not, is reported with the route.
"""
import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT = 'workspace/style_references.jsonl'
WORKFLOW = 'krea2_style_reference'
FIELDS = {'schema', 'project_id', 'asset_type', 'images', 'by', 'at'}
# A brief that already chooses its look or engine keeps that choice.
CHOICES = ('style_id', 'art_style', 'model_override', 'workflow_override', 'executor_override')


def _rows(images, workflow):
    from .pipelines.nonpixel_image import reference_inputs
    paths = [str(path) for path in images]
    return reference_inputs({'source': {'type': 'REFERENCE_IMAGE', 'paths': paths[:1], 'references': paths[1:]}}, workflow)


def _append(book, project_id, asset_type, images, by):
    if not isinstance(project_id, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,63}', project_id):
        raise ValueError('STYLE_REFERENCE_PROJECT_INVALID: use the project_id the briefs carry')
    if (asset_type is not None and not str(asset_type).strip()) or not str(by).strip():
        raise ValueError('asset_type and by must not be empty')
    entry = {'schema': 1, 'project_id': project_id, 'asset_type': asset_type, 'images': images, 'by': str(by).strip(),
             'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    book = Path(book)
    book.parent.mkdir(parents=True, exist_ok=True)
    with book.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n')
    return entry


def register(book, project_id, images, root, *, asset_type=None, by='user'):
    """Pin ``images`` for a project, or only for one ``asset_type`` of it."""
    from .registry import load_registry
    rows = _rows(images, load_registry(root)[WORKFLOW])
    return _append(book, project_id, asset_type, [{'path': row['path'], 'sha256': row['sha256']} for row in rows], by)


def clear(book, project_id, *, asset_type=None, by='user'):
    if (project_id, asset_type) not in current(book):
        raise ValueError('STYLE_REFERENCE_NOT_REGISTERED: nothing to clear for this project and asset type')
    return _append(book, project_id, asset_type, [], by)


def current(book):
    """(project_id, asset_type or None) to its registration in force. A malformed line is an error, never skipped."""
    book, rows = Path(book), {}
    if not book.is_file():
        return rows
    for number, line in enumerate(book.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            valid = set(row) == FIELDS and all(set(image) == {'path', 'sha256'} for image in row['images'])
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError(f'STYLE_REFERENCE_BOOK_INVALID: line {number}')
        key = (row['project_id'], row['asset_type'])
        rows.pop(key, None)
        if row['images']:
            rows[key] = row
    return rows


def _own_choice(brief, root):
    """Why this brief keeps its own look, or None."""
    preferences = brief['workflow_preferences']
    if preferences.get('id') == WORKFLOW:
        return None
    if preferences.get('id'):
        return f"the brief names workflow {preferences['id']}"
    if preferences.get('model_profile'):
        return f"the brief names model_profile {preferences['model_profile']}"
    named = next((key for key in CHOICES if brief.get(key)), None)
    if named or brief.get('prompt_spec', {}).get('style_contract_id'):
        return f"the brief sets {named or 'style_contract_id'}"
    from .styles.project import project_sot
    if brief.get('project_contract_required') or project_sot(brief, root)[0]:
        return 'the project has a Visual SOT contract'
    return None


def bind(brief, root, book):
    """Return ``(brief, note)``; the brief gets the project's references when they apply.

    The note is None when the project has no registration for this brief.
    """
    project = brief.get('project_id')
    if book is None or not project or brief['output_class'] != 'NONPIXEL_IMAGE' or brief['source']['type'] != 'PROMPT':
        return brief, None
    rows = current(book)
    row = rows.get((project, brief['asset_type'])) or rows.get((project, None))
    if row is None:
        return brief, None
    note = {'project_id': project, 'asset_type': row['asset_type'], 'images': row['images'],
            'registered_by': row['by'], 'registered_at': row['at'], 'book': str(Path(book).resolve())}
    reason = _own_choice(brief, root)
    if reason:
        return brief, {**note, 'status': 'NOT_APPLIED', 'reason': reason}
    from .registry import load_registry
    paths = [image['path'] for image in row['images']]
    found = _rows(paths, load_registry(root)[WORKFLOW])
    changed = [str(i['path']) for i, now in zip(row['images'], found) if i['sha256'] != now['sha256']]
    if changed:
        raise ValueError('STYLE_REFERENCE_CHANGED: the registered file is no longer the same image; register it again: '
                         + ', '.join(changed))
    bound = copy.deepcopy(brief)
    bound['source'] = {'type': 'REFERENCE_IMAGE', 'paths': paths[:1], 'references': paths[1:]}
    # Registering the project was the explicit choice of this EXPERIMENTAL workflow.
    bound['workflow_preferences'].update(id=WORKFLOW, allow_experimental=True)
    return bound, {**note, 'status': 'APPLIED', 'reason': f'registered for this project; name another workflow (e.g. '
                                                          f'krea2_base) in the brief to draw without it'}
