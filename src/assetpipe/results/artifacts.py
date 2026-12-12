"""Artifact rows and role-based selection for result_v1.

Selection is by verified role, explicit identifier or named bundle only. Directory order and
file extensions are never consulted, and nothing here writes to disk.
"""
import hashlib

from .state import ROLES, USAGES, reason, validate_artifact

SELECTABLE = ('CANDIDATE', 'APPROVED_FOR_SCOPE')
MULTIPLE = ('FRAME',)  # roles that may repeat inside one bundle
STAGE = 'ARTIFACT_SELECTION'


class ArtifactError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _measure(path, resolver, within):
    """Resolve ``path`` inside the configured roots and one allowed folder, then hash it."""
    try:
        resolved = resolver(path, strict=False)
    except ValueError:
        raise ArtifactError('OUTSIDE_ROOT') from None
    folders = []
    for folder in within or ():
        try:
            folders.append(resolver(folder, strict=False))
        except ValueError:
            raise ArtifactError('OUTSIDE_ROOT') from None
    if not any(resolved != folder and resolved.is_relative_to(folder) for folder in folders):
        raise ArtifactError('OUTSIDE_RUN')
    if not resolved.is_file():
        raise ArtifactError('MISSING_FILE')
    digest = hashlib.sha256()
    size = 0
    try:
        with resolved.open('rb') as stream:
            for block in iter(lambda: stream.read(1 << 20), b''):
                digest.update(block)
                size += len(block)
    except OSError:
        raise ArtifactError('MISSING_FILE') from None
    return resolved, digest.hexdigest(), size


def describe(id, role, path, usage, *, resolver, within, bundle_id=None, expected_sha256=None):
    """Build one artifact row from the file as it is now.

    Without ``expected_sha256`` the hash is a current measurement, not proof of a past match.
    """
    resolved, sha256, size = _measure(path, resolver, within)
    if expected_sha256 is not None and sha256 != expected_sha256:
        raise ArtifactError('HASH_MISMATCH')
    row = {'id': id, 'role': role, 'path': str(resolved), 'sha256': sha256, 'bytes': size,
           'usage': usage, 'bundle_id': bundle_id}
    try:
        validate_artifact(row)
    except ValueError:
        raise ArtifactError('INVALID_ARTIFACT') from None
    return row


def _verify(row, resolver, within):
    _, sha256, size = _measure(row['path'], resolver, within)
    if size != row['bytes']:
        raise ArtifactError('SIZE_MISMATCH')
    if sha256 != row['sha256']:
        raise ArtifactError('HASH_MISMATCH')
    return dict(row)


def _select(items, requested_role, resolver, within, artifact_id, bundle_id, usages):
    if not isinstance(items, (list, tuple)):
        raise ArtifactError('INVALID_ARTIFACT')
    for row in items:
        try:
            validate_artifact(row)
        except ValueError:
            raise ArtifactError('INVALID_ARTIFACT') from None
    if len({row['id'] for row in items}) != len(items):
        raise ArtifactError('DUPLICATE_ARTIFACT_ID')
    single = isinstance(requested_role, str)
    roles = [requested_role] if single else requested_role
    if (not isinstance(roles, (list, tuple)) or not roles or len(set(roles)) != len(roles)
            or any(not isinstance(role, str) or role not in ROLES for role in roles)
            or not isinstance(usages, (list, tuple)) or not usages
            or any(usage not in USAGES for usage in usages)
            or any(value is not None and (not isinstance(value, str) or not value)
                   for value in (artifact_id, bundle_id))
            or (not single and (bundle_id is None or artifact_id is not None))):
        raise ArtifactError('INVALID_REQUEST')
    pool = [row for row in items if row['usage'] in usages
            and (bundle_id is None or row['bundle_id'] == bundle_id)]
    chosen = []
    for role in roles:
        matches = [row for row in pool if row['role'] == role
                   and (artifact_id is None or row['id'] == artifact_id)]
        if not matches:
            raise ArtifactError('MISSING_ARTIFACT' if single else 'INCOMPLETE_BUNDLE')
        if len(matches) > 1 and (single or role not in MULTIPLE):
            raise ArtifactError('AMBIGUOUS_ARTIFACT')
        # Repeated bundle roles are ordered by their explicit identifiers, not by input order.
        chosen.extend(sorted(matches, key=lambda row: row['id']))
    return [_verify(row, resolver, within) for row in chosen]


def select_artifacts(items, requested_role, *, resolver, within, artifact_id=None, bundle_id=None,
                     usages=SELECTABLE):
    """Return ``{'artifacts': [...], 'blocked_reason': None}`` or an empty, blocked selection.

    ``requested_role`` is one role, or a list of roles together with ``bundle_id``. Every row in
    ``items`` must be well formed; each selected file must sit under ``within`` (the run folder
    or a verified delivery folder) inside the resolver roots and match its recorded size and
    hash. Any violation empties the whole selection.
    """
    try:
        return {'artifacts': _select(items, requested_role, resolver, within, artifact_id, bundle_id, usages),
                'blocked_reason': None}
    except ArtifactError as error:
        return {'artifacts': [], 'blocked_reason': reason(error.code, STAGE)}
