"""
[홍석환] Django 이벤트와 Kafka 연동 검증 명령
검증마다 별도 MongoDB를 만들어 예매와 outbox의 실제 전달을 확인한다.
"""
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.test import Client, override_settings
from pymongo.errors import PyMongoError
from pymongo.uri_parser import parse_uri, split_options

from web.event_schema import validate_event
from web.events import CaptureReassembler, build_event, publisher
from web.prevention_store import Store
from web.services import MockRepository


def _verification_uri(uri, database):
    parts = urlsplit(uri)
    parsed = parse_uri(uri)
    query = parts.query
    if parsed['username'] and (not query or 'authSource' not in split_options(query)):
        auth_source = parsed['options'].get('authSource') or parsed['database'] or 'admin'
        separator = ';' if ';' in query else '&'
        encoded_source = urlencode({'authSource': auth_source})
        query = query + separator + encoded_source if query else encoded_source
    return urlunsplit(parts._replace(path='/' + database, query=query))


@contextmanager
def _verification_store():
    if not settings.WEB_STATE_MONGO_URI:
        raise CommandError('Set WEB_STATE_MONGO_URI to an isolated test MongoDB replica set.')
    database = 'ticketguard_verify_' + uuid4().hex
    try:
        uri = _verification_uri(settings.WEB_STATE_MONGO_URI, database)
    except (PyMongoError, ValueError) as error:
        raise CommandError(f'Invalid verification MongoDB connection: {type(error).__name__}') from None
    with override_settings(WEB_STATE_MONGO_URI=uri):
        store = Store()
        try:
            store.prepare()
            yield store
        except PyMongoError as error:
            raise CommandError(f'Verification MongoDB operation failed: {type(error).__name__}') from None
        finally:
            try:
                store.client.drop_database(database)
            except PyMongoError as error:
                raise CommandError(f'Could not remove verification database {database}: {type(error).__name__}') from None
            finally:
                store.client.close()


def _deliver_outbox(store):
    pending = {row['_id'] for row in store.db.outbox.find({}, {'_id': 1})}
    if pending and store.drain(limit=len(pending)) != len(pending):
        raise CommandError('Verification outbox did not deliver all queued events.')
    return pending


def wait_receipt(event_id,user,timeout=9):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        result=publisher.status(event_id,user)
        if result and result['state'] in ('delivered','failed'): return result
        time.sleep(.1)
    raise CommandError('Delivery callback deadline exceeded.')


class Command(BaseCommand):
    help='Verify real Kafka delivery. --outage expects broker initially stopped; restart it after printed marker.'
    def add_arguments(self,parser): parser.add_argument('--outage',action='store_true')

    def handle(self,*args,**options):
        if settings.EVENT_PUBLISHER != 'kafka':
            raise CommandError('Set EVENT_PUBLISHER=kafka.')
        with _verification_store() as store:
            if options['outage']:
                return self.outage(store)
            return self.verify(store)

    def verify(self, store):
        from confluent_kafka import Consumer,TopicPartition
        topic=settings.KAFKA_EVENTS_TOPIC
        consumer=Consumer({'bootstrap.servers':settings.KAFKA_BOOTSTRAP_SERVERS,'group.id':'ticketguard-debug-verify-'+uuid4().hex,
                           'enable.auto.commit':False,'allow.auto.create.topics':False})
        try:
            metadata=consumer.list_topics(topic,timeout=10).topics[topic]
            positions=[]
            for number in metadata.partitions:
                part=TopicPartition(topic,number)
                _,end=consumer.get_watermark_offsets(part,timeout=5)
                positions.append(TopicPartition(topic,number,end))
            consumer.assign(positions)
            user='kafka-qa-'+uuid4().hex[:8]
            fixture=MockRepository()
            client=Client()
            def post(action,**data):
                return client.post('/api/action/',json.dumps(dict(action=action,pageId='qa-tab',pageViewId=str(uuid4()),**data)),content_type='application/json')
            with override_settings(ALLOWED_HOSTS=['testserver'],DEMO_USERNAME=user,DEMO_PASSWORD='isolated-fixture'),patch('web.services.repo',fixture):
                assert post('login',username=user,password='isolated-fixture').status_code==200
                assert post('start',showId='blue-hour').status_code==200
                a=fixture.attempts[user]
                a['entered']-=20
                assert post('heartbeat',attemptId=a['id']).status_code==200
                # Seed verified test state; no browser CAPTCHA is solved or bypassed on the live service.
                a['stage']='select'
                booking=post('confirm',attemptId=a['id'],sequence=1,seats=['E1','E2'],quantity=2)
                assert booking.status_code==200
                assert post('confirm',attemptId=a['id'],sequence=1,seats=['E1','E2'],quantity=2).status_code==200
                payload=dict(eventId=str(uuid4()),eventType='page_enter',occurredAt=datetime.now(timezone.utc).isoformat(),
                             pageInstanceId='qa-tab',pageViewId=str(uuid4()),showId=None,scheduleId=None,
                             details={'pageName':'history','previousPageName':'complete'})
                browser=client.post('/api/events/',json.dumps(payload),content_type='application/json')
                assert browser.status_code in (200,202)
                assert wait_receipt(payload['eventId'],user)['state']=='delivered'
                duplicate=client.post('/api/events/',json.dumps(payload),content_type='application/json')
                assert duplicate.json()['duplicate'] is True
                assert post('scenario',name='open_later',showId='blue-hour').status_code==200
                assert post('start',showId='blue-hour').status_code==409
            pending = _deliver_outbox(store)
            expected = pending | {event['eventId'] for event in publisher.records if event['userId'] == user}
            for event_id in expected:
                assert wait_receipt(event_id,user)['state']=='delivered'
            found={}
            reassembler=CaptureReassembler()
            deadline=time.monotonic()+12
            while time.monotonic()<deadline and len(found)<len(expected):
                message=consumer.poll(.3)
                if message is None or message.error(): continue
                event=reassembler.feed(json.loads(message.value()))
                if event is None: continue
                if event.get('eventId') not in expected: continue
                validate_event(event,require_details=True)
                key=event['bookingAttemptId'] or event['userId'] or event['eventId']
                assert message.key().decode()==key
                found[event['eventId']]=event
            assert set(found) == expected, 'Expected events missing from Kafka'
            kinds=[e['eventType'] for e in found.values()]
            assert kinds.count('booking_confirm_success') == 1, 'Expected one booking success'
            assert kinds.count('booking_confirm_replayed') == 1, 'Expected one booking replay'
            assert 'queue_admitted' in kinds and 'scenario_executed' in kinds and 'booking_not_open' in kinds
            assert next(e for e in found.values() if e['eventType']=='booking_not_open')['scenarioName']=='open_later'
            self.stdout.write(json.dumps({'result':'PASS','events':len(found),'types':sorted(kinds),
                'browserEventId':payload['eventId'],'browserReceipt':publisher.status(payload['eventId'],user),
                'bookingTotal':next(e['details']['totalAmount'] for e in found.values() if e['eventType']=='booking_confirm_success')},ensure_ascii=False))
        except AssertionError as exc:
            raise CommandError('Kafka integration assertion failed: '+str(exc)) from None
        finally: consumer.close()

    def outage(self, store):
        from confluent_kafka.admin import AdminClient
        user='outage-qa-'+uuid4().hex[:8]
        event=build_event(user,'login_success')
        receipt=publisher.publish(event)
        if receipt['state'] not in ('pending','failed'): raise CommandError('Expected stopped broker.')
        failed=wait_receipt(event['eventId'],user)
        if failed['state']!='failed' or not failed['retryable']: raise CommandError('Expected retryable delivery failure.')
        fixture=MockRepository()
        client=Client()
        started=time.monotonic()
        with override_settings(ALLOWED_HOSTS=['testserver'],DEMO_USERNAME=user,DEMO_PASSWORD='isolated-fixture'),patch('web.services.repo',fixture):
            def post(action,**data):
                return client.post('/api/action/',json.dumps(dict(action=action,pageId='qa-tab',**data)),content_type='application/json')
            if post('login',username=user,password='isolated-fixture').status_code!=200:
                raise CommandError('Login unavailable during outage.')
            if post('start',showId='blue-hour').status_code!=200:
                raise CommandError('Admission unavailable during outage.')
            a=fixture.attempts[user]
            a['stage']='select'
            response=post('confirm',attemptId=a['id'],sequence=1,seats=['C1'],quantity=1)
            if response.status_code!=200 or fixture.bookings[a['booking_id']]['total']!=55000:
                raise CommandError('Booking HTTP result changed during outage.')
            if time.monotonic()-started>2:
                raise CommandError('Web requests waited on unavailable Kafka.')
        self.stdout.write('FAILED_WAITING_FOR_RECOVERY '+event['eventId'])
        self.stdout.flush()
        deadline=time.monotonic()+100
        ready=False
        while time.monotonic()<deadline:
            try:
                metadata=AdminClient({'bootstrap.servers':settings.KAFKA_BOOTSTRAP_SERVERS,'socket.timeout.ms':1000}).list_topics(timeout=2)
                if settings.KAFKA_EVENTS_TOPIC in metadata.topics:
                    ready=True
                    break
            except Exception: pass
            time.sleep(1)
        if not ready: raise CommandError('Broker was not restarted within 100 seconds.')
        _deliver_outbox(store)
        publisher.publish(event)
        delivered=wait_receipt(event['eventId'],user)
        fresh=build_event(user,'login_success')
        publisher.publish(fresh)
        if delivered['state']!='delivered' or wait_receipt(fresh['eventId'],user)['state']!='delivered':
            raise CommandError('Recovery did not deliver events.')
        self.stdout.write(json.dumps({'result':'PASS','outageBookingUnchanged':True,'sameEventIdRetry':event['eventId'],'receipt':delivered,'newEventDelivered':True}))
