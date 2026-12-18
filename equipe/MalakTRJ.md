# Fiche individuelle — @MalakTRJ

Malak MOUKHLISSE — Worker (traitement des fichiers déposés).

## Rôle(s)

Worker

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| [#2](https://github.com/Reno-Y/Atelier_pipeline/pull/2) | chore(team): add MalakTRJ as Worker | Aucune (Refs #1) |
| [#21](https://github.com/Reno-Y/Atelier_pipeline/pull/21) | feat(worker): implement job processing, metrics and non-root image | [#16](https://github.com/Reno-Y/Atelier_pipeline/issues/16) |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| #  | |

## Une difficulté rencontrée et comment je l'ai résolue

Lors de la review de #21, Renaud (CI & Ops) a relevé un cas où un job pouvait être perdu. Quand le fichier S3 est absent, le worker écrit l'item `FAILED` puis supprime le message SQS. Si l'écriture dans DynamoDB échouait, le message était quand même supprimé : le job restait en `PENDING` pour toujours, sans aucun message pour le retenter.

J'ai appliqué une règle simple : le message n'est supprimé que si un état final (`DONE` ou `FAILED`) est bien écrit. Sinon, il est remis en visibilité 0 pour être retenté, puis part dans `jobs-dlq` après 3 réceptions. Un test unitaire simule une table DynamoDB absente et vérifie que le message revient dans la queue.

Dans le même commit, j'ai traité ses suggestions : après `SIGTERM`, seul le message en cours est terminé et le reste du lot est rendu à la queue ; `job_processing_seconds` mesure aussi les échecs ; `pip install --only-binary :all:` dans le `Dockerfile`.

## Ce que j'ai appris d'un autre rôle

La review CI & Ops m'a appris à raisonner sur le cycle de vie d'un message SQS plutôt que sur le seul code Python : un message supprimé trop tôt fait disparaître le travail, un message jamais supprimé est retraité puis part en DLQ. Elle m'a aussi montré les alertes SonarCloud sur le `Dockerfile` (`docker:S8541`, `docker:S8544`).

## Score `./scripts/check.sh worker` en fin d'atelier

```text
(collez la sortie ici)
```
