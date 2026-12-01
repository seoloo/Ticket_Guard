"""Shared primitives for versioned MongoDB publications."""
import hashlib
import json

from bson import BSON

MAX_PUBLICATION_BYTES = 8 * 1024 * 1024


def content_version(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def exceeds_document_limit(document):
    return len(BSON.encode(document)) > MAX_PUBLICATION_BYTES


def stage_version(collection, document):
    """Insert the immutable document or restore a previously staged version."""
    collection.update_one(
        {'_id': document['_id']},
        {'$setOnInsert': document, '$unset': {'expiresAt': ''}},
        upsert=True,
    )
