# Fiche individuelle — @Reno-Y

> Copiez ce fichier en `equipe/<votre-login>.md` (séquence 0) et complétez-le au fil de l'atelier.
> Cette fiche compte dans votre note individuelle : soyez précis et honnête.

## Rôle(s)

CI & Ops

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| #14 | feat(ops): scrape api and worker metrics in Prometheus | #11 |
| #17 | feat(ops): provision Grafana dashboard with 5 pipeline panels | #12 |
| #28 | ci(ci): build images and scan them with Trivy | #13 |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| #2 (chore(team): add MalakTRJ as Worker) | Format du commit et `Refs #1`, ligne Worker dans EQUIPE.md, placeholder `@LOGIN_WORKER` remplacé dans CODEOWNERS, fiche `equipe/MalakTRJ.md` présente, aucune ligne d'un coéquipier supprimée. Approuvée. |
| #5 (chore(team): add hedimourali as Plateforme) | Format du commit et `Refs #1`, ligne Plateforme dans EQUIPE.md, les 3 placeholders `@LOGIN_INFRA` remplacés dans CODEOWNERS (`/infra/`, `/compose.yml`, `/stack.yml`), fiche `equipe/hedimourali.md` présente, aucune ligne d'un coéquipier supprimée. Approuvée. |
| #6 (chore(team): add Pitrox17 as API) | Format du commit et `Refs #1`, ligne API dans EQUIPE.md, dernier placeholder `@LOGIN_API` remplacé dans CODEOWNERS, fiche `equipe/Pitrox17.md` présente, aucune ligne d'un coéquipier supprimée. Suggestion : indiquer #6 dans sa fiche. Approuvée et mergée. |
| #19 (feat(api): dépôt de fichiers, suivi des jobs et métriques) | Conformité à `docs/CONTRAT.md` : ordre S3 → DynamoDB `PENDING` → SQS, 4 champs du message SQS, codes 202/400/413/500, `/status` (404 `job inconnu`), `/healthz` (`head_bucket`, 503), métriques `uploads_total`, `http_requests_total{route, code}`, `upload_bytes` compatibles avec le scrape Prometheus (#14) et le dashboard (#17). Hadolint relancé sur `api/Dockerfile`. Questions : l'option gunicorn `--no-control-socket` laisse-t-elle l'API `healthy` ? sortie de `check.sh api` à joindre ; suggestion de passer le job en `FAILED` si SQS échoue. Approuvée. Second passage après le commit `b98936d` (approbation annulée par le nouveau commit) : API `healthy` avec `--no-control-socket`, `check.sh api` 10/10 et image à 195 Mo, nouvelle section de `docs/DEPANNAGE.md` sur le dépôt resté `PENDING` relue. Approuvée à nouveau. |
| #21 (feat(worker): implement job processing, metrics and non-root image) | Conformité à `docs/CONTRAT.md` : item `DONE` complet (`put_item`, `filename` déduit de `key`), `NoSuchKey` → `FAILED` avec `fichier introuvable : <key>`, JSON invalide → `VisibilityTimeout=0` puis DLQ, `SIGTERM`, long polling, métriques sur 9100 compatibles avec #14 et #17. Hadolint relancé sur `worker/Dockerfile`. Changement demandé : si l'écriture de l'item `FAILED` échoue, le message est quand même supprimé (job perdu en `PENDING`). Suggestions : alertes SonarCloud `docker:S8541`/`S8544` (`--only-binary :all:`, verrouillage), ne finir que le message en cours après `SIGTERM`, `job_processing_seconds` mesuré seulement sur les succès. Request changes. Suivi du correctif `9b20302` : message rendu à la queue (`VisibilityTimeout=0`) si l'écriture `FAILED` échoue, lot interrompu après `SIGTERM` avec les messages restants rendus, `--only-binary :all:` dans le Dockerfile, durée mesurée pour tous les messages ; tests ajoutés et CI de `main` verte. Les 4 points sont traités. |

## Une difficulté rencontrée et comment je l'ai résolue

## Ce que j'ai appris d'un autre rôle

## Score `./scripts/check.sh <mon rôle>` en fin d'atelier

```text
(collez la sortie ici)
```
