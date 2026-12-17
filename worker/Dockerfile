# syntax=docker/dockerfile:1

# Le worker de simulation : la SEULE partie qui voit /var/run/docker.sock.
# Minuscule et sans dépendances applicatives (python stdlib + le client docker
# pour lancer les conteneurs simc) ; il ne parle qu'à l'app, via un socket Unix.
# Tout ce qu'il reçoit est re-validé (shared/simvalidate.py) : il ne fait jamais
# confiance à ce que l'app lui envoie.

# Bases épinglées par digest d'index multi-arch (reproductibilité des builds) ;
# Dependabot (écosystème docker) met à jour les digests.
FROM docker:cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439 AS dockercli

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONUNBUFFERED=1
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /w
COPY VERSION ./VERSION
COPY worker ./worker
COPY shared ./shared

CMD ["python", "-m", "worker.simworker"]
