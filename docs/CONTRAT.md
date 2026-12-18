# 📜 Contrat d'interface — v1

> Source de vérité partagée par l'API, le worker, la plateforme et la CI.
> À remplir **ensemble** en séquence 0, puis à valider dans l'issue « Contrat d'interface v1 »
> (template `📜 Contrat d'interface`). Toute modification ultérieure passe par une PR relue
> par les rôles concernés.
>
> Validé par : API ☐ · Worker ☐ · Plateforme ☑ · CI & Ops ☐

## Ressources AWS (Floci)

| Élément | Valeur |
|---|---|
| Endpoint (dans le réseau Docker) | `http://floci:4566` |
| Région | `us-east-1` |
| Bucket S3 | `uploads` |
| Queue SQS | `jobs` |
| Dead-letter queue | `jobs-dlq` (nom = `<QUEUE_NAME>-dlq`), `maxReceiveCount=3` via la `RedrivePolicy` de `jobs` |
| Table DynamoDB | `results`, clé de partition `job_id` (type `S`), mode `PAY_PER_REQUEST`, pas de clé de tri |
| Clé S3 d'un fichier | `<job_id>/<filename>` : `filename` = nom d'origine passé dans `secure_filename`, ou `fichier` s'il est vide |

Les ressources sont créées par `infra/init/init-aws.sh` (rôle Plateforme), de façon **idempotente** : l'API et le worker ne créent jamais de ressource, ils supposent qu'elles existent.

## Message SQS (JSON, publié par l'API)

Un message par upload, publié dans `jobs` **après** l'écriture S3 et l'item `PENDING` DynamoDB.

```json
{
  "job_id": "3f2b8c1e-9d4a-4e7b-8a61-2c5d0f9e7a13",
  "bucket": "uploads",
  "key": "3f2b8c1e-9d4a-4e7b-8a61-2c5d0f9e7a13/rapport.txt",
  "submitted_at": "2026-12-18T14:35:23.123456+00:00"
}
```

| Champ | Type | Remarque |
|---|---|---|
| `job_id` | string | UUID v4 (36 caractères), généré par l'API |
| `bucket` | string | bucket où lire le fichier (`BUCKET_NAME`) |
| `key` | string | clé S3 du fichier, format `<job_id>/<filename>` |
| `submitted_at` | string | date ISO 8601 en UTC (`datetime.now(UTC).isoformat()`) |

Le worker déduit `filename` de `key` (partie après le premier `/`). Tout champ inconnu est ignoré.

## Item DynamoDB (`results`)

| Attribut | Type | Écrit par | Remarque |
|---|---|---|---|
| `job_id` | S | API | clé de partition |
| `status` | S | API puis worker | valeurs possibles : `PENDING` (API) → `DONE` ou `FAILED` (worker) |
| `filename` | S | API puis worker | nom du fichier sécurisé |
| `submitted_at` | S | API (recopié par le worker) | ISO 8601 UTC, date du dépôt |
| `processed_at` | S | worker | ISO 8601 UTC, date de fin de traitement (`DONE` ou `FAILED`) |
| `lines` | N | worker | si `DONE` : nombre de lignes (`str.splitlines`) |
| `words` | N | worker | si `DONE` : nombre de mots (`str.split`) |
| `bytes` | N | worker | si `DONE` : taille en octets |
| `sha256` | S | worker | si `DONE` : empreinte SHA-256 en hexadécimal (64 caractères) |
| `error` | S | worker | si `FAILED` : message lisible, par ex. `fichier introuvable : <key>` |

Le contenu est décodé en UTF-8 avec `errors="replace"` : un fichier binaire ne fait jamais planter le worker. Le worker réécrit l'item **complet** (`put_item`) : il recopie `job_id`, `filename` et `submitted_at`.

## API HTTP (port 8000)

| Route | Requête | Réponses |
|---|---|---|
| `POST /upload` | `multipart/form-data`, champ `file` (10 Mo max) | `202 {"job_id": "<uuid>"}` · `400 {"error": "champ multipart 'file' manquant"}` · `413` si le fichier dépasse 10 Mo · `500 {"error": ...}` si S3, DynamoDB ou SQS échoue |
| `GET /status/<job_id>` | — | `200` avec l'item DynamoDB en JSON (nombres en entiers) · `404 {"error": "job inconnu"}` |
| `GET /healthz` | — | `200 {"status": "ok", "version": "<APP_VERSION>"}` si Floci répond (`head_bucket` sur le bucket) · `503 {"status": "error"}` sinon |
| `GET /metrics` | — | `200`, format texte Prometheus |

Toutes les réponses (sauf `/metrics`) sont en JSON.

## Gestion des erreurs du worker

| Cas | Décision |
|---|---|
| Succès | item `status=DONE` + statistiques, `delete_message`, `jobs_processed_total` +1 |
| Fichier S3 absent (`NoSuchKey`) | erreur **définitive** (`PermanentError`) : item `status=FAILED` + `error`, `delete_message`, `jobs_failed_total` +1 |
| Message illisible (JSON invalide, champ manquant) | erreur **temporaire** : `change_message_visibility(VisibilityTimeout=0)`, `jobs_failed_total` +1 ; après 3 réceptions, SQS l'envoie dans `jobs-dlq` |
| Autre exception (Floci indisponible, timeout…) | même traitement qu'un message illisible : retry immédiat, puis DLQ |

Le worker ne doit **jamais** planter à cause d'un message. Sur `SIGTERM`, il termine le message en cours puis s'arrête (`stop_grace_period: 15s`).

## Métriques Prometheus

| Service | Port | Métriques |
|---|---|---|
| API | `8000`, chemin `/metrics` | `uploads_total` (Counter) · `http_requests_total{route, code}` (Counter ; `route` = règle Flask, ex. `/status/<job_id>`, ou `unknown`) · `upload_bytes` (Histogram, buckets de 100 o à 10 Mo) |
| Worker | `9100`, chemin `/metrics` | `jobs_processed_total` (Counter) · `jobs_failed_total` (Counter) · `job_processing_seconds` (Histogram) |

Jobs Prometheus : `api` et `worker` (`api:8000`, `worker:9100` en compose ; `tasks.api`, `tasks.worker` en Swarm, découverte DNS pour suivre les replicas). Le dashboard Grafana (≥ 4 panels, titres sans accents) n'utilise que ces métriques.

## Configuration commune

| Variable | Défaut |
|---|---|
| `AWS_ENDPOINT_URL` | `http://floci:4566` |
| `AWS_DEFAULT_REGION` | `us-east-1` |
| `BUCKET_NAME` | `uploads` |
| `QUEUE_NAME` | `jobs` |
| `TABLE_NAME` | `results` |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | `test` / `test` en compose uniquement ; absents en Swarm (secrets) |
| `SECRETS_DIR` | `/run/secrets` |
| `APP_VERSION` (API) | `dev` ; fixé au build par l'argument `APP_VERSION` (`${TAG:-1.0.0}`) |
| `METRICS_PORT` (worker) | `9100` |

**Secrets** : deux Docker secrets, `aws_access_key_id` et `aws_secret_access_key`, créés par `scripts/swarm-up.sh` et déclarés `external` dans `stack.yml`. L'API, le worker et `init` les lisent dans `/run/secrets/<nom>` ; si le fichier est absent (mode compose), ils se rabattent sur la variable d'environnement `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`. Aucun identifiant n'est écrit dans une image, un log ou le dépôt.
