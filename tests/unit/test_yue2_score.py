"""YuE2 native score transfer (Vocal melody -> Ins) on a real planner score and on synthetic edge cases."""
from pathlib import Path
import pytest
from assetpipe.audio.yue2_score import ScoreError, parse, section_lyrics, vocal_to_instrumental, window_score

ROOT = Path(__file__).resolve().parents[2]
PLANNED = (ROOT / 'tests/fixtures/yue2_native_score_instrumental_prompt.abc').read_text(encoding='utf-8')
WITH_INTRO = (ROOT / 'tests/fixtures/yue2_native_score_with_intro.abc').read_text(encoding='utf-8')
HEADER = 'X:1\nT:\nM:4/4\nL:1/32\nQ:1/4=100\nV: Vocal clef=treble name="Vocal Melody" snm="Vocal"\nV: Ins clef=treble name="Ins Melody" snm="Inst."\n'


def score(key, vocal, ins, comment='% verse'):
    return HEADER + f'K:{key}\n{comment}\nV: Vocal\n{vocal}\nV: Ins\n{ins}\n'


def test_planner_writes_vocal_notes_even_for_an_instrumental_prompt():
    # Captured from YuE2GenerateABC with "Instrumental, no vocals" and tag-only lyrics: the chorus is sung.
    assert len(parse(PLANNED).voices['Vocal'].notes) == 15


def test_transfer_moves_every_vocal_note_and_keeps_the_rest():
    source = parse(PLANNED)
    converted, record = vocal_to_instrumental(PLANNED)
    target = parse(converted)
    assert target.voices['Vocal'].notes == []
    assert all(note in target.voices['Ins'].notes for note in source.voices['Vocal'].notes)
    assert record['vocal_notes_before'] == 15 and record['ins_notes_after'] == 15 + 74
    assert target.voices['Ins'].bars == source.voices['Ins'].bars and target.bpm == 86
    assert [c for c in converted.splitlines() if c.startswith('%')] == ['% intro', '% chorus']
    assert converted.splitlines()[:8] == PLANNED.splitlines()[:8]


def test_overlap_gives_way_to_the_melody_and_is_recorded():
    converted, record = vocal_to_instrumental(score('C', '"C"z8c16z8|', 'C32|'))
    ins = parse(converted).voices['Ins'].notes
    assert ins == [[0, 60, 8], [8, 72, 16], [24, 60, 8]]
    assert record['affected_ins_notes'] == [{'ins_note': 0, 'onset': 0, 'pitch': 60, 'length': 32, 'kept': [[0, 8], [24, 8]]}]
    assert parse(converted).voices['Vocal'].chords == [(0, 'C')]


def test_accidentals_and_ties_across_bars_keep_their_pitch():
    # F# in a flat key, tied over the barline; the next bar's F is natural again.
    source = score('F', 'z24^F8-|F8 F8 _B16|', 'Z|Z|')
    converted, _ = vocal_to_instrumental(source)
    assert parse(converted).voices['Ins'].notes == parse(source).voices['Vocal'].notes == [[24, 66, 16], [40, 65, 8], [48, 70, 16]]


def test_unsupported_notation_fails_closed():
    with pytest.raises(ScoreError, match='YUE2_SCORE_INVALID'):
        vocal_to_instrumental(score('C', 'z16[K:G]z16|', 'Z|'))
    with pytest.raises(ScoreError, match='measure holds'):
        vocal_to_instrumental(score('C', 'c8|', 'Z|'))
    with pytest.raises(ScoreError):
        vocal_to_instrumental('X:1\nT:\nplain text')


def test_section_lyrics_give_structure_without_words():
    assert section_lyrics(10, loop=True) == '[Verse]\n\n[Chorus]'
    loop = section_lyrics(60, loop=True).split('\n\n')
    assert len(loop) == 7 and '[Intro]' not in loop and '[Outro]' not in loop
    once = section_lyrics(60, loop=False).split('\n\n')
    assert once[0] == '[Intro]' and once[-1] == '[Outro]'


def test_loop_window_starts_after_the_intro_and_covers_the_request():
    converted, _ = vocal_to_instrumental(WITH_INTRO)
    windowed, record = window_score(converted, 30, skip_intro=True)
    assert (record['first_bar'], record['end_bar'], record['planned_bars']) == (4, 15, 37) and record['skipped_intro']
    assert 30 <= record['window_seconds'] < 30 + 60 * 4 / 85  # whole bars, at most one bar over
    lines = windowed.splitlines()
    assert lines[8] == '% verse' and '% intro' not in lines
    source = parse(converted)
    t0 = source.voices['Ins'].bars[4][0]
    expected = [[s - t0, p, d] for s, p, d in source.voices['Ins'].notes if t0 <= s and s + d <= source.voices['Ins'].bars[15][0]]
    assert all(n in parse(windowed).voices['Ins'].notes for n in expected)
    once, record = window_score(converted, 30, skip_intro=False)
    assert record['first_bar'] == 0 and once.splitlines()[8] == '% intro'
    assert window_score(converted, 200, skip_intro=True) == (converted, {**window_score(converted, 200, skip_intro=True)[1], 'method': 'NONE'})


def test_window_keeps_ties_and_chords_on_held_notes():
    text = score('C', '"C"c16"G"c16-|c16z16|"F"z32|', 'Z|Z|Z|')
    cut, record = window_score(text, 60 * 4 / 100, skip_intro=False)  # one bar at 100 BPM
    assert record['end_bar'] == 1
    assert parse(cut).voices['Vocal'].notes == [[0, 72, 16], [16, 72, 16]]
    assert parse(cut).voices['Vocal'].chords == [(0, 'C'), (16, 'G')]
    moved, _ = vocal_to_instrumental(score('C', '"C"c32-|"G"c16"Am"z16|', 'Z|Z|'))
    assert parse(moved).voices['Ins'].notes == [[0, 72, 48]] and [c for _, c in parse(moved).voices['Vocal'].chords] == ['C', 'G', 'Am']
