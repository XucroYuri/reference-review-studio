"""Recognize old undo records where the persisted rating resolves their meaning."""
from collections import defaultdict
import json

ABSENT = (None, None, None)
UNKNOWN = object()


def rating_values(row, *, previous=False):
    prefix = 'previous_' if previous else ''
    score = row.get(prefix + 'score')
    state = row.get(prefix + 'state')
    decision = row.get(prefix + 'decision')
    if decision in ('yes', 'no', 'pending'):
        if prefix + 'score' not in row:
            score = {'yes': 1, 'no': 0, 'pending': None}[decision]
        if prefix + 'state' not in row:
            state = 'rated' if score is not None else 'pending'
    return score, row.get(prefix + 'note'), state


def _observed_rating(history, index, current):
    if index == len(history) - 1:
        return current
    # Grouped writes preserve the exact prior rating. Legacy rows only have score/note/state.
    snapshot = history[index + 1].get('previous_row')
    if snapshot is not None:
        try:
            return json.loads(snapshot)
        except (TypeError, ValueError):
            pass
    return UNKNOWN


def annotate_legacy_undo(changes, ratings):
    """Mark proven legacy undo pairs in place and flag unresolved reversible transitions."""
    histories = defaultdict(list)
    for row in changes:
        histories[row['item'], row.get('dimension', 'likeness')].append(row)
    updated = []
    for (item, dimension), history in histories.items():
        for index in range(len(history) - 1, 0, -1):
            event, before = history[index], history[index - 1]
            if (event.get('action_id') or event.get('previous_row') is not None or event.get('recheck')
                    or event.get('undo_of') or event.get('undone_by') or 'legacy_ambiguous' in event
                    or before.get('undone_by') or before.get('undo_of')):
                continue
            score, note, state = rating_values(before, previous=True)
            restored = (score, note or '', state or 'pending')
            if restored != rating_values(event) or rating_values(before) != rating_values(event, previous=True):
                continue
            observed = _observed_rating(history, index, ratings.get(item, {}).get(dimension))
            expected_absent = (score, note, state) == ABSENT
            if expected_absent and isinstance(observed, dict) and rating_values(observed) == restored:
                # A legacy undo deleted the rating, while an explicit pending judgment left a row.
                continue
            confirmed = expected_absent and observed is None
            original = history[index - 2] if index >= 2 else {}
            owner = original.get('reviewer')
            if (not expected_absent and owner and rating_values(original) == restored and isinstance(observed, dict)
                    and rating_values(observed) == restored
                    and (not observed.get('updated') or not event.get('updated') or observed['updated'] == event['updated'])):
                if observed.get('reviewer') == owner and event.get('reviewer') != owner:
                    confirmed = True
                elif observed.get('reviewer') == event.get('reviewer') and event.get('reviewer') != owner:
                    # Old undo would have restored the original reviewer's name.
                    continue
            if confirmed and event.get('id') and before.get('id'):
                event['undo_of'] = before['id']
                before['undone_by'] = event['id']
                updated.append(before)
            else:
                event['legacy_ambiguous'] = True
            updated.append(event)
    return updated
