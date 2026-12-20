"""Cohors — self-update: compare with the latest GitHub release, auto-check cadence and the
request file the host-side applier picks up (the app never restarts its own containers)."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

from app.core.config import DATA_DIR, VERSION
from app.core.db import _db, _db_lock
from app.services.jobs import _job_status_set

# ---------------------------------------------------------------- mises à jour (v2026.09.151)
# L'app ne peut PAS redémarrer ses conteneurs (elle n'a ni socket Docker ni privilèges, et c'est
# un choix de sécurité assumé). Elle vérifie donc les versions (lecture GitHub) et DÉPOSE une
# demande dans DATA_DIR ; un petit service de l'hôte (deploy/apply-update.py + timer systemd)
# l'applique. L'app affiche le battement de cœur et le dernier résultat de cet applicateur.
UPD_REPO = "LostInTheBugs/cohors"
UPD_CHECK_VALUES = (0, 6, 12, 24, 48, 168)          # heures entre deux vérifications (0 = jamais)
UPD_CHANNELS = ("stable", "beta")
# Première version de l'updater de l'hôte qui accepte les versions `-bN` ET se met à jour
# elle-même (marque `updater_version` dans son statut, `UPDATER_VERSION` dans le script). En
# dessous — ou sans version publiée (updater de 2026.12.005 et antérieurs) — le panneau
# affiche la commande unique à exécuter sur le serveur : un script déjà installé ne peut pas
# être changé à distance (c'est aussi une protection).
UPDATER_MIN_VERSION = "2026.12.006-b3"
UPD_DEFAULTS = {"upd_check_h": "24", "upd_apply_auto": "0", "update_channel": "stable"}
_UPD_TAG_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{3})(?:-([bc])(\d+))?$")
_UPD_REQUEST = DATA_DIR / "update-request.json"
_UPD_APPLIER = DATA_DIR / "update-applier.json"
_UPD_HOLD = DATA_DIR / "update-hold"


def _upd_rows() -> dict:
    with _db_lock, _db() as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT * FROM update_config").fetchall()}


def _upd_conf(key: str) -> str:
    return _upd_rows().get(key) or UPD_DEFAULTS.get(key, "")


def _upd_set(updates: dict) -> None:
    with _db_lock, _db() as conn:
        for key, value in updates.items():
            conn.execute(
                "INSERT OR REPLACE INTO update_config (key, value, updated) VALUES (?,?,?)",
                (str(key), str(value), time.time()))


def _upd_vtuple(version: str) -> tuple:
    """Clé de comparaison UNIQUE des versions du dépôt.

    Ordre : 2026.12.005 < 2026.12.006-b1 < 2026.12.006-b3 < 2026.12.006 < 2026.12.006-c1
    < 2026.12.007-b1. Comparaison NUMÉRIQUE (jamais de chaînes : « -b10 » est après « -b9 »,
    « -c10 » après « -c9 »). Rang : bêta 0, stable 1, correction 2. Une version de format
    inconnu reste comparable (base numérique, rang -1 : avant toute version valide de même
    base), sans jamais lever d'exception.
    """
    raw = str(version or "").strip()
    m = _UPD_TAG_RE.match(raw)
    if m:
        year, month, build, kind, num = m.groups()
        rank = 0 if kind == "b" else (2 if kind == "c" else 1)
        return (int(year), int(month), int(build), rank, int(num) if num else 0)
    parts = []
    for piece in raw.partition("-")[0].split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2], -1, 0)


def _upd_channel() -> str:
    """Canal de mise à jour : « stable » (défaut) ou « beta » (pré-releases incluses)."""
    return "beta" if _upd_conf("update_channel") == "beta" else "stable"


def _upd_latest_release() -> dict:
    """Dernière release publiée du dépôt (réseau — un seul appel, anonyme)."""
    import urllib.request
    req = urllib.request.Request(
        f"https://api.github.com/repos/{UPD_REPO}/releases/latest",
        headers={"User-Agent": f"Cohors/{VERSION}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise ValueError("release sans étiquette de version")
    return {"version": tag,
            "published_at": str(data.get("published_at") or ""),
            "url": str(data.get("html_url") or f"https://github.com/{UPD_REPO}/releases/tag/{tag}")}


def _upd_list_releases() -> list:
    """Liste des releases publiées (brouillons exclus) — canal bêta.

    Un seul appel réseau par vérification, conditionnel : l'ETag de la réponse précédente est
    renvoyé en « If-None-Match » et un 304 réutilise la liste en cache (sans consommer le quota
    GitHub). Les limites de l'API sont respectées : un 403/429 (quota épuisé) remonte une erreur
    explicite avec l'heure de réinitialisation, jamais une boucle de relance.
    """
    import urllib.error
    import urllib.request
    rows = _upd_rows()
    etag = str(rows.get("upd_beta_etag") or "")
    try:
        cached = json.loads(str(rows.get("upd_beta_cache") or "[]"))
    except ValueError:
        cached = []
    if not isinstance(cached, list):
        cached = []
    headers = {"User-Agent": f"Cohors/{VERSION}", "Accept": "application/vnd.github+json"}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(
        f"https://api.github.com/repos/{UPD_REPO}/releases?per_page=100", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            new_etag = str(resp.headers.get("ETag") or "")
            remaining = str(resp.headers.get("X-RateLimit-Remaining") or "")
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached:
            return cached
        if exc.code in (403, 429):
            hdrs = exc.headers or {}
            reset = hdrs.get("X-RateLimit-Reset") or ""
            retry = hdrs.get("Retry-After") or ""
            detail = f"quota GitHub épuisé (HTTP {exc.code})"
            if reset:
                detail += f" — réinitialisation à {int(reset)} (epoch)"
            elif retry:
                detail += f" — réessayer dans {retry} s"
            raise RuntimeError(detail) from exc
        raise
    items = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = str(item.get("tag_name") or "").strip()
        if not _UPD_TAG_RE.match(tag):
            continue
        items.append({"version": tag,
                      "published_at": str(item.get("published_at") or ""),
                      "url": str(item.get("html_url")
                                 or f"https://github.com/{UPD_REPO}/releases/tag/{tag}"),
                      "prerelease": bool(item.get("prerelease"))})
    _upd_set({"upd_beta_cache": json.dumps(items, ensure_ascii=False),
              "upd_beta_etag": new_etag,
              "upd_beta_remaining": remaining})
    return items


def _upd_beta_release() -> dict:
    """Release la plus récente selon `_upd_vtuple`, pré-releases COMPRISES (canal bêta).

    Une stable plus récente que la dernière bêta est donc proposée aussi ; brouillons et tags
    hors format sont écartés en amont par `_upd_list_releases`."""
    items = [r for r in _upd_list_releases() if r.get("version")]
    if not items:
        raise ValueError("aucune release publiée")
    return max(items, key=lambda r: _upd_vtuple(r["version"]))


def _upd_read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _upd_sims_busy() -> bool:
    """Ne jamais demander un redémarrage pendant une simulation (elle serait coupée)."""
    try:
        with _db_lock, _db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM sims WHERE status IN ('queued','running')").fetchone()
        return int(row["n"] or 0) > 0
    except sqlite3.Error:
        return True


def _upd_state() -> dict:
    rows = _upd_rows()
    channel = _upd_channel()
    latest_v = str(rows.get("upd_latest") or "")
    # La cible mémorisée ne vaut que pour le canal où elle a été trouvée : après un passage
    # bêta → stable, la bêta encore enregistrée n'est jamais proposée (aucun retour arrière).
    if str(rows.get("upd_latest_channel") or "stable") != channel:
        latest_v = ""
    req = _upd_read_json(_UPD_REQUEST)
    app = _upd_read_json(_UPD_APPLIER)
    available = bool(latest_v) and _upd_vtuple(latest_v) > _upd_vtuple(VERSION)
    try:
        check_h = int(float(_upd_conf("upd_check_h")))
    except (TypeError, ValueError):
        check_h = 24
    seen = float(app.get("seen_at") or 0)
    updater_v = str(app.get("updater_version") or "")
    updater_ok = bool(updater_v) and _upd_vtuple(updater_v) >= _upd_vtuple(UPDATER_MIN_VERSION)
    return {
        "current": VERSION,
        "latest": ({"version": latest_v,
                    "published_at": str(rows.get("upd_latest_at") or ""),
                    "url": str(rows.get("upd_latest_url") or "")} if latest_v else None),
        "available": available,
        "check": {"last_at": float(rows.get("upd_checked") or 0),
                  "error": str(rows.get("upd_error") or "")},
        "request": ({"version": str(req.get("version") or ""),
                     "requested_at": float(req.get("at") or 0),
                     "by": str(req.get("by") or "")} if req.get("version") else None),
        "updater_too_old": seen > 0 and not updater_ok,
        "updater_min_version": UPDATER_MIN_VERSION,
        "applier": {"installed": seen > 0,
                    "seen_at": seen,
                    "updater_version": updater_v,
                    "applied": str(app.get("applied") or ""),
                    "applied_at": float(app.get("at") or 0),
                    "result": str(app.get("result") or ""),
                    "running": str(app.get("running") or ""),
                    "running_at": float(app.get("running_at") or 0),
                    "failed": str(app.get("failed") or "")},
        "settings": {"upd_check_h": check_h,
                     "upd_apply_auto": _upd_conf("upd_apply_auto") == "1",
                     "update_channel": channel},
        "sims_busy": _upd_sims_busy(),
    }


def _upd_run_check() -> dict:
    """Vérifie la dernière release (cadence automatique ou bouton « Vérifier »).

    Met aussi à jour la ligne « Mises à jour » de la page Jobs, quel que soit le déclencheur.
    """
    now = time.time()
    channel = _upd_channel()
    try:
        rel = _upd_latest_release() if channel == "stable" else _upd_beta_release()
        _upd_set({"upd_latest": rel["version"], "upd_latest_at": rel["published_at"],
                  "upd_latest_url": rel["url"], "upd_latest_channel": channel,
                  "upd_checked": now, "upd_error": ""})
        _job_status_set("update", detail=f"vérification OK — dernière {rel['version']}")
    except Exception as exc:  # noqa: BLE001 — réseau/API : on note l'échec, rien ne casse
        err = f"{type(exc).__name__} : {exc}"[:200]
        _upd_set({"upd_checked": now, "upd_error": err})
        _job_status_set("update", error=err)
    return _upd_state()


def _upd_request_write(version: str, by: str) -> None:
    _UPD_REQUEST.write_text(
        json.dumps({"version": version, "at": time.time(), "by": by}, ensure_ascii=False),
        encoding="utf-8")


def _upd_auto_apply(st: dict) -> dict:
    """Application automatique après une vérification : dépose la demande si une version est
    disponible, l'option active et aucune demande en cours. Appelé par la cadence de fond ET
    par le changement de canal (même suite qu'après « Vérifier maintenant »)."""
    if not (st["available"] and st["settings"]["upd_apply_auto"] and not st["request"]):
        return st
    if _UPD_HOLD.exists():
        _job_status_set("update", detail="mise à jour bloquée — intervention requise (update-hold)")
        return st
    if str(st["applier"].get("failed") or "") == st["latest"]["version"]:
        _job_status_set("update",
                        detail=f"mise à jour {st['latest']['version']} en échec — nouvelle demande manuelle requise")
        return st
    if _upd_sims_busy():
        _job_status_set("update", detail="mise à jour en attente — simulation en cours")
        return st
    _upd_request_write(st["latest"]["version"], "application automatique")
    _job_status_set("update", detail=f"mise à jour {st['latest']['version']} demandée (automatique)")
    return _upd_state()


def _upd_tick() -> None:
    """Cadence de vérification + application automatique (appelé par la boucle de fond)."""
    try:
        check_h = int(float(_upd_conf("upd_check_h")))
    except (TypeError, ValueError):
        check_h = 24
    st = _upd_state()
    due = check_h > 0 and (st["check"]["last_at"] == 0
                           or time.time() - st["check"]["last_at"] >= check_h * 3600)
    if due:
        st = _upd_run_check()
    _upd_auto_apply(st)


def _update_loop() -> None:
    time.sleep(45)
    while True:
        try:
            _upd_tick()
        except Exception as exc:  # noqa: BLE001
            print(f"[updates] {exc}")
        time.sleep(600)
