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
    (`COHORS_TAG=<version>` dans `.env`), puis `docker compose pull` et `up -d`. Après
    redémarrage, la version réellement tournée est vérifiée via le label OCI
    `org.opencontainers.image.version` ; un écart est un échec explicite — le panneau ne
    doit jamais annoncer une version qui ne tourne pas. L'épinglage rend le retour arrière
    possible ;
  - sources (`build:` dans docker-compose.yml) : archive de la version demandée téléchargée
    depuis GitHub, synchronisée (rsync, hors `.env`/`data/`), puis `up -d --build`.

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
REPO = "LostInTheBugs/cohors"
VERSION_RE = re.compile(r"^\d{4}\.\d{2}\.\d{3}(?:-c\d+)?$")
DRY = "--dry-run" in sys.argv
STATS_PASSES = "--verbose" in sys.argv   # journalise aussi les passages sans demande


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
    """Relance `up` avec le `.env` restauré (les images précédentes sont encore en local,
    aucun pull nécessaire) puis vérifie que la version précédente tourne vraiment.
    Retourne le message de statut : réussi, ou ÉCHOUÉ (intervention requise)."""
    try:
        run(["docker", "compose", "up", "-d", "--remove-orphans"])
        verify_running_version(previous_running)
    except Exception as rollback_exc:
        return (f"échec, retour à {previous_running} ÉCHOUÉ : intervention requise"
                f" ({rollback_exc})")
    return f"échec, retour à {previous_running} réussi"


def apply_images(version: str) -> None:
    """Mode images : épingler la version demandée dans `.env` (COHORS_TAG), puis pull + up.
    Sans épinglage, impossible de savoir quelle image tourne ni de revenir en arrière.
    Le dry-run n'écrit ni `.env` ni Docker (seuls le statut et le journal de l'updater sont
    mis à jour par main()) : il annonce seulement ce qu'il ferait.

    Retour arrière (audit 2026-12) : restaurer `.env` n'est que la moitié du travail —
    l'état qui compte est ce qui TOURNE. La version réellement tournée avant la mise à jour
    est mémorisée (labels OCI des conteneurs app et worker) en plus de `COHORS_TAG`. Échec
    pendant `pull` : rien n'a été remplacé, restaurer `.env` suffit. Échec après le début
    de `up` : `.env` restauré, `docker compose up -d --remove-orphans` relancé, puis la
    version précédente vérifiée (verify_running_version). Aucune version ne tournait avant
    (première installation, label absent) : aucun retour arrière n'est prétendu. L'exception
    d'origine est toujours relancée, avec le statut du retour arrière accroché dessus."""
    if DRY:
        log(f"dry-run : écrirait COHORS_TAG={version} dans .env ; "
            "`docker compose pull` et `up -d` non exécutés")
        return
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
        run(["docker", "compose", "up", "-d", "--remove-orphans"])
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


def apply_sources(version: str) -> None:
    if shutil.which("rsync") is None:
        raise RuntimeError("rsync absent sur l'hôte")
    url = f"https://github.com/{REPO}/archive/refs/tags/{version}.tar.gz"
    if DRY:
        log(f"dry-run : téléchargerait {url}, puis rsync + docker compose up -d --build")
        return
    log(f"télécharge {url}")
    tmp = Path(tempfile.mkdtemp(prefix="cohors-update-"))
    archive = tmp / "src.tar.gz"
    urllib.request.urlretrieve(url, archive)
    with tarfile.open(archive) as tar:
        members = _safe_members(tar)   # validés AVANT extraction (audit 2026-12)
        try:
            tar.extractall(tmp / "src", members=members, filter="data")
        except TypeError:      # Python antérieur à 3.12 : pas de filtre natif
            # Les membres sont validés ci-dessus (nom + type) : l'extraction sans filtre ne
            # voit que des fichiers et dossiers réguliers, plus aucun chemin dangereux.
            tar.extractall(tmp / "src", members=members)
    roots = [p for p in (tmp / "src").iterdir() if p.is_dir()]
    if not roots or not (roots[0] / "docker-compose.yml").exists():
        raise RuntimeError("archive inattendue (docker-compose.yml absent)")
    run(["rsync", "-a", "--delete",
         "--exclude", ".env", "--exclude", "data/", "--exclude", ".git",
         "--exclude", "__pycache__", "--exclude", "docker-compose.override.yml",
         f"{roots[0]}/", f"{APP_DIR}/"])
    run(["docker", "compose", "up", "-d", "--build"])
    shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not REQ.exists():
        if STATS_PASSES:            # journal discret : un passage sans demande n'a rien à faire
            log("aucune demande en attente")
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
    except Exception as exc:  # noqa: BLE001 — on note l'échec, la demande est conservée
        note = getattr(exc, "rollback_status", "")
        if note:
            log(f"ÉCHEC : {note} — {exc}")
            status(result=f"{note} — {exc}"[:300], running="", running_at=0, at=time.time())
        else:
            log(f"ÉCHEC : {exc}")
            status(result=f"échec : {exc}"[:300], running="", running_at=0, at=time.time())
        return 1
    log(f"mise à jour vers {version} terminée")
    if DRY:
        status(result="dry-run ok", running="")
    else:
        REQ.unlink(missing_ok=True)
        status(applied=version, at=time.time(), result="ok", running="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
