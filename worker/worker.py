"""Worker du pipeline : consomme la queue SQS, analyse le fichier S3, écrit le résultat dans DynamoDB.

Contrat : voir docs/CONTRAT.md (source de vérité partagée avec l'API).
"""

import hashlib
import json
import logging
import os
import signal
import time
from datetime import UTC, datetime

import boto3
from botocore.config import Config
from prometheus_client import Counter, Histogram, start_http_server

BUCKET_NAME = os.environ.get("BUCKET_NAME", "uploads")
QUEUE_NAME = os.environ.get("QUEUE_NAME", "jobs")
TABLE_NAME = os.environ.get("TABLE_NAME", "results")
METRICS_PORT = int(os.environ.get("METRICS_PORT", "9100"))
SECRETS_DIR = os.environ.get("SECRETS_DIR", "/run/secrets")

logging.basicConfig(level=logging.INFO, format="%(asctime)s worker %(levelname)s %(message)s")
log = logging.getLogger("worker")

JOBS_PROCESSED = Counter("jobs_processed_total", "Jobs traités avec succès")
JOBS_FAILED = Counter("jobs_failed_total", "Jobs en échec (FAILED ou retentés)")
PROCESSING_SECONDS = Histogram("job_processing_seconds", "Durée de traitement d'un job (secondes)")


class PermanentError(Exception):
    """Erreur définitive (fichier absent...) : inutile de réessayer le message."""


running = True


def stop(signum, _frame):
    """SIGTERM (docker stop, rolling update) : on finit le message en cours puis on sort."""
    global running
    log.info("signal %s reçu, arrêt après le message en cours", signum)
    running = False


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
        config=Config(connect_timeout=2, read_timeout=15, retries={"max_attempts": 2}),
    )


def compute_stats(data):
    """Calcule les statistiques du contrat pour le contenu `data` (bytes)."""
    text = data.decode("utf-8", errors="replace")
    return {
        "lines": len(text.splitlines()),
        "words": len(text.split()),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def filename_from_key(key):
    """`filename` = partie de la clé S3 après le premier « / » (contrat : <job_id>/<filename>)."""
    return key.split("/", 1)[1] if "/" in key else key


def base_item(job):
    """Champs que le worker recopie dans l'item complet qu'il réécrit (put_item)."""
    item = {"job_id": job["job_id"], "filename": filename_from_key(job["key"])}
    if job.get("submitted_at"):
        item["submitted_at"] = job["submitted_at"]
    return item


def process(body, s3, table):
    """Traite un message SQS. Lève PermanentError si le job ne pourra jamais réussir."""
    job = json.loads(body)
    bucket, key = job["bucket"], job["key"]
    item = base_item(job)
    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
    except s3.exceptions.NoSuchKey as exc:
        raise PermanentError(f"fichier introuvable : {key}") from exc
    stats = compute_stats(obj["Body"].read())
    table.put_item(
        Item={
            **item,
            "status": "DONE",
            **stats,
            "processed_at": datetime.now(UTC).isoformat(),
        }
    )
    log.info("job %s terminé : %s", job["job_id"], stats)


def release(message, sqs, queue_url):
    """Rend le message immédiatement visible : il sera retenté (puis DLQ après 3 réceptions)."""
    try:
        sqs.change_message_visibility(
            QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=0
        )
    except Exception:  # noqa: BLE001
        log.exception("impossible de remettre le message en visibilité 0")


def mark_failed(body, error, table):
    """Écrit l'item FAILED complet. Toute exception remonte à l'appelant."""
    table.put_item(
        Item={
            **base_item(json.loads(body)),
            "status": "FAILED",
            "error": error,
            "processed_at": datetime.now(UTC).isoformat(),
        }
    )


def handle(message, sqs, queue_url, s3, table):
    """Traite un message et décide de son sort : supprimé, FAILED, ou retenté (→ DLQ).

    Le message n'est supprimé que si un état final (DONE ou FAILED) est écrit dans
    DynamoDB : sinon le job resterait bloqué en PENDING sans plus aucun message.
    """
    receipt = message["ReceiptHandle"]
    with PROCESSING_SECONDS.time():
        try:
            process(message["Body"], s3, table)
        except PermanentError as exc:
            log.error("échec définitif : %s", exc)
            JOBS_FAILED.inc()
            try:
                mark_failed(message["Body"], str(exc), table)
            except Exception:  # noqa: BLE001
                log.exception("impossible d'écrire l'item FAILED, le message sera retenté")
                release(message, sqs, queue_url)
                return
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
        except Exception:  # noqa: BLE001
            log.exception("erreur passagère, le message sera retenté (puis DLQ)")
            JOBS_FAILED.inc()
            release(message, sqs, queue_url)
        else:
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
            JOBS_PROCESSED.inc()


def handle_batch(messages, sqs, queue_url, s3, table):
    """Traite un lot reçu. Après SIGTERM, seul le message en cours est terminé :
    les suivants sont rendus visibles tout de suite pour un autre replica."""
    for i, message in enumerate(messages):
        if not running:
            log.info("arrêt demandé : %d message(s) rendu(s) à la queue", len(messages) - i)
            for rest in messages[i:]:
                release(rest, sqs, queue_url)
            return
        handle(message, sqs, queue_url, s3, table)


def get_queue_url(sqs):
    """Attend que la queue existe (l'init infra peut être en retard au démarrage)."""
    while running:
        try:
            return sqs.get_queue_url(QueueName=QUEUE_NAME)["QueueUrl"]
        except Exception as exc:  # noqa: BLE001
            log.warning("queue %s indisponible (%s), nouvel essai dans 2 s", QUEUE_NAME, exc)
            time.sleep(2)
    return None


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    start_http_server(METRICS_PORT)
    sqs, s3 = aws("sqs"), aws("s3")
    table = aws("dynamodb", "resource").Table(TABLE_NAME)
    queue_url = get_queue_url(sqs)
    log.info("en écoute sur %s, métriques sur :%d", queue_url, METRICS_PORT)
    while running:
        try:
            resp = sqs.receive_message(
                QueueUrl=queue_url, WaitTimeSeconds=10, MaxNumberOfMessages=5
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("receive_message a échoué (%s), nouvel essai dans 2 s", exc)
            time.sleep(2)
            continue
        handle_batch(resp.get("Messages", []), sqs, queue_url, s3, table)
    log.info("arrêt propre")


if __name__ == "__main__":
    main()
