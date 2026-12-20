"""One adoption ledger: a person's decision holds for the exact bytes it was made on."""
import json

import pytest

from assetpipe import adoption
from assetpipe.cli import main


def run_with_file(tmp_path, data=b'pixels'):
    run = tmp_path / 'runs' / 'r1'
    (run / 'out').mkdir(parents=True)
    (run / 'run_manifest.json').write_text('{"status": "CANDIDATE_READY_REVIEW_REQUIRED"}', encoding='utf-8')
    file = run / 'out' / 'final.png'
    file.write_bytes(data)
    return run, file


def test_decisions_are_appended_and_the_latest_wins(tmp_path):
    run, file = run_with_file(tmp_path)
    ledger = tmp_path / 'adoptions.jsonl'
    assert adoption.decision_for(ledger, file) == 'CANDIDATE'
    first = adoption.decide(ledger, file, 'ADOPTED', reason='reads well at 1x')
    assert first['run'] == str(run.resolve()) and first['run_record'].endswith('run_manifest.json')
    assert first['by'] == 'user' and len(first['run_record_sha256']) == 64
    assert adoption.decision_for(ledger, file) == 'ADOPTED'
    adoption.decide(ledger, file, 'REJECTED', reason='palette clashes', by='artist')
    assert adoption.decision_for(ledger, file) == 'REJECTED'
    assert [row['decision'] for row in adoption.entries(ledger)] == ['ADOPTED', 'REJECTED']


def test_a_changed_file_is_a_candidate_again(tmp_path):
    _, file = run_with_file(tmp_path)
    ledger = tmp_path / 'adoptions.jsonl'
    adoption.decide(ledger, file, 'ADOPTED', reason='ok')
    file.write_bytes(b'pixels!')
    assert adoption.decision_for(ledger, file) == 'CANDIDATE'


@pytest.mark.parametrize('change', [{'reason': ' '}, {'by': ''}, {'decision': 'APPROVED'}])
def test_a_decision_needs_a_reason_a_person_and_a_known_value(tmp_path, change):
    _, file = run_with_file(tmp_path)
    ledger = tmp_path / 'adoptions.jsonl'
    values = {'decision': 'ADOPTED', 'reason': 'ok', 'by': 'user', **change}
    with pytest.raises(ValueError):
        adoption.decide(ledger, file, values.pop('decision'), **values)
    assert not ledger.exists()


def test_a_malformed_ledger_line_is_an_error_not_skipped(tmp_path):
    _, file = run_with_file(tmp_path)
    ledger = tmp_path / 'adoptions.jsonl'
    adoption.decide(ledger, file, 'ADOPTED', reason='ok')
    with ledger.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'decision': 'ADOPTED', 'sha256': 'x'}) + '\n')
    with pytest.raises(ValueError, match='ADOPTION_LEDGER_INVALID: line 2'):
        adoption.decisions(ledger)


def test_cli_adopt_reject_and_list(tmp_path, capsys):
    _, file = run_with_file(tmp_path)
    ledger = tmp_path / 'book.jsonl'
    assert main(['--root', str(tmp_path), 'adopt', str(file), '--reason', 'good', '--ledger', str(ledger)]) == 0
    assert main(['--root', str(tmp_path), 'reject', str(file), '--reason', 'second look', '--ledger', str(ledger)]) == 0
    capsys.readouterr()
    assert main(['--root', str(tmp_path), 'adoptions', '--ledger', str(ledger)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [row['decision'] for row in listed] == ['ADOPTED', 'REJECTED']
    # Without --ledger the decision goes to the one shared ledger under the root.
    assert main(['--root', str(tmp_path), 'adopt', str(file), '--reason', 'good']) == 0
    assert adoption.decision_for(tmp_path / adoption.DEFAULT, file) == 'ADOPTED'

