"""deploy/restore-update.py — restauration manuelle du mode sources, sans réseau ni Docker réel."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "restore-update.py"


def _env(tmp_path: Path, **extra) -> dict:
    env = dict(os.environ)
    env.pop("DATA_DIR", None)
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    docker = bindir / "docker"
    docker.write_text('#!/bin/sh\necho "$@" >> "$DOCKER_CALLS"\nexit ${FAKE_DOCKER_RC:-0}\n')
    docker.chmod(0o755)
    calls = tmp_path / "docker-calls.log"
    env.update({
        "PATH": f"{bindir}:{env.get('PATH', '')}",
        "DOCKER_CALLS": str(calls),
        "FAKE_DOCKER_RC": "0",
    })
    env.update(extra)
    return env


def _run(*args, env: dict):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env,
                          timeout=60)


def _tree(d: Path) -> dict:
    out = {}
    for p in sorted(d.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(d))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _fixture(tmp_path: Path):
    """Installation existante + sauvegarde complète, avec des fichiers qui diffèrent."""
    app = tmp_path / "app"
    data = tmp_path / "data"
    (app / "data").mkdir(parents=True)
    (data / "update-backups").mkdir(parents=True)
    (app / "docker-compose.yml").write_text("services: {}\n")           # version actuelle
    (app / ".env").write_text(f"DATA_DIR={data}\nSECRET=local\n")
    (app / "extra.txt").write_text("présent seulement dans l'installation")
    (app / "data" / "wow.sqlite").write_text("base locale")
    backup = data / "update-backups" / "20261201-2026.12.004"
    backup.mkdir(parents=True)
    (backup / "VERSION").write_text("2026.12.004\n")
    (backup / "docker-compose.yml").write_text("services: {app: {}}\n")  # version sauvegardée
    (backup / "restored.txt").write_text("restauré depuis la sauvegarde")
    (backup / ".env").write_text("SECRET=de-la-sauvegarde\n")            # exclu : ne doit pas écraser
    (backup / "data").mkdir()
    (backup / "data" / "wow.sqlite").write_text("base de la sauvegarde")  # exclu
    return app, data, backup


def test_dangerous_app_paths_are_refused(tmp_path):
    env = _env(tmp_path)
    home = str(Path.home())
    for bad in ("", "/", "~", "~/", home, str(tmp_path / "vide")):
        if bad == str(tmp_path / "vide"):
            (tmp_path / "vide").mkdir(exist_ok=True)
        r = _run("--check", "--app", bad, env=env)
        assert r.returncode != 0, f"APP_DIR {bad!r} accepté : {r.stdout}"
        assert "REFUS" in (r.stderr + r.stdout), (bad, r.stderr, r.stdout)


def test_incomplete_backup_is_refused(tmp_path):
    app, data, backup = _fixture(tmp_path)
    env = _env(tmp_path)
    bad = data / "update-backups" / "20261202-incomplete"
    bad.mkdir()
    (bad / "VERSION").write_text("2026.12.004\n")           # docker-compose.yml manquant
    r = _run("--check", "--app", str(app), "--backup", bad.name, env=env)
    assert r.returncode != 0 and "incomplète" in (r.stderr + r.stdout), (r.stdout, r.stderr)
    r = _run("--apply", bad.name, "--app", str(app), env=env)
    assert r.returncode != 0 and "incomplète" in (r.stderr + r.stdout)
    assert not (tmp_path / "docker-calls.log").exists()


def test_check_preview_changes_nothing(tmp_path):
    app, data, backup = _fixture(tmp_path)
    env = _env(tmp_path)
    before = _tree(app)
    r = _run("--check", "--app", str(app), "--backup", backup.name, env=env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert backup.name in r.stdout and "complète" in r.stdout
    assert "restored.txt" in r.stdout and "extra.txt" in r.stdout  # itemize-changes de l'aperçu
    assert "rien n'a été modifié" in r.stdout
    assert _tree(app) == before, "l'aperçu a modifié l'installation"
    assert not (tmp_path / "docker-calls.log").exists()


def test_apply_restores_with_the_updater_exclusions(tmp_path):
    app, data, backup = _fixture(tmp_path)
    env = _env(tmp_path)
    r = _run("--apply", backup.name, "--app", str(app), env=env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    # fichiers de la sauvegarde restaurés
    assert (app / "restored.txt").read_text() == "restauré depuis la sauvegarde"
    assert (app / "VERSION").read_text() == "2026.12.004\n"
    assert "app:" in (app / "docker-compose.yml").read_text()
    # --delete : ce qui n'existait que dans l'installation disparaît
    assert not (app / "extra.txt").exists()
    # exclusions de l'updater : .env et data/ intacts
    assert "SECRET=local" in (app / ".env").read_text()
    assert (app / "data" / "wow.sqlite").read_text() == "base locale"
    calls = (tmp_path / "docker-calls.log").read_text()
    assert "compose up -d --remove-orphans --build --wait --wait-timeout 180" in calls, calls


def test_update_hold_is_kept_without_unhold_and_removed_after_success(tmp_path):
    app, data, backup = _fixture(tmp_path)
    hold = data / "update-hold"
    hold.write_text("intervention requise\n")
    env = _env(tmp_path)
    r = _run("--apply", backup.name, "--app", str(app), env=env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert hold.exists(), "update-hold supprimé sans --unhold"
    assert "CONSERVÉ" in r.stdout
    # échec de santé : code non nul, update-hold conservé même avec --unhold
    fail_env = _env(tmp_path, FAKE_DOCKER_RC="1")
    r = _run("--apply", backup.name, "--app", str(app), "--unhold", env=fail_env)
    assert r.returncode != 0, r.stdout
    assert hold.exists(), "update-hold supprimé alors que la pile n'est pas saine"
    # succès avec --unhold : update-hold supprimé
    r = _run("--apply", backup.name, "--app", str(app), "--unhold", env=env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert not hold.exists(), "update-hold non supprimé après succès avec --unhold"
