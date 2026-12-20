#!/usr/bin/env python3
"""Cohors — restauration manuelle d'une sauvegarde du mode sources (côté hôte).

Autonome comme apply-update.py : aucun import de `app/`, uniquement la bibliothèque
standard. À utiliser quand l'updater a laissé une sauvegarde dans
`<DATA_DIR>/update-backups/<horodatage>-<version>` et que `update-hold` bloque les
mises à jour. Le rsync `--delete` de la procédure manuelle effaçait n'importe quoi
si APP ou BACKUP était vide ou mal tapé : ce script refuse ces cas AVANT d'écrire.

    python3 deploy/restore-update.py --check
        liste les sauvegardes de DATA_DIR/update-backups, vérifie qu'une sauvegarde
        contient VERSION et docker-compose.yml, refuse un APP_DIR vide, « / », HOME
        ou sans docker-compose.yml, puis affiche l'aperçu (rsync --dry-run
        --itemize-changes). Ne modifie RIEN.

    python3 deploy/restore-update.py --check --backup <nom-ou-chemin>
        même contrôle + aperçu pour cette sauvegarde précise.

    python3 deploy/restore-update.py --apply <nom-ou-chemin> [--app DIR]
                                     [--unhold] [--wait-timeout N]
        restaure avec les MÊMES exclusions que l'updater (.env, data/, .git,
        __pycache__, docker-compose.override.yml), puis lance
        `docker compose up -d --remove-orphans --build --wait --wait-timeout N`
        (un service « unhealthy » ou hors délai = échec, code retour non nul).
        `update-hold` n'est supprimé qu'APRÈS succès ET seulement avec --unhold.

Options : --app DIR (défaut : racine du dépôt, là où vit docker-compose.yml),
--data-dir DIR (défaut : DATA_DIR de l'environnement, sinon `DATA_DIR=` du .env,
sinon ./data).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

APP_DEFAULT = Path(__file__).resolve().parent.parent

# Les MÊMES exclusions que SOURCE_EXCLUDES de deploy/apply-update.py : ni .env, ni data/,
# ni .git, ni __pycache__, ni docker-compose.override.yml ne sont remplacés/supprimés.
SOURCE_EXCLUDES = [".env", "data/", ".git", "__pycache__", "docker-compose.override.yml"]
REQUIRED_FILES = ("VERSION", "docker-compose.yml")


def log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def refuse(message: str) -> None:
    raise SystemExit(f"REFUS : {message}")


def data_dir(app: Path, override: str | None) -> Path:
    """Même dossier de données que le déploiement (voir data_dir() d'apply-update.py)."""
    if override:
        return Path(override).expanduser()
    from_env = os.environ.get("DATA_DIR", "").strip()
    if from_env:
        return Path(from_env)
    try:
        for line in (app / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DATA_DIR="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return Path(value)
    except OSError:
        pass
    return app / "data"


def _rsync_excludes() -> list[str]:
    args: list[str] = []
    for item in SOURCE_EXCLUDES:
        args += ["--exclude", item]
    return args


def _is_inside(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def safe_app_dir(raw: str) -> Path:
    """Refuse un chemin vide, « / », HOME, ou un dossier sans docker-compose.yml."""
    if raw is None or not str(raw).strip():
        refuse("APP_DIR vide")
    text = str(raw).strip()
    if text in ("/", "//", "~", "~/"):
        refuse(f"APP_DIR « {text} » : racine ou dossier personnel, jamais une installation Cohors")
    app = Path(text).expanduser().resolve()
    home = Path.home().resolve()
    if app == Path("/"):
        refuse("APP_DIR = « / » : refusé")
    if app == home:
        refuse(f"APP_DIR = HOME ({home}) : refusé")
    if not app.is_dir():
        refuse(f"APP_DIR introuvable : {app}")
    if not (app / "docker-compose.yml").is_file():
        refuse(f"APP_DIR sans docker-compose.yml : {app} n'est pas une installation Cohors")
    return app


def safe_backup(raw: str, app: Path, backups_root: Path) -> Path:
    """Résout <nom> dans update-backups (ou un chemin), vérifie qu'elle est complète."""
    if raw is None or not str(raw).strip():
        refuse("sauvegarde vide")
    candidate = Path(str(raw).strip()).expanduser()
    if not candidate.is_absolute() and not candidate.exists():
        candidate = backups_root / candidate
    backup = candidate.resolve()
    if backup == Path("/"):
        refuse("sauvegarde = « / » : refusé")
    if backup == Path.home().resolve():
        refuse(f"sauvegarde = HOME ({backup}) : refusé")
    if not backup.is_dir():
        refuse(f"sauvegarde introuvable : {backup}")
    missing = [f for f in REQUIRED_FILES if not (backup / f).is_file()]
    if missing:
        refuse(f"sauvegarde incomplète ({', '.join(missing)} manquant dans {backup})")
    if backup == app:
        refuse("la sauvegarde et APP_DIR sont le même dossier")
    if _is_inside(app, backup):
        rel = backup.relative_to(app)
        excluded = {ex.rstrip("/") for ex in SOURCE_EXCLUDES}
        if not rel.parts or rel.parts[0] not in excluded:
            refuse(f"sauvegarde {backup} à l'intérieur de APP_DIR hors des exclusions rsync "
                   f"({', '.join(SOURCE_EXCLUDES)}) : la restauration l'effacerait")
    if _is_inside(backup, app):
        refuse(f"APP_DIR ({app}) est à l'intérieur de la sauvegarde ({backup})")
    return backup


def list_backups(root: Path) -> list[Path]:
    try:
        return sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name)
    except OSError:
        return []


def rsync_command(backup: Path, app: Path, *, dry_run: bool) -> list[str]:
    cmd = ["rsync", "-a", "--delete", *_rsync_excludes()]
    if dry_run:
        cmd += ["--dry-run", "--itemize-changes"]
    cmd += [f"{backup}/", f"{app}/"]
    return cmd


def preview(backup: Path, app: Path) -> None:
    if shutil.which("rsync") is None:
        refuse("rsync absent sur l'hôte")
    cmd = rsync_command(backup, app, dry_run=True)
    log("aperçu (aucune modification) : " + " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        refuse(f"aperçu rsync en échec (code {res.returncode}) : {(res.stderr or res.stdout).strip()[-400:]}")
    out = res.stdout.strip()
    print(out if out else "(aucune différence : la sauvegarde est identique à l'installation)")
    log("aperçu terminé — rien n'a été modifié")


def cmd_check(args: argparse.Namespace) -> int:
    app = APP_DEFAULT if args.app is None else Path(args.app)
    if args.app is not None:
        app = safe_app_dir(args.app)
    else:
        app = app.resolve()
        if not (app / "docker-compose.yml").is_file():
            refuse(f"APP_DIR sans docker-compose.yml : {app}")
    root = data_dir(app, args.data_dir) / "update-backups"
    backups = list_backups(root)
    print(f"Sauvegardes dans {root} :")
    if not backups:
        print("  (aucune)")
    for b in backups:
        missing = [f for f in REQUIRED_FILES if not (b / f).is_file()]
        state = "complète" if not missing else "INCOMPLÈTE (" + ", ".join(missing) + ")"
        print(f"  - {b.name}  [{state}]")
    hold = data_dir(app, args.data_dir) / "update-hold"
    print(f"update-hold : {'PRÉSENT' if hold.exists() else 'absent'} ({hold})")
    print(f"APP_DIR : {app}")
    target = args.backup or (backups[-1].name if backups else None)
    if args.backup:
        backup = safe_backup(args.backup, app, root)
        preview(backup, app)
    elif target is None:
        print("Aucune sauvegarde à prévisualiser.")
    elif not args.backup:
        print(f"(utilisez --backup <nom> pour un aperçu ; dernière sauvegarde : {target})")
    if args.backup and args.unhold:
        print("(--unhold ignoré avec --check : rien n'est supprimé)")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    if not args.backup:
        refuse("--apply exige le nom (ou le chemin) de la sauvegarde")
    raw_app = str(APP_DEFAULT) if args.app is None else args.app
    app = safe_app_dir(raw_app)
    data = data_dir(app, args.data_dir)
    root = data / "update-backups"
    backup = safe_backup(args.backup, app, root)
    if shutil.which("rsync") is None:
        refuse("rsync absent sur l'hôte")
    log(f"restauration de {backup} vers {app} (exclusions : {', '.join(SOURCE_EXCLUDES)})")
    res = subprocess.run(rsync_command(backup, app, dry_run=False), capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit(f"ÉCHEC : rsync code {res.returncode} : {(res.stderr or res.stdout).strip()[-400:]}")
    log("fichiers restaurés ; démarrage de la pile")
    timeout = args.wait_timeout or int(os.environ.get("UPDATE_WAIT_TIMEOUT", "180"))
    cmd = ["docker", "compose", "up", "-d", "--remove-orphans", "--build",
           "--wait", "--wait-timeout", str(timeout)]
    log("exécute : " + " ".join(cmd))
    up = subprocess.run(cmd, cwd=app, capture_output=True, text=True)
    if up.returncode != 0:
        detail = (up.stderr or up.stdout).strip()[-400:]
        raise SystemExit("ÉCHEC : la pile n'est pas saine après la restauration "
                         f"(docker compose up code {up.returncode} : {detail}). "
                         f"update-hold est conservé ({data / 'update-hold'}).")
    log(f"santé vérifiée (--wait --wait-timeout {timeout}) : pile en ligne")
    hold = data / "update-hold"
    if args.unhold:
        if hold.exists():
            hold.unlink()
            log(f"update-hold supprimé ({hold})")
        else:
            log(f"update-hold déjà absent ({hold})")
    elif hold.exists():
        log(f"update-hold CONSERVÉ ({hold}) — relancez avec --unhold pour le supprimer")
    log("restauration terminée")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restauration sûre d'une sauvegarde Cohors (mode sources).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="liste, vérifie et affiche l'aperçu (aucune modification)")
    mode.add_argument("--apply", metavar="SAUVEGARDE", nargs="?", const="", help="restaure cette sauvegarde")
    parser.add_argument("--backup", help="sauvegarde à contrôler/restaurer (nom dans update-backups ou chemin)")
    parser.add_argument("--app", help="dossier de l'installation (défaut : racine du dépôt)")
    parser.add_argument("--data-dir", help="dossier de données (défaut : DATA_DIR ou ./data)")
    parser.add_argument("--unhold", action="store_true", help="supprime update-hold APRÈS une restauration réussie")
    parser.add_argument("--wait-timeout", type=int, default=None, help="secondes laissées à la santé (défaut 180)")
    args = parser.parse_args(argv)
    if args.apply is not None:
        if not args.backup:
            args.backup = args.apply
        return cmd_apply(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
