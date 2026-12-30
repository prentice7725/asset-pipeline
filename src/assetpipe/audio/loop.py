"""Find where a track repeats itself and cut that stretch out as a seamless loop. No generation, no randomness."""
import numpy as np

from .bgm import seam_check

METHOD = 'MATCHED_PHRASE'
SETTINGS = {'frames_per_second': 20, 'phrase_seconds': 2.5, 'crossfade_seconds': 0.08, 'min_share_of_track': 0.5,
            'min_seconds': 10.0, 'quiet_below_body_db': 24.0, 'length_weight': 0.15, 'candidates': 30, 'advisory_similarity': 0.7}


def _features(mono, rate, hop):
    """One unit vector per frame: which notes sound, by semitone. Near-silent frames are zero, so silence never matches silence."""
    size = 8192
    count = (len(mono) - size) // hop
    freqs = np.fft.rfftfreq(size, 1 / rate)
    band = (freqs > 80) & (freqs < 4000)
    notes = np.round(12 * np.log2(freqs[band] / 440)).astype(int)
    notes -= notes.min()
    starts = np.flatnonzero(np.r_[True, np.diff(notes) > 0])
    window, result, level = np.hanning(size), np.zeros((count, len(starts))), np.zeros(count)
    for index in range(count):
        frame = mono[index * hop:index * hop + size]
        level[index] = np.sqrt(np.mean(frame ** 2))
        result[index] = np.add.reduceat(np.abs(np.fft.rfft(frame * window))[band], starts)
    result = np.log1p(result)
    result -= result.mean(axis=1, keepdims=True)
    result /= np.linalg.norm(result, axis=1, keepdims=True) + 1e-9
    body = float(np.sqrt(np.mean(mono ** 2)))
    result[level < body * 10 ** (-SETTINGS['quiet_below_body_db'] / 20)] = 0
    return result.astype(np.float32)


def _candidates(features, width, shortest):
    """(score, similarity, start frame, lag), best first: the phrase at start sounds again lag frames later."""
    count, found = len(features), []
    for lag in range(shortest, count - width + 1):
        total = np.cumsum(np.r_[0.0, np.einsum('ij,ij->i', features[:-lag], features[lag:])])
        mean = (total[width:] - total[:-width]) / width
        start = int(np.argmax(mean))
        found.append((float(mean[start]) + SETTINGS['length_weight'] * lag / count, float(mean[start]), start, lag))
    return sorted(found, reverse=True)[:SETTINGS['candidates']]


def _align(mono, start, end, rate, hop):
    """Move the end by up to one frame so that the two waveforms line up."""
    size = rate // 4
    head, tail = mono[start:start + size], mono[max(0, end - hop):end + hop + size]
    if len(head) < size or len(tail) <= size:
        return end
    energy = np.convolve(tail ** 2, np.ones(size), 'valid')
    return max(0, end - hop) + int(np.argmax(np.correlate(tail, head, 'valid') / np.sqrt(energy + 1e-9)))


def _join(samples, start, end, fade):
    """samples[start:end], its last moments crossfaded into what plays right before start."""
    loop = samples[start:end].copy()
    ramp = (np.sin(np.linspace(0, np.pi / 2, fade)) ** 2)[:, None].astype(samples.dtype)
    loop[-fade:] = samples[end - fade:end] * (1 - ramp) + samples[start - fade:start] * ramp
    return loop


def find_loop(samples, rate):
    """(loop samples, report) for float samples shaped (frames, channels)."""
    seconds = len(samples) / rate
    shortest = max(SETTINGS['min_seconds'], seconds * SETTINGS['min_share_of_track'])
    if seconds < shortest + SETTINGS['phrase_seconds'] + 1:
        raise ValueError(f'BGM_LOOP_TOO_SHORT: {seconds:.1f} s is too short to hold a loop of at least {shortest:.0f} s')
    mono, hop, fade = samples.mean(axis=1), rate // SETTINGS['frames_per_second'], int(rate * SETTINGS['crossfade_seconds'])
    width = int(SETTINGS['phrase_seconds'] * SETTINGS['frames_per_second'])
    candidates = _candidates(_features(mono, rate, hop), width, int(np.ceil(shortest * SETTINGS['frames_per_second'])) + 1)
    if not candidates or candidates[0][1] <= 0:
        raise ValueError('BGM_LOOP_NOT_FOUND: no part of this track sounds like a later part')
    best = None
    for tried, (_, similarity, frame, lag) in enumerate(candidates, 1):
        middle = (frame + width // 2) * hop
        length = _align(mono, middle, middle + lag * hop, rate, hop) - middle
        # The whole phrase matches, so the cut may sit anywhere inside it: take the steadiest point.
        for offset in range(2, width, 2):
            start = (frame + offset) * hop
            if start + length > len(samples):
                break
            loop = _join(samples, start, start + length, fade)
            seam = seam_check(loop, rate)
            rank = (len(seam['reasons']), abs(seam['edge_level_difference_db']))
            if best is None or rank < best[0]:
                best = rank, loop, start, length, similarity, tried
        if best and best[0][0] == 0:
            break
    if best is None:
        raise ValueError('BGM_LOOP_NOT_FOUND: no usable cut')
    _, loop, start, length, similarity, tried = best
    return loop, {'method': METHOD, 'settings': SETTINGS, 'source_start_sample': start, 'source_end_sample': start + length,
                  'source_start_seconds': start / rate, 'source_end_seconds': (start + length) / rate,
                  'source_duration_seconds': seconds, 'similarity': round(similarity, 3), 'candidates_tried': tried}
