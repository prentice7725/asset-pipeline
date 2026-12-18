"""YuE2 native two-voice ABC: read note events and move the Vocal melody into the Ins voice.

YuE2 is a song model. Its planner (YuE2GenerateABC) writes a Vocal and an Ins voice even when the
style says "instrumental" and the lyrics hold only section tags, and the renderer sings whatever
stands in Vocal. The YuE2 authors' instrumental workflow (multimodal-art-projection/YuE,
skills/yue2-music/instrumental, commit 0495110) therefore keeps the planner's score, moves every
Vocal note to Ins, lets Ins notes that overlap the melody yield to it, keeps the chords, and renders
the revised score with tag-only lyrics. This is an independent implementation of that rule.

Unsupported notation fails closed: the run stops before audio is rendered.
"""
import math
import re
from dataclasses import dataclass, field

VOICES = ('Vocal', 'Ins')
VOICE_HEADERS = ('V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
                 'V: Ins clef=treble name="Ins Melody" snm="Inst."')
# Note lengths in L: units that the native scores use; others are written as tied pieces.
DURATIONS = (48, 32, 24, 16, 12, 8, 6, 4, 3, 2, 1)
NATURAL = dict(zip('CDEFGAB', (0, 2, 4, 5, 7, 9, 11)))
FIFTHS = {**dict(zip(('Cb', 'Gb', 'Db', 'Ab', 'Eb', 'Bb', 'F', 'C', 'G', 'D', 'A', 'E', 'B', 'F#', 'C#'), range(-7, 8))),
          **dict(zip(('Abm', 'Ebm', 'Bbm', 'Fm', 'Cm', 'Gm', 'Dm', 'Am', 'Em', 'Bm', 'F#m', 'C#m', 'G#m', 'D#m', 'A#m'),
                     range(-7, 8)))}
TOKEN = re.compile(r'"(?P<chord>[^"\n]*)"|(?P<inline>\[[A-Za-z]:[^\]\n]*\])|'
                   r"(?P<acc>\^\^|__|\^|_|=)?(?P<note>[A-Ga-gz])(?P<oct>[,']*)(?P<dur>[0-9]*)(?P<tie>-?)")
ALTERATION = {'=': 0, '_': -1, '__': -2, '^': 1, '^^': 2}


class ScoreError(ValueError):
    """The planner's score uses notation this converter does not support, or a check failed."""


def _fail(condition, message):
    if condition:
        raise ScoreError(f'YUE2_SCORE_INVALID: {message}')


def key_alterations(key):
    _fail(key not in FIFTHS, f'unsupported key {key!r}')
    count = FIFTHS[key]
    result = dict.fromkeys(NATURAL, 0)
    for letter in ('FCGDAEB' if count > 0 else 'BEADGCF')[:abs(count)]:
        result[letter] = 1 if count > 0 else -1
    return result


def _meter(text):
    match = re.fullmatch(r'([1-9][0-9]*)/([1-9][0-9]*)', text.strip())
    _fail(match is None, f'unsupported meter {text!r}')
    return int(match.group(1)), int(match.group(2))


@dataclass
class Voice:
    meter: tuple
    key: str
    time: int = 0
    notes: list = field(default_factory=list)    # [start, midi, length] in L: units, ties merged
    chords: list = field(default_factory=list)   # (time, symbol)
    bars: list = field(default_factory=list)     # (start, length, meter, key)
    pending: tuple = None                        # (midi, written) of a note tied into the next one


@dataclass
class Score:
    header: list
    unit_denominator: int
    bpm: int
    voices: dict
    groups: list    # {'comments': [...], 'fields': {voice: [...]}, 'bars': {voice: [bar, ...]}}

    @property
    def nominal_seconds(self):
        quarters = self.voices['Ins'].time * 4 / self.unit_denominator
        return quarters * 60 / self.bpm


def _bar_length(meter, denominator):
    n, d = meter
    units = n * denominator
    _fail(units % d, f'meter {n}/{d} does not divide L:1/{denominator}')
    return units // d


def _parse_bar(body, voice, denominator, context):
    length = _bar_length(voice.meter, denominator)
    start, offset, local = voice.time, 0, {}
    base = key_alterations(voice.key)
    if body == 'Z':
        _fail(voice.pending is not None, f'{context}: tie enters a full-measure rest')
        offset = length
    cursor = 0 if body != 'Z' else len(body)
    while cursor < len(body):
        if body[cursor].isspace():
            cursor += 1
            continue
        match = TOKEN.match(body, cursor)
        _fail(match is None, f'{context}: unsupported token at {body[cursor:cursor + 24]!r}')
        cursor = match.end()
        _fail(match.group('inline') is not None, f'{context}: inline fields are not supported')
        _fail(offset >= length, f'{context}: event after the measure end')
        if match.group('chord') is not None:
            voice.chords.append((start + offset, match.group('chord')))
            continue
        note, acc, octave, tie = match.group('note', 'acc', 'oct', 'tie')
        units = int(match.group('dur') or '1')
        _fail(units <= 0 or offset + units > length, f'{context}: note length exceeds the measure')
        _fail(',' in octave and "'" in octave, f'{context}: mixed octave marks')
        if note == 'z':
            _fail(bool(acc or octave or tie), f'{context}: marked rest')
            _fail(voice.pending is not None, f'{context}: tie enters a rest')
        else:
            letter = note.upper()
            written = 60 + NATURAL[letter] + (12 if note.islower() else 0) + 12 * (octave.count("'") - octave.count(','))
            alteration = local.get(letter, base[letter])
            if acc:
                alteration = ALTERATION[acc]
                local[letter] = alteration   # native scores carry accidentals by letter, across octaves
            pitch = written + alteration
            if voice.pending is not None:
                old_pitch, old_written = voice.pending
                if not acc and written == old_written:
                    pitch = old_pitch   # an unmarked tied continuation keeps its pitch
                _fail(pitch != old_pitch, f'{context}: tie changes pitch')
                voice.notes[-1][2] += units
            else:
                _fail(not 0 <= pitch <= 127, f'{context}: pitch outside MIDI range')
                voice.notes.append([start + offset, pitch, units])
            voice.pending = (pitch, written) if tie else None
        offset += units
    _fail(offset != length, f'{context}: measure holds {offset} units, meter needs {length}')
    voice.bars.append((start, length, voice.meter, voice.key))
    voice.time += length


def parse(text):
    """Parse a native YuE2 score; anything outside the native layout raises ScoreError."""
    _fail(not isinstance(text, str) or not text.strip(), 'empty score')
    lines = text.strip().splitlines()
    _fail(len(lines) < 12 or lines[0] != 'X:1' or not lines[1].startswith('T:'), 'missing native X:/T: header')
    _fail(not lines[2].startswith('M:'), 'missing M: header')
    unit = re.fullmatch(r'L:1/([1-9][0-9]*)', lines[3])
    tempo = re.fullmatch(r'Q:1/4=([1-9][0-9]*)', lines[4])
    _fail(unit is None or tempo is None, 'expected L:1/<n> and Q:1/4=<bpm> headers')
    _fail(tuple(lines[5:7]) != VOICE_HEADERS, 'expected the native Vocal and Ins voice definitions')
    _fail(not lines[7].startswith('K:'), 'missing K: header')
    denominator, key, meter = int(unit.group(1)), lines[7][2:].strip(), _meter(lines[2][2:])
    key_alterations(key)
    voices = {name: Voice(meter, key) for name in VOICES}
    groups, cursor = [], 8
    while cursor < len(lines):
        group = {'comments': [], 'fields': {}, 'bars': {}}
        while cursor < len(lines) and lines[cursor].startswith('%'):
            group['comments'].append(lines[cursor])
            cursor += 1
        _fail(cursor == len(lines), 'section comment without music')
        for name in VOICES:
            context = f'group {len(groups) + 1}, {name}'
            _fail(lines[cursor] != f'V: {name}', f'{context}: expected V: {name}')
            cursor += 1
            fields = group['fields'][name] = []
            while cursor < len(lines) and lines[cursor].startswith(('M:', 'K:')):
                kind, value = lines[cursor].split(':', 1)
                if kind == 'M':
                    voices[name].meter = _meter(value)
                else:
                    key_alterations(value.strip())
                    voices[name].key = value.strip()
                fields.append(lines[cursor])
                cursor += 1
            _fail(cursor >= len(lines) or not lines[cursor].endswith('|'), f'{context}: music line must end with |')
            bars = []
            for bar in lines[cursor][:-1].split('|'):
                bar = bar.strip()
                _fail(not bar, f'{context}: empty measure or repeat barline')
                rest = re.fullmatch(r'Z([2-9])?', bar)
                bars.extend(['Z'] * int(rest.group(1) or 1) if rest else [bar])
            cursor += 1
            for bar in bars:
                _parse_bar(bar, voices[name], denominator, f'{context}, bar {len(voices[name].bars) + 1}')
            group['bars'][name] = bars
        _fail(len(group['bars']['Vocal']) != len(group['bars']['Ins']), f'group {len(groups) + 1}: voices differ in measures')
        groups.append(group)
    for name, voice in voices.items():
        _fail(voice.pending is not None, f'{name}: unresolved tie at the end')
    _fail(voices['Vocal'].bars != voices['Ins'].bars, 'voice meter/key grids differ')
    _fail(bool(voices['Ins'].chords), 'chord symbols belong in Vocal')
    return Score(lines[:8], denominator, int(tempo.group(1)), voices, groups)


def _subtract(start, length, occupied):
    pieces = [(start, start + length)]
    for left, right in occupied:
        pieces = [part for a, b in pieces
                  for part in ([(a, b)] if right <= a or left >= b else
                               [p for p in ((a, left), (right, b)) if p[0] < p[1]])]
    return pieces


def _spell(midi, base, local, sharps):
    """Write one pitch, adding an accidental only when the bar's current state needs one."""
    pitch_class = midi % 12
    candidates = [(letter, alt) for letter, natural in NATURAL.items() for alt in (0, 1, -1)
                  if (natural + alt) % 12 == pitch_class]
    plain = [c for c in candidates if local.get(c[0], base[c[0]]) == c[1]]
    if plain:
        letter, alt = plain[0]
        mark = ''
    else:
        letter, alt = sorted(candidates, key=lambda c: (c[1] != 0, c[1] != (1 if sharps else -1)))[0]
        mark = {0: '=', 1: '^', -1: '_'}[alt]
        local[letter] = alt
    octave = (midi - alt - NATURAL[letter] - 60) // 12
    name = letter.lower() + "'" * (octave - 1) if octave >= 1 else letter + ',' * -octave
    return mark + name


def _pieces(units):
    result = []
    while units:
        part = next(d for d in DURATIONS if d <= units)
        result.append(part)
        units -= part
    return result


def _write_bar(bar, notes, chords):
    """notes: (offset, midi, length, tied_out) inside the bar; chords: (offset, symbol)."""
    start, length, _, key = bar
    if not notes and not chords:
        return 'Z'
    base, local, sharps = key_alterations(key), {}, FIFTHS[key] >= 0
    marks = sorted(o for o, _ in chords)
    split = []
    for onset, midi, units, tied in notes:   # a chord inside a held note: write the note as tied pieces
        edges = [onset, *[m for m in marks if onset < m < onset + units], onset + units]
        split += [(a, midi, b - a, tied if b == onset + units else True) for a, b in zip(edges, edges[1:])]
    notes = split
    cuts = sorted({0, length, *(o for o, _ in chords), *(o for o, *_ in notes), *(o + n for o, _, n, _ in notes)})
    by_onset = {o: (midi, n, tied) for o, midi, n, tied in notes}
    labels = dict(chords)
    out, cursor = [], 0
    while cursor < length:
        if cursor in labels:
            out.append(f'"{labels[cursor]}"')
        if cursor in by_onset:
            midi, units, tied = by_onset[cursor]
            parts = _pieces(units)
            for index, part in enumerate(parts):
                tie = '-' if index < len(parts) - 1 or tied else ''
                out.append(f'{_spell(midi, base, local, sharps)}{part}{tie}')
            cursor += units
            continue
        stop = next(c for c in cuts if c > cursor)
        out.extend(f'z{part}' for part in _pieces(stop - cursor))
        cursor = stop
    return ''.join(out)


def _voice_bars(bars, notes, chords):
    result = []
    for bar in bars:
        start, length = bar[0], bar[1]
        inside = []
        for onset, midi, units in notes:
            a, b = max(onset, start), min(onset + units, start + length)
            if a < b:
                inside.append((a - start, midi, b - a, onset + units > start + length))
        marks = [(t - start, s) for t, s in chords if start <= t < start + length]
        result.append(_write_bar(bar, inside, marks))
    return result


def _harmony(chords):
    result = []
    for event in chords:
        if not result or result[-1][1] != event[1]:
            result.append(event)
    return result


def vocal_to_instrumental(text):
    """Return (converted_text, transfer_record). The record lists every shortened Ins note."""
    source = parse(text)
    vocal, ins = source.voices['Vocal'], source.voices['Ins']
    _fail(not vocal.notes and not ins.notes, 'the score has no sounding notes')
    occupied = [(start, start + units) for start, _, units in vocal.notes]
    merged = [list(note) for note in vocal.notes]
    affected, unchanged = [], 0
    for index, (start, midi, units) in enumerate(ins.notes):
        pieces = _subtract(start, units, occupied)
        if pieces == [(start, start + units)]:
            unchanged += 1
        else:
            affected.append({'ins_note': index, 'onset': start, 'pitch': midi, 'length': units,
                             'kept': [[a, b - a] for a, b in pieces]})
        merged.extend([a, midi, b - a] for a, b in pieces)
    merged.sort()
    for left, right in zip(merged, merged[1:]):
        _fail(left[0] + left[2] > right[0], 'the merged melody is not monophonic')
    bars = vocal.bars
    lines, index = list(source.header), 0
    for group in source.groups:
        count = len(group['bars']['Vocal'])
        chunk = bars[index:index + count]
        index += count
        lines.extend(group['comments'])
        for name, rows in (('Vocal', _voice_bars(chunk, [], vocal.chords)), ('Ins', _voice_bars(chunk, merged, []))):
            lines.append(f'V: {name}')
            lines.extend(group['fields'][name])
            lines.append('|'.join(rows) + '|')
    converted = '\n'.join(lines) + '\n'
    target = parse(converted)
    _fail(target.voices['Vocal'].notes != [], 'Vocal still has notes after the transfer')
    _fail(target.voices['Ins'].notes != merged, 'the transfer changed note events')
    _fail(target.voices['Ins'].bars != ins.bars or target.bpm != source.bpm, 'the transfer changed meter, key or tempo')
    _fail(_harmony(target.voices['Vocal'].chords) != _harmony(vocal.chords), 'the transfer changed the chords')
    record = {'method': 'VOCAL_TO_INS', 'reference': 'multimodal-art-projection/YuE skills/yue2-music/instrumental@0495110',
              'overlap_policy': 'VOCAL_PRIORITY', 'vocal_notes_before': len(vocal.notes), 'vocal_notes_after': 0,
              'ins_notes_before': len(ins.notes), 'ins_notes_unchanged': unchanged, 'ins_notes_after': len(merged),
              'affected_ins_notes': affected, 'chords': len(_harmony(vocal.chords)), 'bpm': source.bpm,
              'bars': len(bars), 'nominal_seconds': round(source.nominal_seconds, 3)}
    return converted, record


def _clip(notes, t0, t1):
    return [[max(s, t0) - t0, midi, min(s + n, t1) - max(s, t0)] for s, midi, n in notes if s < t1 and s + n > t0]


def window_score(text, seconds, *, skip_intro):
    """Keep whole bars covering `seconds`, starting after the intro for loops. Returns (text, record).

    The planner decides the song length from its own structure (a 4-tag plan ran 104 s), while the
    renderer stops at max_duration. Cutting the plan to the bars that will be heard keeps the rendered
    span a planned stretch of music instead of whatever the cap leaves, and a loop starts in its body.
    """
    source = parse(text)
    bars = source.voices['Vocal'].bars
    unit_seconds = 60 * 4 / (source.bpm * source.unit_denominator)
    starts, index = [], 0
    for group in source.groups:
        starts.append((index, [c.lstrip('%').strip().lower() for c in group['comments']]))
        index += len(group['bars']['Vocal'])

    def span(first):
        total, last = 0.0, first
        while last < len(bars) and total < seconds:
            total += bars[last][1] * unit_seconds
            last += 1
        return last, total

    first = 0
    if skip_intro:
        body = next((i for i, labels in starts if labels and not any(l.startswith('intro') for l in labels)), 0)
        if span(body)[1] >= seconds:
            first = body
    last, total = span(first)
    record = {'method': 'BAR_WINDOW', 'requested_seconds': seconds, 'first_bar': first, 'end_bar': last,
              'planned_bars': len(bars), 'window_seconds': round(total, 3),
              'planned_seconds': round(source.nominal_seconds, 3), 'skipped_intro': first > 0}
    if first == 0 and last == len(bars):
        return text, {**record, 'method': 'NONE'}
    t0, t1 = bars[first][0], bars[last - 1][0] + bars[last - 1][1]
    window = [(s - t0, n, meter, key) for s, n, meter, key in bars[first:last]]
    header = list(source.header)
    header[2], header[7] = f'M:{window[0][2][0]}/{window[0][2][1]}', f'K:{window[0][3]}'
    lines, index = header, 0
    voices = {name: (_clip(v.notes, t0, t1), [(t - t0, c) for t, c in v.chords if t0 <= t < t1])
              for name, v in source.voices.items()}
    for group in source.groups:
        count = len(group['bars']['Vocal'])
        keep = [i - first for i in range(index, index + count) if first <= i < last]
        index += count
        if not keep:
            continue
        lines.extend(group['comments'])
        for name in VOICES:
            lines.append(f'V: {name}')
            lines.extend(group['fields'][name])
            lines.append('|'.join(_voice_bars([window[i] for i in keep], *voices[name])) + '|')
    result = '\n'.join(lines) + '\n'
    target = parse(result)
    for name in VOICES:
        _fail(target.voices[name].notes != voices[name][0], f'the window changed {name} notes')
        _fail(_harmony(target.voices[name].chords) != _harmony(voices[name][1]), 'the window changed the chords')
    _fail(target.bpm != source.bpm or len(target.voices['Ins'].bars) != last - first, 'the window changed tempo or bars')
    return result, record


def section_lyrics(duration_seconds, *, loop):
    """Tag-only lyrics for an instrumental: structure without sung words (about 9 s per tag)."""
    count = max(2, math.ceil(duration_seconds / 9))
    body = ['[Verse]' if i % 2 == 0 else '[Chorus]' for i in range(count)]
    if not loop and count >= 3:
        body[0], body[-1] = '[Intro]', '[Outro]'
    return '\n\n'.join(body)
