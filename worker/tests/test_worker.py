"""Tests unitaires du worker : AWS est simulé par moto, Floci n'est pas nécessaire."""

import hashlib
import json
import os
import sys

import boto3
import pytest
from moto import mock_aws
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.pop("AWS_ENDPOINT_URL", None)
os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION="us-east-1")

import worker  # noqa: E402


@pytest.fixture
def aws_env():
    with mock_aws():
        s3, sqs = boto3.client("s3"), boto3.client("sqs")
        s3.create_bucket(Bucket="uploads")
        url = sqs.create_queue(QueueName="jobs")["QueueUrl"]
        boto3.client("dynamodb").create_table(
            TableName="results",
            KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "job_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table = boto3.resource("dynamodb").Table("results")
        yield s3, sqs, url, table


def send_and_receive(sqs, url, body):
    sqs.send_message(QueueUrl=url, MessageBody=body)
    return sqs.receive_message(QueueUrl=url)["Messages"][0]


def test_compute_stats():
    data = b"un deux trois\nquatre\n"
    assert worker.compute_stats(data) == {
        "lines": 2, "words": 4, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
    }


def test_compute_stats_binary_does_not_crash():
    stats = worker.compute_stats(bytes(range(256)))
    assert stats["bytes"] == 256


def test_valid_message_gives_done(aws_env):
    s3, sqs, url, table = aws_env
    s3.put_object(Bucket="uploads", Key="j1/a.txt", Body=b"a b\nc\n")
    msg = send_and_receive(sqs, url, json.dumps({"job_id": "j1", "bucket": "uploads", "key": "j1/a.txt"}))
    worker.handle(msg, sqs, url, s3, table)
    item = table.get_item(Key={"job_id": "j1"})["Item"]
    assert item["status"] == "DONE"
    assert (item["lines"], item["words"], item["bytes"]) == (2, 3, 6)
    assert item["filename"] == "a.txt"
    # le message a été supprimé de la queue
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == "0"
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == "0"


def test_missing_object_gives_failed(aws_env):
    s3, sqs, url, table = aws_env
    msg = send_and_receive(sqs, url, json.dumps({"job_id": "j2", "bucket": "uploads", "key": "j2/absent"}))
    worker.handle(msg, sqs, url, s3, table)
    item = table.get_item(Key={"job_id": "j2"})["Item"]
    assert item["status"] == "FAILED"
    assert "introuvable" in item["error"]


def test_invalid_json_is_retried_not_crashing(aws_env):
    s3, sqs, url, table = aws_env
    msg = send_and_receive(sqs, url, "ceci n'est pas du JSON")
    worker.handle(msg, sqs, url, s3, table)  # ne doit pas lever d'exception
    # visibilité remise à 0 : le message est immédiatement re-livrable (puis DLQ)
    again = sqs.receive_message(QueueUrl=url)["Messages"]
    assert again[0]["Body"] == "ceci n'est pas du JSON"


def test_sigterm_stops_loop():
    worker.running = True
    worker.stop(15, None)
    assert worker.running is False


def test_failed_write_error_keeps_message(aws_env):
    """Si l'item FAILED ne peut pas être écrit, le message n'est pas supprimé (sinon job perdu en PENDING)."""
    s3, sqs, url, _table = aws_env
    broken_table = boto3.resource("dynamodb").Table("table-absente")
    msg = send_and_receive(sqs, url, json.dumps({"job_id": "j3", "bucket": "uploads", "key": "j3/absent"}))
    worker.handle(msg, sqs, url, s3, broken_table)  # ne doit pas lever d'exception
    again = sqs.receive_message(QueueUrl=url)["Messages"]
    assert json.loads(again[0]["Body"])["job_id"] == "j3"


def test_sigterm_releases_rest_of_batch(aws_env, monkeypatch):
    """Après SIGTERM, seul le message en cours est traité : les autres retournent dans la queue."""
    s3, sqs, url, table = aws_env
    for n in (1, 2, 3):
        sqs.send_message(QueueUrl=url, MessageBody=f"m{n}")
    batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=3)["Messages"]
    assert len(batch) == 3
    handled = []

    def fake_handle(message, *_args):
        handled.append(message["Body"])
        worker.stop(15, None)  # SIGTERM pendant le 1er message

    monkeypatch.setattr(worker, "handle", fake_handle)
    monkeypatch.setattr(worker, "running", True)
    worker.handle_batch(batch, sqs, url, s3, table)
    assert len(handled) == 1
    back = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=3)["Messages"]
    assert sorted(m["Body"] for m in back) == sorted(b["Body"] for b in batch[1:])


def test_processing_time_measured_on_failure(aws_env):
    s3, sqs, url, table = aws_env
    count = "job_processing_seconds_count"
    before = REGISTRY.get_sample_value(count) or 0
    msg = send_and_receive(sqs, url, json.dumps({"job_id": "j4", "bucket": "uploads", "key": "j4/absent"}))
    worker.handle(msg, sqs, url, s3, table)
    assert REGISTRY.get_sample_value(count) == before + 1
