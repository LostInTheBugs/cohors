# syntax=docker/dockerfile:1

# L'app ne voit plus /var/run/docker.sock : elle soumet ses simulations au
# service `worker` via un socket Unix partagé (voir docker-compose.yml). Cette
# image n'a donc PLUS besoin du client docker, et le conteneur tourne sans
# droits root (uid/gid : voir la directive USER ci-dessous, surchargée par
# compose via APP_UID).

# Base épinglée par digest d'index multi-arch (reproductibilité des builds) ;
# Dependabot (écosystème docker) met à jour le digest.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONUNBUFFERED=1

WORKDIR /app
# requirements.lock : versions exactes + empreintes (généré depuis requirements.txt, voir
# CONTRIBUTING.md) — une reconstruction installe exactement ce qui a été testé.
COPY requirements.lock VERSION ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY app ./app
COPY shared ./shared
COPY addon ./addon

# gid 10001 = groupe du socket du worker, partagé avec personne d'autre.
USER 1000:10001

ARG PORT=8030
ENV PORT=${PORT}
EXPOSE ${PORT}

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
