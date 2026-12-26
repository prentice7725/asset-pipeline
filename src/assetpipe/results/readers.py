"""Registration of the result_v1 verifiers, one per record kind.

Importing this module registers every reader once. The kind is stated by the caller; inside a
kind the verifier is chosen by what the record itself says (its ``output_class`` or ``kind``
field), never by its file name. A record handed to the wrong kind is reported as unverified.
"""
import json
from pathlib import Path

from .. import results
from ..factory.executor import read_receipt
from .audio import read_audio_run
from .images import read_static_run, read_variant
from .model3d import read_model_run
from .motion import read_motion64
from .nonpixel_motion import read_nonpixel_motion
from .pixel import read_edit_session, read_pixel_run


def _fields(record):
    value = json.loads(Path(record).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def read_still(record, *, resolver, **options):
    """STATIC_RUN: a NONPIXEL_IMAGE or PIXEL_STATIC ``run_manifest.json``."""
    output_class = _fields(record).get('output_class')
    if output_class == 'NONPIXEL_IMAGE':
        return read_static_run(record, resolver=resolver, **options)
    if output_class == 'PIXEL_STATIC':
        return read_pixel_run(record, resolver=resolver, **options)
    raise ValueError('Not a still image run')


def read_pixel64(record, *, resolver, **options):
    """PIXEL64_BUILD: an agent-edit session folder or a Pixel64 ``animation_manifest.json``."""
    if Path(record).is_dir():
        return read_edit_session(record, resolver=resolver, **options)
    if _fields(record).get('kind') == 'PIXEL64_MOTION_ANIMATION':
        return read_motion64(record, resolver=resolver, **options)
    raise ValueError('Not a Pixel64 build')


READERS = {'STATIC_RUN': read_still, 'FACTORY_RECEIPT': read_receipt,
           'PIXEL64_BUILD': read_pixel64, 'VARIANT': read_variant, 'AUDIO_RUN': read_audio_run,
           'MODEL_RUN': read_model_run, 'MOTION_RUN': read_nonpixel_motion}


def register_all():
    """Register every reader that is not registered yet. Safe to call again."""
    for kind, reader in READERS.items():
        if kind not in results._READERS:
            results.register_reader(kind, reader)


def summarize(path, *, kind, resolver, **verification):
    """``results.summarize_run`` with the engine's readers registered."""
    register_all()
    return results.summarize_run(path, kind=kind, resolver=resolver, **verification)


register_all()
