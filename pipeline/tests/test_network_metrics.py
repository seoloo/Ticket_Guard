import base64
import hashlib
import json

from network_metrics.metrics import calculate, project
from network_metrics.store import cleanup, publish
from user_flow.events import iso
from user_flow.state import State


def event(identity, status=200, ms=20, kind='server_request', at=4810, request_id=None):
    return dict(eventId=identity, eventType=kind, source='server', occurredAt=iso(at),
                details=dict(requestId=request_id or identity, response=dict(status=status),
                             timing=dict(headersReadyMs=ms), request=dict(url='/api/action/?secret=ignored')))


def test_request_counts_replay_and_observation_boundary():
    observed_at = 7205
    records = [event('ok', at=observed_at), event('duplicate', at=observed_at, request_id='ok'),
               event('client', 404, 100, at=observed_at), event('server', 503, 101, at=observed_at),
               event('headers', 503, kind='server_response_headers', at=observed_at),
               event('open-bucket', 500, at=7211), event('old', 500, at=7200)]
    rows = [row for raw in records if (row := project(raw)) is not None]
    result = calculate(rows, 7211, 100, covered=[7204])
    assert (result['windowStart'], result['windowEnd'], result['bucketSeconds']) == (iso(7201), iso(7211), 1)
    assert len(result['buckets']) == 10
    assert result['summary'] == dict(requests=3, http4xx=1, http5xx=1, measured=3, slow=1)
    assert result['features'] == [dict(id='booking_api', **result['summary'])]
    assert result['buckets'][0]['requests'] is None and not result['buckets'][0]['observed']
    assert result['buckets'][3]['requests'] == 0 and result['buckets'][3]['observed']
    assert result['buckets'][4]['requests'] == 3
    assert result['buckets'][-1]['requests'] is None
    assert result['sources']['gateway'] == result['sources']['health'] == 'unobserved'
    assert 'secret' not in str(result)


def test_late_observation_is_added_to_closed_bucket_without_an_implicit_threshold():
    first = project(event('ok', ms=None, at=7205))
    late = project(event('late', status=500, ms=900, at=7205))
    before = calculate([first], 7211)
    after = calculate([late, first], 7212)
    assert before['buckets'][4]['requests'] == 1
    assert after['buckets'][3]['at'] == iso(7205)
    assert after['buckets'][3]['requests'] == 2
    assert calculate([late, first], 7220)['summary']['requests'] is None
    assert after['summary'] == dict(requests=2, http4xx=0, http5xx=1, measured=1, slow=None)


def test_chunked_request_uses_the_latest_original_ingestion(tmp_path):
    request = event('chunked', status=503)
    encoded = json.dumps(dict(request, schemaVersion=2, receivedAt=request['occurredAt'])).encode()
    middle = len(encoded) // 2
    chunks = [encoded[:middle], encoded[middle:]]

    def wrap(index):
        return json.dumps(dict(schemaVersion=2, eventId=f'part-{index}', eventType='capture_chunk',
                               occurredAt=iso(4810), receivedAt=iso(4810),
                               details=dict(recordId='chunked', count=2, index=index, totalBytes=len(encoded),
                                            sha256=hashlib.sha256(encoded).hexdigest(), encoding='base64-json-utf8',
                                            data=base64.b64encode(chunks[index]).decode()))).encode()

    path = tmp_path / 'network-state'
    state = State(path, projector=project, skip_expired=True)
    state.begin(1)
    assert state.feed(wrap(1), 1, 4900, 4500, ingested_at=4850) is None
    state.close()
    state = State(path, projector=project, skip_expired=True)
    try:
        result = state.feed(wrap(0), 1, 4900, 4500, ingested_at=4840)
        assert result['request_id'] == 'chunked' and result['ingested_at'] == 4850
        assert len(state.observations()) == 1
    finally:
        state.close()


def test_publication_reuses_original_timestamp_and_clears_expiry(mongo_database):
    first = calculate([project(event('first', at=7205))], 7211)
    second = calculate([project(event('second', status=503, at=7205))], 7211)
    ranges = {'0': [3, 6]}

    first_version = publish(mongo_database, first, ranges, 7211)
    second_version = publish(mongo_database, second, ranges, 7212)
    cleanup(mongo_database, 7600, second_version)

    for collection in (mongo_database.network_versions, mongo_database.network_series):
        assert 'expiresAt' in collection.find_one({'_id': first_version})
        assert 'expiresAt' not in collection.find_one({'_id': second_version})
    assert mongo_database.network_public.find_one() == {'_id': 'all', 'version': second_version}

    assert publish(mongo_database, first, ranges, 7601) == first_version
    assert mongo_database.network_public.find_one() == {'_id': 'all', 'version': first_version}
    current = mongo_database.network_versions.find_one({'_id': first_version})
    series = mongo_database.network_series.find_one({'_id': first_version})
    assert 'expiresAt' not in current and 'expiresAt' not in series
    assert current['publishedAt'] == series['publishedAt']
    assert current['publishedAt'].isoformat() == '1970-01-01T02:00:11'
    assert current['data']['summary'] == first['summary']
    assert series['buckets'] == first['buckets']
