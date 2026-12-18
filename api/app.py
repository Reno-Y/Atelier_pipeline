"""API HTTP du pipeline : reçoit des fichiers, les dépose dans S3 et publie un job dans SQS.

Contrat : voir docs/CONTRAT.md (source de vérité partagée avec le worker).
"""

import json
import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.utils import secure_filename

APP_VERSION = os.environ.get("APP_VERSION", "dev")
BUCKET_NAME = os.environ.get("BUCKET_NAME", "uploads")
QUEUE_NAME = os.environ.get("QUEUE_NAME", "jobs")
TABLE_NAME = os.environ.get("TABLE_NAME", "results")
SECRETS_DIR = os.environ.get("SECRETS_DIR", "/run/secrets")

app = Flask(__name__)
MAX_FILE_BYTES = 10 * 1024 * 1024
# La limite Flask inclut aussi les en-têtes et séparateurs multipart.
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_BYTES + 64 * 1024

# --- Métriques Prometheus -----------------------------------------------------
UPLOADS = Counter("uploads_total", "Dépôts transmis au worker")
HTTP_REQUESTS = Counter("http_requests_total", "Requêtes HTTP", ["route", "code"])
UPLOAD_BYTES = Histogram(
    "upload_bytes", "Taille des fichiers acceptés en octets",
    buckets=(100, 1000, 10000, 100000, 1000000, 5000000, MAX_FILE_BYTES),
)


def read_secret(name, env_var):
    """Lit un Docker secret (/run/secrets/<name>), sinon la variable d'environnement."""
    try:
        with open(os.path.join(SECRETS_DIR, name), encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return os.environ.get(env_var)


def aws(service, kind="client"):
    """Crée un client (ou une ressource) boto3 pointant vers Floci."""
    factory = boto3.client if kind == "client" else boto3.resource
    return factory(
        service,
        endpoint_url=os.environ.get("AWS_ENDPOINT_URL"),
        region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        aws_access_key_id=read_secret("aws_access_key_id", "AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=read_secret("aws_secret_access_key", "AWS_SECRET_ACCESS_KEY"),
        config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 2}),
    )


def to_json(item):
    """DynamoDB renvoie les nombres en Decimal : on les convertit en int."""
    return {k: int(v) if isinstance(v, Decimal) else v for k, v in item.items()}


@app.after_request
def count_request(response):
    route = request.url_rule.rule if request.url_rule else "unknown"
    HTTP_REQUESTS.labels(route, str(response.status_code)).inc()
    return response


@app.errorhandler(HTTPException)
def http_error(error):
    response = error.get_response()
    response.data = app.json.dumps({"error": error.description})
    response.content_type = "application/json"
    return response


@app.errorhandler(BotoCoreError)
@app.errorhandler(ClientError)
def aws_error(error):
    app.logger.error("Échec AWS sur %s (%s)", request.endpoint, type(error).__name__)
    return jsonify(error="échec de la requête AWS"), 500


@app.get("/healthz")
def healthz():
    try:
        aws("s3").head_bucket(Bucket=BUCKET_NAME)
    except (BotoCoreError, ClientError):
        return jsonify(status="error"), 503
    return jsonify(status="ok", version=APP_VERSION)


@app.post("/upload")
def upload():
    file = request.files.get("file")
    if file is None:
        return jsonify(error="champ multipart 'file' manquant"), 400
    data = file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise RequestEntityTooLarge()
    job_id = str(uuid.uuid4())
    filename = secure_filename(file.filename) or "fichier"
    key = f"{job_id}/{filename}"
    now = datetime.now(UTC).isoformat()

    aws("s3").put_object(Bucket=BUCKET_NAME, Key=key, Body=data)
    table = aws("dynamodb", "resource").Table(TABLE_NAME)
    table.put_item(Item={"job_id": job_id, "status": "PENDING", "filename": filename, "submitted_at": now})

    # Le worker peut démarrer dès la publication du message.
    sqs = aws("sqs")
    url = sqs.get_queue_url(QueueName=QUEUE_NAME)["QueueUrl"]
    message = {"job_id": job_id, "bucket": BUCKET_NAME, "key": key, "submitted_at": now}
    sqs.send_message(QueueUrl=url, MessageBody=json.dumps(message))
    UPLOADS.inc()
    UPLOAD_BYTES.observe(len(data))
    return jsonify(job_id=job_id), 202


@app.get("/status/<job_id>")
def status(job_id):
    table = aws("dynamodb", "resource").Table(TABLE_NAME)
    item = table.get_item(Key={"job_id": job_id}, ConsistentRead=True).get("Item")
    if item is None:
        return jsonify(error="job inconnu"), 404
    return jsonify(to_json(item))


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)
