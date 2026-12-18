"""Tests unitaires de l'API : AWS est simulé par moto, Floci n'est pas nécessaire."""

import io
import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.pop("AWS_ENDPOINT_URL", None)  # moto intercepte les appels boto3 « réels »
os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION="us-east-1")

import app as api  # noqa: E402


@pytest.fixture
def client():
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket="uploads")
        boto3.client("sqs").create_queue(QueueName="jobs")
        boto3.client("dynamodb").create_table(
            TableName="results",
            KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "job_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield api.app.test_client()


def upload(client, content=b"hello world\n", name="hello.txt"):
    return client.post("/upload", data={"file": (io.BytesIO(content), name)},
                       content_type="multipart/form-data")


def test_healthz_ok(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "version": api.APP_VERSION}


def test_healthz_missing_bucket(client):
    boto3.client("s3").delete_bucket(Bucket="uploads")
    resp = client.get("/healthz")
    assert resp.status_code == 503
    assert resp.get_json() == {"status": "error"}


def test_upload_returns_202_and_job_id(client):
    resp = upload(client)
    assert resp.status_code == 202
    assert len(resp.get_json()["job_id"]) == 36


def test_upload_without_file_is_400(client):
    assert client.post("/upload").status_code == 400


def test_upload_writes_s3_dynamodb_and_sqs(client):
    job_id = upload(client).get_json()["job_id"]
    # S3 : le fichier est rangé sous <job_id>/<filename>
    body = boto3.client("s3").get_object(Bucket="uploads", Key=f"{job_id}/hello.txt")["Body"].read()
    assert body == b"hello world\n"
    # SQS : le message respecte le contrat
    sqs = boto3.client("sqs")
    url = sqs.get_queue_url(QueueName="jobs")["QueueUrl"]
    msg = json.loads(sqs.receive_message(QueueUrl=url)["Messages"][0]["Body"])
    assert msg["job_id"] == job_id
    assert msg["bucket"] == "uploads"
    assert msg["key"] == f"{job_id}/hello.txt"
    assert "submitted_at" in msg
    assert client.get(f"/status/{job_id}").get_json() == {
        "job_id": job_id, "status": "PENDING", "filename": "hello.txt", "submitted_at": msg["submitted_at"]
    }


def test_upload_limit_excludes_multipart_headers(client):
    data = b"x" * (10 * 1024 * 1024)
    assert upload(client, data).status_code == 202
    for extra in (1, 100000):
        resp = upload(client, data + b"x" * extra)
        assert resp.status_code == 413
        assert resp.is_json


def test_upload_stops_before_sqs_if_table_missing(client):
    boto3.client("dynamodb").delete_table(TableName="results")
    resp = upload(client)
    assert resp.status_code == 500
    assert resp.get_json()["error"]
    sqs = boto3.client("sqs")
    url = sqs.get_queue_url(QueueName="jobs")["QueueUrl"]
    assert "Messages" not in sqs.receive_message(QueueUrl=url)


def test_status_done_returns_integer(client):
    table = boto3.resource("dynamodb").Table("results")
    table.put_item(Item={"job_id": "job1", "status": "DONE", "words": 42})
    assert client.get("/status/job1").get_json()["words"] == 42


def test_status_pending_then_404(client):
    job_id = upload(client).get_json()["job_id"]
    resp = client.get(f"/status/{job_id}")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "PENDING"
    assert client.get("/status/inconnu").status_code == 404


def test_metrics_exposes_counters(client):
    upload(client)
    client.get("/status/inconnu")
    text = client.get("/metrics").get_data(as_text=True)
    assert "uploads_total" in text
    assert "http_requests_total" in text
    assert "upload_bytes_bucket" in text
    assert 'http_requests_total{code="404",route="/status/<job_id>"}' in text
    assert "/status/inconnu" not in text


def test_read_secret_prefers_file(tmp_path, monkeypatch):
    (tmp_path / "aws_access_key_id").write_text("from-file\n")
    monkeypatch.setattr(api, "SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "from-env")
    assert api.read_secret("aws_access_key_id", "AWS_ACCESS_KEY_ID") == "from-file"
    assert api.read_secret("absent", "AWS_ACCESS_KEY_ID") == "from-env"
