from collections import defaultdict

from .contracts import LiveView, Signal
from ..primitives import decode


def retain(signal, kind, item, event_at, as_of):
    payload = {**item, 'at': event_at}
    if kind == 'reservation':
        if item['closes'] >= as_of:
            signal.reservations.append(payload)
    elif 0 <= as_of-event_at < 7*86400:
        target = signal.exposure if kind == 'exposure' else signal.outcome
        target.append(payload)


def fold(connection, catalog, at, enforce_at):
    statement = '''SELECT * FROM service_events
        WHERE observed_at<=? OR (event_type IN ('block','resume','access') AND observed_at<=?)
        ORDER BY sequence'''
    floor = 0
    observations = defaultdict(list)
    for item in connection.execute(statement,(at,enforce_at)):
        floor = item['sequence']
        reference = item['target']
        listing = catalog.rows.get(reference)
        if listing is None:
            continue
        previous = item['revision'] == listing['revision']
        if previous or item['event_type'] in ('block','resume','access'):
            observations[reference].append(item)
    signals = {}
    for reference, partitions in observations.items():
        fields = defaultdict(list)
        for item in sorted(partitions,key=lambda entry:(entry['observed_at'],entry['sequence'])):
            code = item['event_type']
            fields['availability' if code in ('block','resume') else code].append(item)
        state = Signal()
        unavailable = fields.get('availability')
        scoped = fields.get('access')
        if unavailable:
            state.blocked = unavailable[-1]['event_type'] == 'block'
        if scoped:
            state.audience = tuple(decode(scoped[-1]['report'])['roles'])
        if fields.get('reading'):
            instant = fields['reading'][-1]
            state.reading = dict(decode(instant['report']),observed_at=instant['observed_at'])
        for kind in ('outcome','exposure','reservation'):
            for item in fields.get(kind,()):
                retain(state,kind,decode(item['report']),item['observed_at'],at)
        signals[reference] = state
    return LiveView(catalog.number,floor,signals)
