#!/usr/bin/env bash
# Test d'intégration de deploy/apply-update.py contre un VRAI Docker + compose v2.
#
# Pourquoi : les tests unitaires (tests/test_api.py) remplacent docker par un faux en
# mémoire. Ils prouvent la logique de l'updater, pas que les vraies commandes compose se
# comportent comme le faux le suppose : pull_policy par défaut (missing), labels OCI lus
# par `docker inspect`, `compose ps -q <service>`, `up -d --remove-orphans`, retour
# arrière. Ici on exécute le vrai script, avec les vraies commandes.
#
# Dispositif :
#   - registre local localhost:5000 (registry:2) — indispensable, `docker compose pull`
#     doit pouvoir télécharger les tags (une image seulement taguée en local échouerait) ;
#   - images minimales busybox (pas les images Cohors) qui dorment, avec un ARG VERSION
#     reporté dans le label org.opencontainers.image.version et un HEALTHCHECK simple
#     (fichier /healthy présent dans l'image, intervalle 500ms) pour que `up --wait` ait une
#     santé réelle à attendre ;
#   - copie de deploy/docker-compose.yml avec le préfixe ghcr.io/lostinthebugs/ remplacé
#     par localhost:5000/, ${COHORS_TAG} conservé, et les blocs qui dépendent de la vraie
#     app retirés (volumes, socket, healthchecks, ports, extra_hosts) ;
#   - copie de deploy/apply-update.py, un .env et un DATA_DIR temporaires.
#
# Scénarios :
#   a) V1 en marche, demande V2 -> ok, conteneurs et .env en V2
#   b) V2 en marche, demande V3 (le label annonce une AUTRE version que son tag) ->
#      échec, retour arrière en V2, .env épinglé V2, demande archivée en failed.json
#   c) relance immédiate -> aucun pull/up (mêmes IDs de conteneurs), échec conservé
#   d) installation sur :latest (pas de COHORS_TAG, :latest = V1), demande V3 ->
#      retour arrière vers V1, .env épinglé V1
#   e) V2 en marche, demande V4 (label CORRECT, healthcheck en échec : /healthy absent) ->
#      échec pour santé, retour arrière vers V2 vérifié par docker inspect (version + healthy)
#   f) V1 en marche, demande V2, l'updater est servi par un faux serveur HTTP local (RAW_BASE
#      de la copie de test pointé sur 127.0.0.1) -> mise à jour OK, deploy/apply-update.py
#      REMPLACÉ par le fichier du serveur, apply-update.py.bak présent, statut
#      updater_self_update = « ok : … »
#   g) compose ancien avec :latest ÉCRIT EN DUR, V1 en marche, demande V2 (≠ :latest) -> compose
#      corrigé (copie .bak), V2 en marche ; puis V4 malade -> retour arrière en V2
#
# Sortie en échec à la première vérification ratée (set -euo pipefail + assert).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REGISTRY="localhost:5000"
REGISTRY_CONTAINER="cohors-it-registry"
STARTED_REGISTRY=0

V1="2026.01.001"
V2="2026.01.002"
V3="2026.01.003"
V3_LABEL="2026.01.099"   # V3 cassée : le tag dit V3, le label annonce une autre version
V4="2026.01.004"        # V4 malade : label correct, healthcheck en échec (/healthy absent)

# `up --wait` échoue en quelques secondes sur un conteneur unhealthy (healthcheck 500ms,
# retries 1) : un petit délai suffit et garde le job sous la minute.
export UPDATE_WAIT_TIMEOUT="${UPDATE_WAIT_TIMEOUT:-20}"

fail() { echo "ÉCHEC: $*" >&2; exit 1; }
ok() { echo "OK: $*"; }
assert_eq() { # attendu obtenu message
  [ "$1" = "$2" ] || fail "$3 (attendu: '$1', obtenu: '$2')"
}
assert_contains() { # aiguille botte message
  case "$2" in *"$1"*) ;; *) fail "$3 ('$1' absent de: '$2')" ;; esac
}

WORK="$(mktemp -d "${TMPDIR:-/tmp}/cohors-update-it.XXXXXX")"
S1=""
S2=""
S3=""
S4=""
S5=""
HTTP_PID=""

compose() { # dir args...
  local dir="$1"; shift
  ( cd "$dir" && docker compose "$@" )
}
run_updater() { # dir [args...]
  local dir="$1"; shift
  ( cd "$dir" && python3 deploy/apply-update.py "$@" )
}
cid_of() { # dir service
  local out
  out="$(compose "$1" ps -q "$2")"
  [ -n "$out" ] || fail "aucun conteneur pour le service '$2'"
  printf '%s\n' "$out" | head -n1
}
label_of() { # dir service
  docker inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' \
    "$(cid_of "$1" "$2")"
}
health_of() { # dir service
  docker inspect --format '{{.State.Health.Status}}' "$(cid_of "$1" "$2")"
}
wait_healthy() { # dir service [max_s]
  local i max="${3:-30}"
  for i in $(seq 1 "$max"); do
    [ "$(health_of "$1" "$2")" = "healthy" ] && return 0
    sleep 1
  done
  fail "le service '$2' n'est pas devenu healthy en ${max}s (état: $(health_of "$1" "$2"))"
}
env_tag() { # dir
  grep -E '^COHORS_TAG=' "$1/.env" 2>/dev/null | tail -n1 | cut -d= -f2 || true
}
status_get() { # dir champ
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); v=d.get(sys.argv[2], ""); print(v)' \
    "$1/data/update-applier.json" "$2"
}

cleanup() {
  local rc=$?
  trap - EXIT
  set +e
  [ -n "$S1" ] && compose "$S1" down -v --remove-orphans >/dev/null 2>&1
  [ -n "$S2" ] && compose "$S2" down -v --remove-orphans >/dev/null 2>&1
  [ -n "$S3" ] && compose "$S3" down -v --remove-orphans >/dev/null 2>&1
  [ -n "$S4" ] && compose "$S4" down -v --remove-orphans >/dev/null 2>&1
  [ -n "$S5" ] && compose "$S5" down -v --remove-orphans >/dev/null 2>&1
  [ -n "$HTTP_PID" ] && kill "$HTTP_PID" >/dev/null 2>&1
  if [ "$STARTED_REGISTRY" = 1 ]; then
    docker rm -f "$REGISTRY_CONTAINER" >/dev/null 2>&1
  fi
  rm -rf "$WORK"
  exit "$rc"
}
trap cleanup EXIT

# --- 1. Registre local -------------------------------------------------------------
if ! curl -fsS -m 2 "http://$REGISTRY/v2/" >/dev/null 2>&1; then
  docker rm -f "$REGISTRY_CONTAINER" >/dev/null 2>&1 || true
  docker run -d --rm -p 127.0.0.1:5000:5000 --name "$REGISTRY_CONTAINER" registry:2 >/dev/null
  STARTED_REGISTRY=1
  for _ in $(seq 1 30); do
    curl -fsS -m 2 "http://$REGISTRY/v2/" >/dev/null 2>&1 && break
    sleep 1
  done
fi
curl -fsS -m 2 "http://$REGISTRY/v2/" >/dev/null || fail "registre local injoignable sur $REGISTRY"

# --- 2. Images minimales : trois versions poussées sur localhost:5000 --------------
mkdir -p "$WORK/ctx"
cat > "$WORK/Dockerfile" <<'EOF'
FROM busybox:1.36
ARG VERSION
ARG HEALTHY=1
LABEL org.opencontainers.image.version="$VERSION"
# Sante simple : un fichier present dans l image (HEALTHY=0 le retire -> unhealthy).
RUN [ "$HEALTHY" = "1" ] && touch /healthy || true
HEALTHCHECK --interval=500ms --timeout=2s --retries=1 --start-period=0s CMD test -f /healthy
# sleep est PID 1 : il ignore SIGTERM, docker attendrait 10 s par conteneur a chaque
# recreation (updater, retour arriere). SIGKILL rend l arret immediat, sans changer
# ce que le test verifie (pull, labels, ps -q, remove-orphans).
STOPSIGNAL SIGKILL
CMD ["sleep", "86400"]
EOF

build_and_push() { # tag label [healthy]
  docker build -q --build-arg "VERSION=$2" --build-arg "HEALTHY=${3:-1}" \
    -t "$REGISTRY/cohors:$1" -t "$REGISTRY/cohors-simworker:$1" \
    -f "$WORK/Dockerfile" "$WORK/ctx" >/dev/null
  docker push -q "$REGISTRY/cohors:$1" >/dev/null
  docker push -q "$REGISTRY/cohors-simworker:$1" >/dev/null
}
build_and_push "$V1" "$V1"
build_and_push "$V2" "$V2"
build_and_push "$V3" "$V3_LABEL"
build_and_push "$V4" "$V4" 0
# :latest = V1 (installation sans COHORS_TAG)
docker tag "$REGISTRY/cohors:$V1" "$REGISTRY/cohors:latest"
docker tag "$REGISTRY/cohors-simworker:$V1" "$REGISTRY/cohors-simworker:latest"
docker push -q "$REGISTRY/cohors:latest" >/dev/null
docker push -q "$REGISTRY/cohors-simworker:latest" >/dev/null
ok "images $V1, $V2, $V3 (label $V3_LABEL), $V4 (healthcheck en échec) et :latest poussées sur $REGISTRY"

# --- 3. Préparation d'un APP_DIR temporaire ---------------------------------------
prepare_app() { # dir
  local dir="$1"
  mkdir -p "$dir/deploy" "$dir/data"
  cp "$REPO_ROOT/deploy/apply-update.py" "$dir/deploy/apply-update.py"
  awk '
    # fin du bloc ignore : cle suivante (4 espaces) ou ligne racine /^[^ ]/
    skip && (/^    [a-zA-Z_]+:/ || /^[^ ]/) { skip=0 }
    # blocs de service qui dependent de la vraie app : retires
    /^    (healthcheck|volumes|ports|extra_hosts):/ { skip=1; next }
    skip { next }
    # bloc volumes: de premier niveau (simsock), en fin de fichier : retire
    /^volumes:/ { exit }
    { print }
  ' "$REPO_ROOT/deploy/docker-compose.yml" \
    | sed -E \
        -e "s#ghcr\.io/lostinthebugs/#${REGISTRY}/#g" \
        -e 's#container_name: cohors-app#container_name: cohors-it-app#' \
        -e 's#container_name: cohors-simworker#container_name: cohors-it-worker#' \
        -e 's#restart: unless-stopped#restart: "no"#' \
    > "$dir/docker-compose.yml"
  printf 'DATA_DIR=%s\n' "$dir/data" > "$dir/.env"
}
start_stack() { # dir
  compose "$1" pull -q
  compose "$1" up -d
}

# --- 4. Scénarios -----------------------------------------------------------------
echo "=== Scénario a : $V1 en marche, demande $V2 -> mise à jour ==="
S1="$WORK/s1"
prepare_app "$S1"
printf 'COHORS_TAG=%s\n' "$V1" >> "$S1/.env"
start_stack "$S1"
assert_eq "$V1" "$(label_of "$S1" app)" "a) app en $V1 avant la demande"
assert_eq "$V1" "$(label_of "$S1" worker)" "a) worker en $V1 avant la demande"
echo "{\"version\":\"$V2\",\"by\":\"integration\"}" > "$S1/data/update-request.json"
rc=0; run_updater "$S1" || rc=$?
assert_eq 0 "$rc" "a) apply-update.py doit réussir"
assert_eq "ok" "$(status_get "$S1" result)" "a) statut résultat"
assert_eq "$V2" "$(env_tag "$S1")" "a) .env épinglé sur $V2"
assert_eq "$V2" "$(label_of "$S1" app)" "a) app en $V2"
assert_eq "$V2" "$(label_of "$S1" worker)" "a) worker en $V2"
[ ! -e "$S1/data/update-request.json" ] || fail "a) demande encore présente après succès"
ok "scénario a"

echo "=== Scénario b : $V2 en marche, demande $V3 (label mensonger $V3_LABEL) -> échec + retour arrière ==="
echo "{\"version\":\"$V3\",\"by\":\"integration\"}" > "$S1/data/update-request.json"
rc=0; run_updater "$S1" || rc=$?
assert_eq 1 "$rc" "b) apply-update.py doit échouer"
assert_contains "retour à $V2 réussi, épinglé sur $V2" "$(status_get "$S1" result)" "b) statut de retour arrière"
assert_eq "$V3" "$(status_get "$S1" failed)" "b) version en échec"
assert_eq "$V2" "$(env_tag "$S1")" "b) .env épinglé sur $V2"
assert_eq "$V2" "$(label_of "$S1" app)" "b) app revenue en $V2"
assert_eq "$V2" "$(label_of "$S1" worker)" "b) worker revenu en $V2"
[ -f "$S1/data/update-request.failed.json" ] || fail "b) demande non archivée en update-request.failed.json"
[ ! -e "$S1/data/update-request.json" ] || fail "b) update-request.json encore présent"
[ ! -e "$S1/data/update-hold" ] || fail "b) update-hold créé alors que le retour arrière a réussi"
ok "scénario b"

echo "=== Scénario c : relance immédiate -> aucun pull ni up ==="
app_id_before="$(cid_of "$S1" app)"
worker_id_before="$(cid_of "$S1" worker)"
log_before="$(wc -l < "$S1/data/update.log")"
rc=0; run_updater "$S1" || rc=$?
assert_eq 0 "$rc" "c) relance sans demande doit sortir 0"
assert_eq "$app_id_before" "$(cid_of "$S1" app)" "c) conteneur app recréé par la relance"
assert_eq "$worker_id_before" "$(cid_of "$S1" worker)" "c) conteneur worker recréé par la relance"
assert_eq "$log_before" "$(wc -l < "$S1/data/update.log")" "c) journal modifié : la relance a exécuté quelque chose"
assert_contains "retour à $V2 réussi, épinglé sur $V2" "$(status_get "$S1" result)" "c) statut d'échec perdu"
assert_eq "$V3" "$(status_get "$S1" failed)" "c) version en échec perdue"
[ -f "$S1/data/update-request.failed.json" ] || fail "c) demande archivée disparue"
assert_eq "$V2" "$(env_tag "$S1")" "c) .env modifié par la relance"
ok "scénario c"

# Libère les noms de conteneurs (cohors-it-*) avant le scénario d
compose "$S1" down -v --remove-orphans >/dev/null

echo "=== Scénario d : installation :latest (=$V1, sans COHORS_TAG), demande $V3 -> retour à $V1 ==="
S2="$WORK/s2"
prepare_app "$S2"
if grep -q '^COHORS_TAG=' "$S2/.env"; then fail "d) COHORS_TAG déjà présent dans le .env initial"; fi
start_stack "$S2"
assert_eq "$V1" "$(label_of "$S2" app)" "d) app en $V1 via :latest"
assert_eq "$V1" "$(label_of "$S2" worker)" "d) worker en $V1 via :latest"
echo "{\"version\":\"$V3\",\"by\":\"integration\"}" > "$S2/data/update-request.json"
rc=0; run_updater "$S2" || rc=$?
assert_eq 1 "$rc" "d) apply-update.py doit échouer"
assert_contains "retour à $V1 réussi, épinglé sur $V1" "$(status_get "$S2" result)" "d) statut de retour arrière"
assert_eq "$V1" "$(env_tag "$S2")" "d) .env épinglé sur $V1"
assert_eq "$V1" "$(label_of "$S2" app)" "d) app revenue en $V1"
assert_eq "$V1" "$(label_of "$S2" worker)" "d) worker revenu en $V1"
[ -f "$S2/data/update-request.failed.json" ] || fail "d) demande non archivée en update-request.failed.json"
[ ! -e "$S2/data/update-hold" ] || fail "d) update-hold créé alors que le retour arrière a réussi"
ok "scénario d"

# Libère les noms de conteneurs (cohors-it-*) avant le scénario e
compose "$S2" down -v --remove-orphans >/dev/null

echo "=== Scénario e : $V2 en marche, demande $V4 (label correct, healthcheck en échec) -> échec santé + retour arrière ==="
S3="$WORK/s3"
prepare_app "$S3"
printf 'COHORS_TAG=%s\n' "$V2" >> "$S3/.env"
start_stack "$S3"
wait_healthy "$S3" app
wait_healthy "$S3" worker
assert_eq "$V2" "$(label_of "$S3" app)" "e) app en $V2 avant la demande"
assert_eq "$V2" "$(label_of "$S3" worker)" "e) worker en $V2 avant la demande"
echo "{\"version\":\"$V4\",\"by\":\"integration\"}" > "$S3/data/update-request.json"
rc=0; run_updater "$S3" || rc=$?
assert_eq 1 "$rc" "e) apply-update.py doit échouer sur la santé"
st="$(status_get "$S3" result)"
assert_contains "retour à $V2 réussi, épinglé sur $V2" "$st" "e) statut de retour arrière"
assert_contains "santé" "$st" "e) le statut doit mentionner la santé"
assert_eq "$V4" "$(status_get "$S3" failed)" "e) version en échec"
assert_eq "$V2" "$(env_tag "$S3")" "e) .env épinglé sur $V2"
assert_eq "$V2" "$(label_of "$S3" app)" "e) app revenue en $V2"
assert_eq "$V2" "$(label_of "$S3" worker)" "e) worker revenu en $V2"
assert_eq "healthy" "$(health_of "$S3" app)" "e) app en état healthy (docker inspect)"
assert_eq "healthy" "$(health_of "$S3" worker)" "e) worker en état healthy (docker inspect)"
[ -f "$S3/data/update-request.failed.json" ] || fail "e) demande non archivée en update-request.failed.json"
[ ! -e "$S3/data/update-hold" ] || fail "e) update-hold créé alors que le retour arrière a réussi"
ok "scénario e"

# Libère les noms de conteneurs (cohors-it-*) avant le scénario f
compose "$S3" down -v --remove-orphans >/dev/null

echo "=== Scénario f : auto-mise à jour de l'updater depuis un faux serveur HTTP local ==="
HTTP_PORT="$(python3 - <<'EOF'
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()
EOF
)"
mkdir -p "$WORK/www/$V2/deploy"
{ sed -E "s/^UPDATER_VERSION = \"[^\"]+\"/UPDATER_VERSION = \"${V2}\"/" "$REPO_ROOT/deploy/apply-update.py"
  printf '\n# SELF-UPDATED-BY-INTEGRATION\n'; } > "$WORK/www/$V2/deploy/apply-update.py"
python3 -m http.server "$HTTP_PORT" --bind 127.0.0.1 --directory "$WORK/www" >/dev/null 2>&1 &
HTTP_PID=$!
for _ in $(seq 1 30); do
  curl -fsS -m 2 "http://127.0.0.1:$HTTP_PORT/$V2/deploy/apply-update.py" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS -m 2 "http://127.0.0.1:$HTTP_PORT/$V2/deploy/apply-update.py" >/dev/null \
  || fail "f) faux serveur d'updater injoignable sur 127.0.0.1:$HTTP_PORT"
S4="$WORK/s4"
prepare_app "$S4"
printf 'COHORS_TAG=%s\n' "$V1" >> "$S4/.env"
sed -i "s#^RAW_BASE = .*#RAW_BASE = \"http://127.0.0.1:${HTTP_PORT}\"#" "$S4/deploy/apply-update.py"
grep -q "^RAW_BASE = \"http://127.0.0.1:${HTTP_PORT}\"" "$S4/deploy/apply-update.py" \
  || fail "f) RAW_BASE non patché dans la copie de test de l'updater"
start_stack "$S4"
echo "{\"version\":\"$V2\",\"by\":\"integration\"}" > "$S4/data/update-request.json"
rc=0; run_updater "$S4" || rc=$?
assert_eq 0 "$rc" "f) apply-update.py doit réussir"
assert_eq "ok" "$(status_get "$S4" result)" "f) statut résultat"
assert_eq "$V2" "$(label_of "$S4" app)" "f) app en $V2"
[ -f "$S4/deploy/apply-update.py.bak" ] || fail "f) sauvegarde apply-update.py.bak absente"
grep -q "SELF-UPDATED-BY-INTEGRATION" "$S4/deploy/apply-update.py" \
  || fail "f) le script n'a pas été remplacé par celui du serveur local"
grep -q "SELF-UPDATED-BY-INTEGRATION" "$S4/deploy/apply-update.py.bak" \
  && fail "f) la sauvegarde contient le nouveau script"
grep -q "UPDATER_VERSION = \"$V2\"" "$S4/deploy/apply-update.py" \
  || fail "f) marque UPDATER_VERSION non mise à jour"
assert_contains "ok : updater $V2" "$(status_get "$S4" updater_self_update)" "f) statut d'auto-mise à jour"
ok "scénario f"

# Libère les noms de conteneurs (cohors-it-*) avant le scénario g
compose "$S4" down -v --remove-orphans >/dev/null

echo "=== Scénario g : compose avec :latest en dur, demande $V2 puis $V4 (malade) ==="
S5="$WORK/s5"
prepare_app "$S5"
sed -i 's#:${COHORS_TAG:-latest}#:latest#' "$S5/docker-compose.yml"
assert_eq 2 "$(grep -c ':latest$' "$S5/docker-compose.yml")" "g) deux images en :latest en dur"
start_stack "$S5"
assert_eq "$V1" "$(label_of "$S5" app)" "g) app en $V1 via :latest"
echo "{\"version\":\"$V2\",\"by\":\"integration\"}" > "$S5/data/update-request.json"
rc=0; run_updater "$S5" || rc=$?
assert_eq 0 "$rc" "g) la mise à jour doit réussir"
assert_eq "$V2" "$(label_of "$S5" app)" "g) app en $V2"
assert_eq "$V2" "$(label_of "$S5" worker)" "g) worker en $V2"
assert_eq 1 "$(find "$S5" -maxdepth 1 -name 'docker-compose.yml.bak-*' | wc -l)" "g) copie du compose"
echo "{\"version\":\"$V4\",\"by\":\"integration\"}" > "$S5/data/update-request.json"
rc=0; run_updater "$S5" || rc=$?
assert_eq 1 "$rc" "g) $V4 malade doit échouer"
assert_eq "$V2" "$(label_of "$S5" app)" "g) app revenue en $V2"
[ ! -e "$S5/data/update-hold" ] || fail "g) update-hold créé alors que le retour arrière a réussi"
ok "scénario g"

echo "TOUS LES SCÉNARIOS D'INTÉGRATION ONT RÉUSSI"
