#!/usr/bin/env python3
"""Cohors — applicateur de mise à jour (côté hôte).

La demande est déposée par l'administration du site dans `data/update-request.json`.
Le conteneur de l'app n'a ni socket Docker ni privilèges (choix de sécurité) : il ne fait
que DEMANDER. Ce script, lancé par le timer systemd `cohors-update.timer`, applique.

    python3 deploy/apply-update.py            # applique la demande en attente (s'il y en a)
    python3 deploy/apply-update.py --dry-run  # n'applique rien : ni .env, ni Docker ;
                                              # met seulement à jour le statut et le journal

Modes :
  - images  (`image:` dans docker-compose.yml) : la version demandée est épinglée
    (`COHORS_TAG=<version>` dans `.env`), puis `docker compose pull` et `up -d --wait
    --wait-timeout <N>` (attente de la santé déclarée par les healthchecks des services).
    Après redémarrage, la version réellement tournée est vérifiée via le label OCI
    `org.opencontainers.image.version` ; une santé en échec comme un écart de version sont
    des échecs explicites — le panneau ne doit jamais annoncer une version qui ne tourne
    pas. L'épinglage rend le retour arrière possible ;
  - sources (`build:` dans docker-compose.yml) : archive de la version demandée téléchargée
    depuis GitHub dans un dossier temporaire, arborescence actuelle sauvegardée DURABLEMENT
    sous `DATA_DIR/update-backups/<horodatage>-<version précédente>` (hors `.env`/`data/`/
    `.git`), rsync, puis `up -d --remove-orphans --build --wait --wait-timeout <N>` — même
    attente de santé et même refus préalable d'un Compose sans `--wait` que le mode images.
    Un service malade est un ÉCHEC : l'arborescence précédente est restaurée et reconstruite
    avec la même attente, puis la sauvegarde est supprimée ; si ce retour arrière échoue,
    `update-hold` est créé (intervention requise) et la sauvegarde est CONSERVÉE (chemin
    exact dans le statut et dans `update-hold`) pour une restauration manuelle après
    redémarrage. Un dossier de sauvegarde à l'intérieur de APP_DIR hors exclusions rsync est
    refusé AVANT toute action (sinon `rsync --delete` l'effacerait).

Retour arrière (mode images) : la version précédemment tournée est DEMANDÉE explicitement
(`COHORS_TAG=<ancienne>` épinglé dans `.env`, puis `up` ; Compose télécharge l'image si elle
n'est plus en local, `pull_policy` par défaut = `missing`). Une installation qui suivait
`:latest` se retrouve donc épinglée sur la version qui tournait vraiment.

Échec réel (hors dry-run) : la demande est renommée `data/update-request.failed.json` — le
timer ne la reprend pas, une nouvelle demande depuis le panneau est le seul moyen de
réessayer. Si le retour arrière a ÉCHOUÉ, l'updater passe en état bloqué : il refuse toute
nouvelle demande jusqu'à ce qu'un admin supprime `data/update-hold` (chemin indiqué dans le
statut et le README).

Auto-mise à jour (mode images) : après une mise à jour RÉUSSIE vers `X` (santé et version
vérifiées), le script récupère `deploy/apply-update.py` AU TAG X
(https://raw.githubusercontent.com/LostInTheBugs/cohors/X/deploy/apply-update.py, figé sur le
tag), vérifie qu'il compile (`python3 -m py_compile`) et que sa marque `UPDATER_VERSION` est
celle de X ou compatible, puis le remplace ATOMIQUEMENT (écriture à côté puis os.replace,
l'ancien conservé en `apply-update.py.bak`). Un échec est noté dans le statut
(`updater_self_update`) sans faire échouer la mise à jour. En mode sources, le rsync de la
mise à jour remplace déjà `deploy/apply-update.py` : rien de plus n'est fait.

Écrit `data/update-applier.json` (battement de cœur + dernier résultat, lu par le site)
et journalise dans `data/update.log`.

Le mode `--dry-run` n'applique rien : ni `.env`, ni Docker ; il met seulement à jour le
statut (`data/update-applier.json`) et le journal (`data/update.log`) de l'updater — le
panneau d'administration lit ce statut pour afficher « dry-run ok ».
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path, PurePosixPath

APP_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Le MÊME dossier de données que le déploiement : variable d'environnement, sinon
    `DATA_DIR=` du `.env` posé à côté du compose, sinon `./data`. (Se tromper de dossier
    ferait écrire le battement de cœur là où le site ne le lit pas — vécu en prod.)"""
    from_env = os.environ.get("DATA_DIR", "").strip()
    if from_env:
        return Path(from_env)
    try:
        for line in (APP_DIR / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DATA_DIR="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return Path(value)
    except OSError:
        pass
    return APP_DIR / "data"


DATA_DIR = data_dir()
REQ = DATA_DIR / "update-request.json"
STATUS = DATA_DIR / "update-applier.json"
LOG = DATA_DIR / "update.log"
FAILED_REQ = DATA_DIR / "update-request.failed.json"
HOLD = DATA_DIR / "update-hold"
REPO = "LostInTheBugs/cohors"
# Marque de version de CE script, recopiée dans le statut (`updater_version`) et vérifiée par
# l'auto-mise à jour : un fichier récupéré au tag X doit porter X ou une marque compatible.
# À bumper avec la release (VERSION) — sinon une mise à jour vers la nouvelle version garde
# simplement l'updater courant (jamais d'échec de la mise à jour pour autant).
UPDATER_VERSION = "2026.12.006-b4"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO}"
VERSION_RE = re.compile(r"^\d{4}\.\d{2}\.\d{3}(?:-[bc]\d+)?$")
DRY = "--dry-run" in sys.argv
STATS_PASSES = "--verbose" in sys.argv   # journalise aussi les passages sans demande
WAIT_TIMEOUT_DEFAULT = 180   # secondes laissées aux services pour devenir « healthy »


def log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"[{stamp}] {message}\n")
    print(f"[{stamp}] {message}", flush=True)


def status(**updates) -> None:
    data = {}
    try:
        loaded = json.loads(STATUS.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        data = {}
    data["updater_version"] = UPDATER_VERSION   # toujours la version du script qui écrit
    data["seen_at"] = time.time()
    data.update(updates)
    STATUS.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def run(cmd: list[str]) -> None:
    log("exécute : " + " ".join(cmd))
    if DRY:
        return
    res = subprocess.run(cmd, cwd=APP_DIR, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} — code {res.returncode} : {(res.stderr or res.stdout).strip()[-400:]}")


def wait_timeout() -> int:
    """Délai (secondes) laissé aux services pour devenir « healthy » après le `up`
    (`--wait-timeout`). La variable d'environnement `UPDATE_WAIT_TIMEOUT` le surcharge ; une
    valeur absente, non numérique ou <= 0 retombe sur WAIT_TIMEOUT_DEFAULT."""
    raw = os.environ.get("UPDATE_WAIT_TIMEOUT", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
        log(f"UPDATE_WAIT_TIMEOUT invalide ({raw!r}) : {WAIT_TIMEOUT_DEFAULT} s utilisé")
    return WAIT_TIMEOUT_DEFAULT


def _compose_up_wait_cmd(*, build: bool = False) -> list[str]:
    """Commande `up` de la mise à jour ET du retour arrière. `--wait` attend que chaque
    service soit « healthy » (ceux sans healthcheck : « running ») ; Compose sort en erreur
    (code 1) si un service devient « unhealthy » ou dépasse `--wait-timeout` (doc
    `docker compose up` : « If the process encounters an error, the exit code for this
    command is 1 »). `build=True` (mode sources) ajoute `--build` : la même attente de
    santé s'applique à l'image reconstruite."""
    cmd = ["docker", "compose", "up", "-d", "--remove-orphans"]
    if build:
        cmd.append("--build")
    cmd += ["--wait", "--wait-timeout", str(wait_timeout())]
    return cmd


def compose_supports_wait() -> bool:
    """`--wait` existe depuis Docker Compose v2.1.1 : sur un Compose plus ancien la commande
    sortirait en erreur. On refuse la mise à jour AVANT toute action (ni pull, ni up), avec
    un message qui dit quoi mettre à jour — jamais de repli silencieux sans attente."""
    out = _docker_stdout(["docker", "compose", "up", "--help"])
    return "--wait" in out and "--wait-timeout" in out


def _up_with_wait(*, build: bool = False) -> None:
    """`up` qui attend la santé des services. Un service « unhealthy » ou hors délai fait
    échouer Compose : le message nomme la cause d'après sa sortie (« container … is
    unhealthy ») au lieu d'un code de retour brut."""
    try:
        run(_compose_up_wait_cmd(build=build))
    except RuntimeError as exc:
        detail = str(exc)
        low = detail.lower()
        if "unhealthy" in low or "healthy" in low or "timeout" in low or "timed out" in low:
            raise RuntimeError(
                f"service pas en bonne santé (--wait, délai {wait_timeout()} s) : {detail}"
            ) from exc
        raise


def source_mode() -> bool:
    try:
        text = (APP_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(r"^[ \t]+build:", text, re.M) is not None


def set_env_tag(version: str) -> None:
    """Épingle `COHORS_TAG=<version>` dans le `.env` de APP_DIR (le compose lit
    `${COHORS_TAG:-latest}`) : met à jour la ligne existante ou l'ajoute en fin de fichier ;
    les autres lignes sont conservées telles quelles."""
    env = APP_DIR / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == "COHORS_TAG":
            lines[i] = f"COHORS_TAG={version}"
            break
    else:
        lines.append(f"COHORS_TAG={version}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"COHORS_TAG={version} épinglé dans {env}")


def get_env_tag() -> str | None:
    """Valeur courante de `COHORS_TAG` dans le `.env` de APP_DIR, ou `None` s'il est absent."""
    try:
        lines = (APP_DIR / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() == "COHORS_TAG":
            return value
    return None


def restore_env_tag(previous: str | None) -> None:
    """Remet `COHORS_TAG` dans son état précédent (valeur, ou absence) après un échec :
    le prochain `docker compose up` (reboot, restart) ne doit pas démarrer une version
    qui n'a pas marché."""
    env = APP_DIR / ".env"
    if not env.exists():
        return
    lines = env.read_text(encoding="utf-8").splitlines()
    if previous is None:
        lines = [l for l in lines if l.partition("=")[0].strip() != "COHORS_TAG"]
    else:
        for i, line in enumerate(lines):
            if line.partition("=")[0].strip() == "COHORS_TAG":
                lines[i] = f"COHORS_TAG={previous}"
                break
        else:
            lines.append(f"COHORS_TAG={previous}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"COHORS_TAG restauré : {previous if previous is not None else '(absent)'}")


def _docker_stdout(cmd: list[str]) -> str:
    """Commande docker dont on veut la sortie texte (échec = RuntimeError, comme run())."""
    res = subprocess.run(cmd, cwd=APP_DIR, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} — code {res.returncode} : {(res.stderr or res.stdout).strip()[-400:]}")
    return res.stdout.strip()


def verify_running_version(version: str) -> None:
    """Vérifie que les conteneurs réellement démarrés portent la version demandée : label OCI
    `org.opencontainers.image.version`, publié par le workflow d'image (docker/metadata-action,
    `type=ref,event=tag` → la valeur est le tag tiré). Un écart = statut en échec : le panneau
    « version X appliquée » ne doit jamais mentir."""
    for service in ("app", "worker"):
        cid = _docker_stdout(["docker", "compose", "ps", "-q", service])
        if not cid:
            raise RuntimeError(f"service « {service} » absent après le démarrage")
        label = _docker_stdout(["docker", "inspect", "--format",
                                '{{index .Config.Labels "org.opencontainers.image.version"}}', cid])
        if label != version:
            raise RuntimeError(f"« {service} » tourne en version {label or 'inconnue (label OCI absent)'}"
                               f" — {version} demandée")


def running_version() -> str | None:
    """Version réellement tournée avant la mise à jour : label OCI
    `org.opencontainers.image.version` des conteneurs `app` et `worker` (mêmes commandes que
    verify_running_version). Retourne `None` si aucun conteneur ne tourne ou si le label est
    absent (première installation, image sans label) : on ne peut alors prétendre à aucun
    retour arrière. Si les deux services divergent déjà, la version de `app` fait référence."""
    seen: dict[str, str] = {}
    for service in ("app", "worker"):
        cid = _docker_stdout(["docker", "compose", "ps", "-q", service])
        if not cid:
            continue
        label = _docker_stdout(["docker", "inspect", "--format",
                                '{{index .Config.Labels "org.opencontainers.image.version"}}', cid])
        if label:
            seen[service] = label
    if not seen:
        return None
    return seen.get("app") or seen.get("worker")


def _attach_failure_status(exc: BaseException, message: str) -> None:
    """Accroche le statut du retour arrière à l'exception d'origine (relancée telle quelle :
    main() garde la gestion de l'échec) pour que `update-applier.json` dise ce qui tourne
    vraiment, et le journalise."""
    try:
        exc.rollback_status = message   # type: ignore[attr-defined]
    except Exception:                   # exception exotique sans __dict__ : le log suffit
        pass
    log(message)


def _restore_after_failed_up(previous_running: str) -> str:
    """Demande explicitement l'ancienne version : épingle `COHORS_TAG=<previous_running>`
    dans `.env` puis relance `docker compose up -d --remove-orphans --wait --wait-timeout`
    (le retour arrière attend aussi la santé). Compose télécharge
    l'image si elle n'est pas en local (`pull_policy` par défaut = `missing`), donc le
    retour arrière ne dépend pas d'une image `:latest` locale qui pourrait ne plus être
    celle qui tournait. Conséquence voulue : une installation sur `:latest` se retrouve
    épinglée sur la version qui tourne vraiment. Vérifie ensuite que cette version tourne
    vraiment. Retourne le message de statut : réussi (épinglé), ou ÉCHOUÉ (intervention
    requise, chemin du fichier de déblocage `update-hold` inclus)."""
    try:
        set_env_tag(previous_running)
        _up_with_wait()
        verify_running_version(previous_running)
    except Exception as rollback_exc:
        return (f"échec, retour à {previous_running} ÉCHOUÉ : intervention requise"
                f" — bloqué, supprimez {HOLD} pour débloquer ({rollback_exc})")
    return f"échec, retour à {previous_running} réussi, épinglé sur {previous_running}"


# Lignes `image:` de Cohors dans le compose, quel que soit le registre.
_IMAGE_RE = re.compile(
    r"""^(?P<head>[ \t]+image:[ \t]*["']?)(?P<repo>[^\s"'#]*?/cohors(?:-simworker)?)"""
    r"""(?P<ref>[:@][^\s"'#]+)?(?P<tail>["']?[ \t]*(?:#.*)?)$""", re.M)


def ensure_compose_follows_tag() -> None:
    """Vérifie que les images Cohors du compose suivent bien `COHORS_TAG`.

    Les installations antérieures à 2026.12.001 ont `:latest` ÉCRIT EN DUR : épingler une version dans
    `.env` n'y a aucun effet. Une bêta ne s'installerait jamais et, après une version cassée, le retour
    arrière relancerait la même image. `:latest` (ou aucun tag) est donc remplacé par
    `${COHORS_TAG:-latest}` — strictement équivalent tant que COHORS_TAG est absent — après une copie
    `docker-compose.yml.bak-<horodatage>` ; le reste du fichier n'est pas touché. Une image figée
    autrement (version, digest) est un choix de l'administrateur : refus clair AVANT toute action."""
    path = APP_DIR / "docker-compose.yml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"lecture de {path} impossible : {exc}. Aucune action n'a été effectuée.")
    hard, frozen = [], []
    for m in _IMAGE_RE.finditer(text):
        ref = m.group("ref") or ""
        if "COHORS_TAG" in ref:
            continue
        (hard if ref in ("", ":latest") else frozen).append(m.group("repo") + ref)
    if frozen:
        raise RuntimeError(
            f"{path} fige l'image {', '.join(frozen)} : la mise à jour n'aurait aucun effet. Remplacez "
            "la version par ${COHORS_TAG:-latest}. Aucune action n'a été effectuée.")
    if not hard:
        return

    def follow(m: re.Match) -> str:
        if (m.group("ref") or "") not in ("", ":latest"):
            return m.group(0)
        return f"{m.group('head')}{m.group('repo')}:${{COHORS_TAG:-latest}}{m.group('tail')}"

    backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        shutil.copy2(path, backup)
        path.write_text(_IMAGE_RE.sub(follow, text), encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            f"{path} utilise :latest en dur et n'a pas pu être corrigé ({exc}). Remplacez :latest par "
            ":${COHORS_TAG:-latest} sur les deux lignes image. Aucun conteneur n'a été modifié.")
    log(f"{path.name} : :latest remplacé par ${{COHORS_TAG:-latest}} (copie dans {backup.name})")


def _archive_request() -> None:
    """Écarte la demande après un échec réel : elle est renommée
    `update-request.failed.json` pour que le timer ne la reprenne pas toutes les 5 minutes.
    Le panneau ne lit que `update-request.json` : la demande disparaît de « demande en
    cours », le statut d'échec reste affiché et une nouvelle demande admin est le seul
    moyen de réessayer."""
    try:
        REQ.replace(FAILED_REQ)
    except FileNotFoundError:
        pass


def apply_images(version: str) -> None:
    """Mode images : épingler la version demandée dans `.env` (COHORS_TAG), puis pull + up.
    Sans épinglage, impossible de savoir quelle image tourne ni de revenir en arrière.
    Le dry-run n'écrit ni `.env` ni Docker (seuls le statut et le journal de l'updater sont
    mis à jour par main()) : il annonce seulement ce qu'il ferait.

    Retour arrière (audit 2026-12) : restaurer `.env` n'est que la moitié du travail —
    l'état qui compte est ce qui TOURNE. La version réellement tournée avant la mise à jour
    est mémorisée (labels OCI des conteneurs app et worker) en plus de `COHORS_TAG`.
    Le `up` et celui du retour arrière attendent la santé (`--wait --wait-timeout`, voir
    `_up_with_wait`) : un service « unhealthy » ou hors délai est un échec comme un écart de
    version, et déclenche le même retour arrière. Un Compose sans `--wait` est refusé AVANT
    toute action (`compose_supports_wait`). Échec
    pendant `pull` : rien n'a été remplacé, restaurer `.env` suffit. Échec après le début
    de `up` : la version précédente est DEMANDÉE explicitement (`_restore_after_failed_up`
    épingle `COHORS_TAG=<previous_running>` puis relance `docker compose up -d
    --remove-orphans`), puis vérifiée (verify_running_version) ; le statut dit « réussi,
    épinglé sur X ». Aucune version ne tournait avant (première installation, label
    absent) : `.env` restauré, aucun retour arrière n'est prétendu. L'exception d'origine
    est toujours relancée, avec le statut du retour arrière accroché dessus."""
    if DRY:
        log(f"dry-run : écrirait COHORS_TAG={version} dans .env ; "
            "`docker compose pull` et `up -d --wait` non exécutés")
        return
    if not compose_supports_wait():
        raise RuntimeError(
            "docker compose ne connaît pas l'option --wait (Docker Compose trop ancien) : "
            "mettez à jour Docker Compose (v2.1.1 ou plus récent — "
            "https://docs.docker.com/compose/install/). Aucune action n'a été effectuée.")
    ensure_compose_follows_tag()
    env = APP_DIR / ".env"
    previous = get_env_tag()   # valeur précédente, ou None (absence) : restaurée en cas d'échec
    env_existed = env.exists()
    previous_running = running_version()   # ce qui tourne VRAIMENT avant la mise à jour

    def restore_env_file() -> None:
        if env_existed:
            restore_env_tag(previous)
        else:
            env.unlink(missing_ok=True)   # .env créé par l'applicateur : retour à la case départ

    set_env_tag(version)
    try:
        run(["docker", "compose", "pull"])
    except Exception as exc:
        restore_env_file()
        _attach_failure_status(exc, "échec pendant pull, rien n'a changé")
        raise
    try:
        _up_with_wait()
        verify_running_version(version)
    except Exception as exc:
        restore_env_file()
        if previous_running is None:
            _attach_failure_status(
                exc, "échec, aucune version précédente connue (première installation ou"
                     " label OCI absent) : pas de retour arrière")
        else:
            _attach_failure_status(exc, _restore_after_failed_up(previous_running))
        raise


def _safe_members(tar) -> list:
    """Valide les membres avant extraction (audit 2026-12).

    Même logique que _extract_backup (app/routers/admin_backup.py), dupliquée ici parce que
    ce script est AUTONOME sur l'hôte : il tourne avant l'application et ne peut pas importer
    app/. RuntimeError dès qu'un membre est dangereux — chemin absolu, composant « .. », ou
    type autre que fichier/dossier (symlink, hardlink, device…) : une telle archive est un
    artefact compromis, la mise à jour est refusée, pas nettoyée.
    """
    safe = []
    for m in tar.getmembers():
        # `removeprefix` et non `lstrip` : lstrip("./") retire TOUTES les occurrences des
        # caractères '.' et '/' en tête — « ../evil » devenait « evil » et passait les
        # contrôles (audit 2026-12). C'est le nom BRUT qui est validé.
        name = m.name.removeprefix("./")
        if name.startswith("/") or ".." in PurePosixPath(name).parts:
            raise RuntimeError(f"archive refusée : membre au chemin non sûr {m.name!r}")
        if not (m.isfile() or m.isdir()):
            raise RuntimeError(f"archive refusée : membre autre qu'un fichier ou dossier {m.name!r}")
        safe.append(m)
    return safe


# Exclusions rsync du mode sources : ni les données, ni la config locale, ni l'historique
# git ne sont remplacés (mêmes listes pour la sauvegarde, la synchro et le retour arrière).
SOURCE_EXCLUDES = [".env", "data/", ".git", "__pycache__", "docker-compose.override.yml"]


def _rsync_excludes() -> list[str]:
    args: list[str] = []
    for item in SOURCE_EXCLUDES:
        args += ["--exclude", item]
    return args


def _backups_root() -> Path:
    """Dossier PERSISTANT des sauvegardes du mode sources, sous DATA_DIR (jamais /tmp :
    /tmp est souvent un tmpfs vidé au redémarrage, ou nettoyé par systemd-tmpfiles, or un
    admin qui répare redémarre souvent)."""
    return DATA_DIR / "update-backups"


def _check_backups_location() -> Path:
    """Refuse AVANT toute action si la sauvegarde pouvait être emportée par le
    `rsync --delete` de la synchro source. Deux cas autorisés : hors de APP_DIR (jamais
    touché par rsync), ou dans APP_DIR sous une exclusion de premier niveau (data/ par
    défaut). Sinon RuntimeError clair, sans téléchargement ni écriture."""
    root = _backups_root().resolve()
    app = APP_DIR.resolve()
    try:
        rel = root.relative_to(app)
    except ValueError:
        return root
    excluded = {ex.rstrip("/") for ex in SOURCE_EXCLUDES}
    if not rel.parts or rel.parts[0] not in excluded:
        raise RuntimeError(
            f"dossier de sauvegarde refusé : {root} est dans {app} hors des exclusions "
            f"rsync ({', '.join(SOURCE_EXCLUDES)}) — une synchronisation --delete "
            f"l'effacerait. Placez DATA_DIR hors de APP_DIR ou sous data/ "
            f"(par exemple DATA_DIR=/srv/cohors-data). Aucune action n'a été effectuée.")
    return root


def _new_backup_dir(root: Path, previous_version: str) -> Path:
    """Crée et retourne `<root>/<horodatage>-<version précédente>` (suffixe -2, -3… si
    deux mises à jour tombent dans la même seconde)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", previous_version or "inconnue") or "inconnue"
    base = f"{stamp}-{safe}"
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / base
    n = 1
    while candidate.exists():
        n += 1
        candidate = root / f"{base}-{n}"
    candidate.mkdir()
    return candidate


def _app_version() -> str:
    try:
        return (APP_DIR / "VERSION").read_text(encoding="utf-8").strip() or "inconnue"
    except OSError:
        return "inconnue"


def _prune_old_backups(keep: Path | None = None) -> None:
    """Ménage disque : supprime les anciennes sauvegardes de update-backups/ au début
    d'une nouvelle mise à jour. JAMAIS tant que update-hold existe : on ne supprime rien
    sur une installation en attente de réparation manuelle."""
    if HOLD.exists():
        return
    root = _backups_root()
    if not root.is_dir():
        return
    for entry in root.iterdir():
        if keep is not None and entry.resolve() == keep.resolve():
            continue
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as exc:
            log(f"nettoyage de l'ancienne sauvegarde {entry} impossible : {exc}")


def _restore_source_tree(backup: Path) -> str:
    """Retour arrière du mode sources : remet l'arborescence sauvegardée avant la synchro
    (rsync --delete, mêmes exclusions qu'à l'aller : .env et data/ restent intacts) puis
    reconstruit et redémarre avec la MÊME attente de santé. Retourne le message de statut :
    réussi, ou ÉCHOUÉ (intervention requise — main() crée alors `update-hold` ; le chemin
    de la sauvegarde conservée y figure, ainsi que dans le statut)."""
    try:
        run(["rsync", "-a", "--delete", *_rsync_excludes(),
             f"{backup}/", f"{APP_DIR}/"])
        _up_with_wait(build=True)
    except Exception as rollback_exc:
        return ("échec, retour à l'arborescence précédente ÉCHOUÉ : mode sources,"
                f" intervention requise — copie de la version précédente conservée dans"
                f" {backup} ; supprimez {HOLD} pour débloquer ({rollback_exc})")
    return "échec, retour à l'arborescence précédente réussi (mode sources)"


def apply_sources(version: str) -> None:
    """Mode sources : télécharger l'archive de la version, sauvegarder l'arborescence
    actuelle (hors .env/data/.git), rsync, puis `up -d --build --wait --wait-timeout` — la
    même attente de santé que le mode images, avec le même refus préalable si Compose ne
    connaît pas `--wait`. Un service malade est un ÉCHEC : l'arborescence précédente est
    restaurée et reconstruite avec la même attente ; si ce retour arrière échoue aussi,
    `main()` crée `update-hold` (intervention requise, pas de relance en boucle)."""
    if shutil.which("rsync") is None:
        raise RuntimeError("rsync absent sur l'hôte")
    url = f"https://github.com/{REPO}/archive/refs/tags/{version}.tar.gz"
    if DRY:
        log(f"dry-run : téléchargerait {url}, puis rsync + "
            "docker compose up -d --build --wait")
        return
    if not compose_supports_wait():
        raise RuntimeError(
            "docker compose ne connaît pas l'option --wait (Docker Compose trop ancien) : "
            "mettez à jour Docker Compose (v2.1.1 ou plus récent — "
            "https://docs.docker.com/compose/install/). Aucune action n'a été effectuée.")
    backups_root = _check_backups_location()   # refuse AVANT téléchargement/écriture
    log(f"télécharge {url}")
    tmp = Path(tempfile.mkdtemp(prefix="cohors-update-"))
    backup: Path | None = None
    keep_backup = False
    try:
        archive = tmp / "src.tar.gz"
        urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive) as tar:
            members = _safe_members(tar)   # validés AVANT extraction (audit 2026-12)
            try:
                tar.extractall(tmp / "src", members=members, filter="data")
            except TypeError:      # Python antérieur à 3.12 : pas de filtre natif
                # Les membres sont validés ci-dessus (nom + type) : l'extraction sans filtre
                # ne voit que des fichiers et dossiers réguliers, plus aucun chemin dangereux.
                tar.extractall(tmp / "src", members=members)
        roots = [p for p in (tmp / "src").iterdir() if p.is_dir()]
        if not roots or not (roots[0] / "docker-compose.yml").exists():
            raise RuntimeError("archive inattendue (docker-compose.yml absent)")
        # Copie PERSISTANTE de l'arborescence actuelle AVANT toute écriture : c'est elle qui
        # permet le retour arrière — et la réparation manuelle si ce retour arrière échoue,
        # y compris après un redémarrage (pas dans /tmp).
        backup = _new_backup_dir(backups_root, _app_version())
        try:
            run(["rsync", "-a", *_rsync_excludes(), f"{APP_DIR}/", f"{backup}/"])
        except Exception:
            # La copie elle-même a échoué (disque plein…) : rien n'a été écrit dans
            # APP_DIR, on retire la copie partielle et on s'arrête.
            shutil.rmtree(backup, ignore_errors=True)
            backup = None
            raise
        _prune_old_backups(keep=backup)
        try:
            run(["rsync", "-a", "--delete", *_rsync_excludes(),
                 f"{roots[0]}/", f"{APP_DIR}/"])
            _up_with_wait(build=True)
        except Exception as exc:
            note = _restore_source_tree(backup)
            if "ÉCHOUÉ" in note:
                keep_backup = True
                try:
                    exc.rollback_backup = str(backup)   # type: ignore[attr-defined]
                except Exception:
                    pass
            _attach_failure_status(exc, note)
            raise
    finally:
        if backup is not None and not keep_backup:
            shutil.rmtree(backup, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def _version_key(version: str) -> tuple | None:
    """Clé de comparaison des versions, même ordre que l'app (bêta < stable < correction) ;
    None si le format n'est pas reconnu. Comparaison numérique (b10 > b9)."""
    m = re.fullmatch(r"(\d{4})\.(\d{2})\.(\d{3})(?:-([bc])(\d+))?", str(version or "").strip())
    if not m:
        return None
    year, month, build, kind, num = m.groups()
    rank = 0 if kind == "b" else (2 if kind == "c" else 1)
    return (int(year), int(month), int(build), rank, int(num) if num else 0)


def _updater_mark(text: str) -> str | None:
    m = re.search(r'^UPDATER_VERSION\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1) if m else None


def _updater_mark_compatible(mark: str | None, version: str) -> bool:
    """Marque du fichier récupéré AU TAG `version` : elle doit être celle du tag ou
    compatible — même base CalVer et marque <= version (une stable reprend le code de sa
    dernière bêta sans forcément rebumper la marque du script). Marque absente, illisible,
    d'une autre base ou POSTÉRIEURE au tag : refusée (le fichier ne vient pas de ce tag)."""
    if not mark or not VERSION_RE.match(mark) or not VERSION_RE.match(version):
        return False
    mk, vk = _version_key(mark), _version_key(version)
    if mk is None or vk is None:
        return False
    return mk[:3] == vk[:3] and mk <= vk


def self_update(version: str) -> str:
    """Auto-mise à jour de l'updater de l'hôte après une mise à jour RÉUSSIE vers `version`.

    Le fichier vient de GitHub en HTTPS, figé sur le tag de la version qui vient d'être
    validée (santé + label OCI vérifiés) — même source et même confiance que l'image. Il est
    contrôlé (compilation `python3 -m py_compile` + marque UPDATER_VERSION compatible), écrit
    À CÔTÉ de la cible puis installé par `os.replace` (atomique, même système de fichiers) ;
    l'ancien script est conservé en `apply-update.py.bak`. Ne lève jamais : retourne un
    message pour le statut (« ok : … » ou « échec : … — ancien updater conservé ») — un
    échec ici ne fait PAS échouer la mise à jour. En mode sources, le rsync a déjà remplacé
    le script : cette fonction n'est pas appelée."""
    target = APP_DIR / "deploy" / "apply-update.py"
    if not target.is_file():
        return f"échec : {target} absent — ancien updater conservé"
    url = f"{RAW_BASE}/{version}/deploy/apply-update.py"
    tmp = target.with_name(target.name + ".new")
    backup = target.with_name(target.name + ".bak")
    try:
        urllib.request.urlretrieve(url, tmp)
        check = subprocess.run([sys.executable, "-m", "py_compile", str(tmp)],
                               capture_output=True, text=True)
        if check.returncode != 0:
            raise RuntimeError("py_compile : " + (check.stderr or check.stdout).strip()[-200:])
        try:
            text = tmp.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"lecture impossible : {exc}")
        mark = _updater_mark(text)
        if not _updater_mark_compatible(mark, version):
            raise RuntimeError(
                f"marque UPDATER_VERSION {mark!r} incompatible avec le tag {version}")
        saved_mode = os.stat(target).st_mode & 0o777
        shutil.copy2(target, backup)          # ancien script gardé tel quel
        try:
            os.chmod(tmp, saved_mode)
        except OSError:
            pass
        os.replace(tmp, target)               # remplacement atomique
        return f"ok : updater {mark} récupéré au tag {version} (ancien dans {backup.name})"
    except Exception as exc:  # noqa: BLE001 — jamais d'échec de la mise à jour pour ça
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return f"échec : {type(exc).__name__} : {exc} — ancien updater conservé"[:400]


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    blocked = ("échec, bloqué : retour arrière échoué, intervention requise"
               f" — supprimez {HOLD} pour débloquer")
    try:
        held = json.loads(HOLD.read_text(encoding="utf-8")) if HOLD.exists() else {}
    except (OSError, ValueError):
        held = {}
    held_backup = str(held.get("backup") or "") if isinstance(held, dict) else ""
    if held_backup:
        blocked = ("échec, bloqué : retour arrière échoué, intervention requise — copie de la"
                   f" version précédente conservée dans {held_backup} ; supprimez {HOLD}"
                   f" pour débloquer")
    if HOLD.exists():
        if REQ.exists():
            if not DRY:
                _archive_request()
            log(f"bloqué : demande refusée — supprimez {HOLD} pour débloquer")
            status(result=blocked[:1000], running="", running_at=0, blocked=True)
            return 1
        if STATS_PASSES:
            log("bloqué : aucune demande traitée")
        status(result=blocked[:1000], blocked=True)
        return 0
    if not REQ.exists():
        if STATS_PASSES:            # journal discret : un passage sans demande n'a rien à faire
            log("aucune demande en attente")
        prev = {}
        try:
            loaded = json.loads(STATUS.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prev = loaded
        except (OSError, ValueError):
            prev = {}
        prev_result = str(prev.get("result") or "")
        if prev_result.startswith(("échec", "bloqué", "version refusée", "demande illisible")):
            status()                # conserve le dernier échec affiché au panneau
        else:
            status(result="attente")
        return 0
    try:
        payload = json.loads(REQ.read_text(encoding="utf-8"))
        version = str(payload.get("version") or "").strip()
        by = str(payload.get("by") or "?")
    except (OSError, ValueError) as exc:
        log(f"demande illisible : {exc}")
        REQ.unlink(missing_ok=True)
        status(result="demande illisible")
        return 1
    if not VERSION_RE.match(version):
        log(f"version refusée : {version!r}")
        REQ.unlink(missing_ok=True)
        status(result=f"version refusée : {version}"[:300])
        return 1
    mode = "sources" if source_mode() else "images"
    log(f"demande de {by} vers {version} (mode {mode}{', dry-run' if DRY else ''})")
    status(result="en cours", running=version, running_at=time.time())
    try:
        if mode == "sources":
            apply_sources(version)
        else:
            apply_images(version)
    except Exception as exc:  # noqa: BLE001 — échec noté, pas de relance automatique
        note = getattr(exc, "rollback_status", "")
        if note:
            rollback_failed = "ÉCHOUÉ" in note
            if rollback_failed:
                hold_data = {"at": time.time(), "version": version, "note": note}
                backup_path = getattr(exc, "rollback_backup", "")
                if backup_path:
                    hold_data["backup"] = backup_path
                try:
                    HOLD.write_text(json.dumps(hold_data, ensure_ascii=False),
                                    encoding="utf-8")
                except OSError as hold_exc:
                    note = f"{note} (écriture de {HOLD} impossible : {hold_exc})"
            log(f"ÉCHEC : {note} — {exc}")
            status(result=f"{note} — {exc}"[:1000], running="", running_at=0,
                   at=time.time(), failed=version, blocked=rollback_failed)
        else:
            log(f"ÉCHEC : {exc}")
            status(result=f"échec : {exc}"[:300], running="", running_at=0,
                   at=time.time(), failed=version)
        if not DRY:
            _archive_request()      # le timer ne reprendra pas la demande tout seul
        return 1
    log(f"mise à jour vers {version} terminée")
    if DRY:
        status(result="dry-run ok", running="")
    else:
        # Mode images : l'updater de l'hôte se met à jour lui-même depuis le tag validé.
        # Mode sources : le rsync vient déjà de remplacer deploy/apply-update.py.
        if mode == "images":
            updater_note = self_update(version)
            log(f"updater de l'hôte : {updater_note}")
        else:
            updater_note = "non requis (mode sources : le rsync a remplacé le script)"
        REQ.unlink(missing_ok=True)
        status(applied=version, at=time.time(), result="ok", running="",
               failed="", blocked=False, updater_self_update=updater_note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
