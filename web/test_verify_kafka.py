"""The verification command only drains and removes its disposable MongoDB."""
from django.test import SimpleTestCase, override_settings
from pymongo.uri_parser import parse_uri

from .events import build_event
from .management.commands.verify_kafka import _deliver_outbox, _verification_store, _verification_uri
from .prevention_store import Store


class VerificationMongoTests(SimpleTestCase):
    def test_verification_uri_changes_database_and_preserves_authentication(self):
        for source_uri, expected_source in (
            ('mongodb://user:sample@localhost/runtime', 'runtime'),
            ('mongodb://user:sample@localhost/runtime?replicaSet=test;authsource=authdb', 'authdb'),
        ):
            with self.subTest(auth_source=expected_source):
                uri = _verification_uri(source_uri, 'ticketguard_verify_example')
                parsed = parse_uri(uri)
                self.assertEqual(parsed['database'], 'ticketguard_verify_example')
                self.assertEqual(parsed['options']['authSource'], expected_source)
                if 'replicaSet' in source_uri:
                    self.assertEqual(parsed['options']['replicaSet'], 'test')

    @override_settings(EVENT_PUBLISHER='mock')
    def test_drains_verification_outbox_and_leaves_original_queue(self):
        original = Store()
        sentinel = {'_id': 'existing-event', 'payload': {}}
        original.db.outbox.insert_one(sentinel)
        with _verification_store() as verification:
            database_name = verification.db.name
            self.assertNotEqual(database_name, original.db.name)
            self.assertTrue(database_name.startswith('ticketguard_verify_'))
            event = build_event('verification-user', 'login_success')
            verification.atomic(lambda session: session.enqueue(event))
            self.assertEqual(_deliver_outbox(verification), {event['eventId']})
            self.assertEqual(verification.db.outbox.count_documents({}), 0)

        self.assertEqual(original.db.outbox.find_one(sentinel), sentinel)
        self.assertNotIn(database_name, original.client.list_database_names())

    def test_removes_temporary_database_when_verification_raises(self):
        original = Store()
        with self.assertRaisesRegex(RuntimeError, 'fixture failed'):
            with _verification_store() as verification:
                database_name = verification.db.name
                raise RuntimeError('fixture failed')

        self.assertNotIn(database_name, original.client.list_database_names())
