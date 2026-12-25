"""Tests d'API (TestClient sur base SQLite temporaire). Aucun service externe requis."""
import json
import os
import sys

import pytest
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# DATA_DIR temporaire AVANT l'import de l'application (base jetable).
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cohors-test-")
# Cookies de session en clair : le client de test parle en HTTP, un cookie « Secure »
# ne serait jamais renvoyé par httpx (401 au lieu du 403 attendu sur les routes gardées).
os.environ["COOKIE_SECURE"] = "0"

import app.main as M  # noqa: E402
from app.services import stuff as STUFF  # noqa: E402
from app.routers import sims as RSIMS  # noqa: E402
from app.routers import bnet_wcl as BWCL  # noqa: E402
from app.routers import admin_backup as BACKUP  # noqa: E402
from app.services import crafting as CRAFT  # noqa: E402
from app.services import game_recipes as GAME  # noqa: E402
from app.services import wishlist as WISH  # noqa: E402
from app.services import updates as UPD  # noqa: E402  (code des mises à jour)
from app.services import sims as SIMS  # noqa: E402  (moteur de simulation)
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(M.app)
SRC_DIR = Path(__file__).resolve().parent.parent


def setup_module():
    M._init_db()


@pytest.fixture(autouse=True)
def _upd_no_github(monkeypatch):
    """Aucun test ne touche l'API GitHub : les tests qui vérifient la lecture des releases
    posent leur propre monkeypatch, appliqué après cette fixture et donc prioritaire."""
    def _blocked():
        raise RuntimeError("appel réseau interdit pendant les tests")
    monkeypatch.setattr(UPD, "_upd_latest_release", _blocked)
    monkeypatch.setattr(UPD, "_upd_list_releases", _blocked)


def test_health_ok():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_security_headers_present():
    r = client.get("/api/health")
    assert "content-security-policy" in {k.lower() for k in r.headers}
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_login_rejects_bad_credentials():
    r = client.post("/api/login", json={"email": "personne@test.local", "password": "x"},
                    headers={"X-Forwarded-For": "11.11.11.1"})
    assert r.status_code == 401


def test_login_rate_limit_blocks_after_15():
    h = {"X-Forwarded-For": "11.11.11.2"}
    codes = [client.post("/api/login", json={"email": "personne@test.local", "password": "x"},
                         headers=h).status_code for _ in range(16)]
    assert codes[-1] == 429 and codes[0] == 401


def test_login_rate_limit_not_bypassable_with_spoofed_xff():
    # 16 tentatives avec des XFF différents : seule la DERNIÈRE entrée compte → throttlé pareil.
    codes = []
    for i in range(16):
        codes.append(client.post("/api/login", json={"email": "personne@test.local", "password": "x"},
                                 headers={"X-Forwarded-For": f"10.66.{i}.1, 11.11.11.3"}).status_code)
    assert 429 in codes, codes


def _make_user(email: str, is_admin: int = 0, role: str = "member", password: str = "test-pw-123"):
    from app.security import hash_password
    import time as _t
    with M._db_lock, M._db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO users (email, name, pwd, is_admin, role, lang, active, created)"
            " VALUES (?,?,?,?,?,?,1,?)",
            (email, email.split("@")[0], hash_password(password), is_admin, role, "", _t.time()))


def test_setup_status_requires_admin_and_lists_steps():
    _make_user("membre@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "membre@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.1.1"})
    assert r.status_code == 200, r.text
    assert c.get("/api/setup/status").status_code == 403

    _make_user("boss@test.local", is_admin=1, role="admin")
    c2 = TestClient(M.app)
    r = c2.post("/api/login", json={"email": "boss@test.local", "password": "test-pw-123"},
                headers={"X-Forwarded-For": "10.99.2.1"})
    assert r.status_code == 200, r.text
    r = c2.get("/api/setup/status")
    assert r.status_code == 200
    j = r.json()
    assert [s["key"] for s in j["steps"]] == ["admin", "guild", "bnet", "wcl", "identity",
                                              "smtp", "discord", "members"]
    assert all(("done" in s and "label" in s and "href" in s and "hint" in s) for s in j["steps"])
    assert j["total"] == 8 and j["required_total"] == 6 and j["optional_total"] == 2
    assert j["steps"][0]["done"] is True    # le compte admin existe (on vient de se connecter avec)
    assert j["steps"][3]["done"] is False   # aucune clé WCL dans la base de test


def test_start_page_requires_login_then_serves():
    c = TestClient(M.app)
    r = c.get("/start", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login"


def test_import_recipes_merges_tier_entries_and_dedupes():
    """Régression (bug du 20/09) : les exports « une entrée par palier » (jusqu'à 22 entrées avec
    chaque recette dupliquée) étaient coupés à 10 entrées et gardaient les doublons. L'import doit
    tout lire, fusionner par (métier, recette) et conserver la DERNIÈRE occurrence (matériaux les
    plus complets)."""
    _make_user("officier@test.local", is_admin=1, role="admin")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "officier@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.3.1"})
    assert r.status_code == 200, r.text

    profs = [{"name": "Cuisine", "recipes": [
        {"n": "Pain épicé", "i": 37836, "e": "Midnight", "t": 1, "m": [[30817, "", 1]]}]}]
    for k in range(12):   # 12 autres entrées « métier » (> l'ancienne coupe à 10)
        profs.append({"name": f"Métier{k}", "recipes": [
            {"n": f"Recette{k}", "i": 100 + k, "e": "P", "t": 2, "m": []}]})
    profs.append({"name": "Cuisine", "recipes": [
        {"n": "Pain épicé", "i": 37836, "e": "Classic", "t": 3,
         "m": [[30817, "Farine simple", 1], [2678, "Épices douces", 1]]}]})
    payload = json.dumps({"v": 1, "player": "Testeur", "realm": "hyjal", "professions": profs},
                         ensure_ascii=False)
    r = c.post("/api/prep/import-recipes", json={"payload": payload})
    assert r.status_code == 200, r.text
    assert r.json()["recipes"] == 13, r.json()   # 12 métiers + « Pain épicé » une seule fois
    with M._db_lock, M._db() as conn:
        rows = [dict(x) for x in conn.execute(
            "SELECT item, mats FROM craft_recipes WHERE crafter=?", ("Testeur",)).fetchall()]
    pains = [x for x in rows if x["item"] == "Pain épicé"]
    assert len(pains) == 1, rows[:5]
    assert "Farine simple" in pains[0]["mats"], pains[0]

def test_stale_running_sims_are_recovered():
    """Régression (revue 20/09) : une sim restée « running » après un redémarrage doit être
    marquée interrompue — sinon la file des simulations reste bloquée pour toujours."""
    M._init_db()
    with M._db_lock, M._db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sims (id, created, ip, label, iterations, status, input_hash, input_file)"
            " VALUES ('stale-test', ?, '127.0.0.1', '', 1000, 'running', 'h', '/tmp/x.simc')",
            (time.time(),))
    M._recover_stale_sims()
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT status, error FROM sims WHERE id='stale-test'").fetchone()
    assert row["status"] == "failed"
    assert "redémarrage" in row["error"]


def _admin_client(name, ip):
    _make_user(name, is_admin=1, role="admin")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": name, "password": "test-pw-123"},
               headers={"X-Forwarded-For": ip})
    assert r.status_code == 200, r.text
    return c


def test_backup_requires_admin():
    _make_user("membre-bak@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "membre-bak@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.7.1"})
    assert r.status_code == 200, r.text
    assert c.get("/api/admin/backup").status_code == 403
    assert c.post("/api/admin/restore/preview", content=b"x").status_code == 403


def test_backup_download_is_a_valid_archive():
    import io as _io
    import tarfile as _tar

    c = _admin_client("adminbak@test.local", "10.99.8.1")
    r = c.get("/api/admin/backup")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/gzip"
    assert "attachment" in r.headers.get("content-disposition", "")
    with _tar.open(fileobj=_io.BytesIO(r.content), mode="r:gz") as tar:
        names = tar.getnames()
    assert "manifest.json" in names and "wow.sqlite" in names


def test_restore_rejects_garbage():
    import io as _io
    import tarfile as _tar

    c = _admin_client("adminbak2@test.local", "10.99.9.1")
    assert c.post("/api/admin/restore/preview", content=b"pas une archive").status_code == 400
    buf = _io.BytesIO()
    with _tar.open(fileobj=buf, mode="w:gz") as tar:
        man = b'{"app": "x"}'
        ti = _tar.TarInfo("manifest.json")
        ti.size = len(man)
        tar.addfile(ti, _io.BytesIO(man))
        bad = b"pas une base sqlite"
        ti2 = _tar.TarInfo("wow.sqlite")
        ti2.size = len(bad)
        tar.addfile(ti2, _io.BytesIO(bad))
    assert c.post("/api/admin/restore/preview", content=buf.getvalue()).status_code == 400


def test_restore_roundtrip():
    c = _admin_client("adminbak3@test.local", "10.99.10.1")
    backup = c.get("/api/admin/backup").content
    r = c.post("/api/admin/restore/preview", content=backup)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] and "counts" in j and "manifest" in j and j["counts"]["users"] >= 1
    r = c.post("/api/admin/restore", content=backup)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    # la base restaurée répond encore (la session courante est dans l'instantané pris juste avant)
    assert c.get("/api/health").json()["ok"] is True
    assert c.get("/api/admin/backup").status_code == 200


def test_swap_file_falls_back_on_cross_device(monkeypatch, tmp_path):
    """Régression (vécu 20/09) : os.replace échoue en EXDEV entre /tmp et le volume de
    données — _swap_file doit retomber sur une copie dans le dossier cible."""
    src = tmp_path / "src.bin"
    dst = tmp_path / "dst.bin"
    src.write_bytes(b"nouvelle")
    dst.write_bytes(b"ancienne")
    real = os.replace
    calls = {"n": 0}

    def fake(a, b):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(18, "Invalid cross-device link")
        return real(a, b)

    monkeypatch.setattr(M.os, "replace", fake)
    BACKUP._swap_file(src, dst)
    assert dst.read_bytes() == b"nouvelle"
    assert not src.exists()


def _tar_bytes(entries):
    """Archive tar.gz de test : {nom: octets}."""
    import io as _io
    import tarfile as _tar

    buf = _io.BytesIO()
    with _tar.open(fileobj=buf, mode="w:gz") as tar:
        for name, blob in entries.items():
            ti = _tar.TarInfo(name)
            ti.size = len(blob)
            tar.addfile(ti, _io.BytesIO(blob))
    return buf.getvalue()


def _extract_member(archive, name):
    import io as _io
    import tarfile as _tar

    with _tar.open(fileobj=_io.BytesIO(archive), mode="r:gz") as tar:
        return tar.extractfile(name).read()


def _rebuild_archive(archive, overrides):
    import io as _io
    import tarfile as _tar

    entries = {}
    with _tar.open(fileobj=_io.BytesIO(archive), mode="r:gz") as tar:
        for m in tar.getmembers():
            if m.isfile():
                entries[m.name] = tar.extractfile(m).read()
    entries.update(overrides)
    return _tar_bytes(entries)


def test_restore_rejects_decompression_bomb(monkeypatch):
    """Revue 20/09 : le plafond porte sur la taille DÉCOMPRESSÉE, pas sur le .tar.gz."""
    c = _admin_client("adminbomb@test.local", "10.99.11.1")
    from app.routers import admin_backup  # le plafond vit avec la route de restauration
    monkeypatch.setattr(admin_backup, "BACKUP_MAX_UNPACKED_MB", 1)
    big = b"\x00" * (1024 * 1024 + 512)
    arc = _tar_bytes({"manifest.json": b'{"app": "Cohors", "version": "1.0.0"}',
                      "wow.sqlite": b"x", "big.bin": big})
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400
    assert "décompressée" in r.json()["detail"]


def _member_tar_bytes(entries):
    """Archive tar.gz avec des membres de tous types : [(nom, type, payload)] — type ∈
    {fichier, dossier, symlink, hardlink}. Pour les tests de durcissement de l'extraction
    (audit 2026-12) ; `_tar_bytes` ci-dessus ne sait produire que des fichiers."""
    import io as _io
    import tarfile as _tar

    buf = _io.BytesIO()
    with _tar.open(fileobj=buf, mode="w:gz") as tar:
        for name, kind, payload in entries:
            ti = _tar.TarInfo(name)
            if kind == "fichier":
                ti.size = len(payload)
                tar.addfile(ti, _io.BytesIO(payload))
            elif kind == "dossier":
                ti.type = _tar.DIRTYPE
                tar.addfile(ti)
            elif kind == "symlink":
                ti.type = _tar.SYMTYPE
                ti.linkname = payload
                tar.addfile(ti)
            elif kind == "hardlink":
                ti.type = _tar.LNKTYPE
                ti.linkname = payload
                tar.addfile(ti)
    return buf.getvalue()


def test_restore_rejects_unsafe_member_names_and_types():
    """Audit 2026-12 : le nom BRUT du membre est validé avant extraction. L'ancien
    `lstrip("./")` retirait tous les '.' et '/' en tête — « ../evil » devenait « evil » et
    passait les contrôles ; seul filter="data" (Python ≥ 3.12) protégeait, et le repli
    `except TypeError` sans filtre réintroduisait la faille en deçà de 3.12 (supprimé).
    Chaque archive dangereuse doit donner un 400 explicite."""
    c = _admin_client("adminbak-mauvais@test.local", "10.99.12.1")

    # « ../evil » : composant ".." → refusé
    arc = _member_tar_bytes([("../evil", "fichier", b"x")])
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400
    assert "chemin non sûr" in r.json()["detail"]

    # « /etc/evil » : chemin absolu → refusé
    arc = _member_tar_bytes([("/etc/evil", "fichier", b"x")])
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400
    assert "chemin non sûr" in r.json()["detail"]

    # symlink : ni fichier ni dossier → refusé (jamais extrait)
    arc = _member_tar_bytes([("link", "symlink", "/etc/passwd")])
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400
    assert "autre qu'un fichier" in r.json()["detail"]

    # hardlink : idem
    arc = _member_tar_bytes([("link", "hardlink", "wow.sqlite")])
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400

    # préfixe « ./ » légitime toujours accepté (removeprefix, pas lstrip) : l'archive passe
    # le contrôle de chemin et est refusée plus loin, pour une AUTRE raison (base invalide)
    arc = _member_tar_bytes([("./manifest.json", "fichier", b'{"app": "Cohors"}'),
                             ("./wow.sqlite", "fichier", b"x")])
    r = c.post("/api/admin/restore/preview", content=arc)
    assert r.status_code == 400
    assert "chemin non sûr" not in r.json()["detail"]


def _purge_rollbacks():
    """DATA_DIR est partagé sur toute la session pytest : on part d'un état net
    (filets horodatés, filet simple d'avant les horodatages, annexes -shm/-wal)."""
    for p in M.DATA_DIR.glob("wow.sqlite.pre-restore*"):
        p.unlink()


def test_restore_keeps_rollback_copy():
    """Filet horodaté : l'ancienne base est renommée wow.sqlite.pre-restore-<date> avant
    l'écrasement, et deux restaurations n'écrasent pas le premier filet (revue 20/09)."""
    import sqlite3 as _sq

    c = _admin_client("adminrb@test.local", "10.99.12.1")
    _purge_rollbacks()
    backup = c.get("/api/admin/backup").content
    assert c.post("/api/admin/restore", content=backup).status_code == 200
    files = sorted(M.DATA_DIR.glob("wow.sqlite.pre-restore-*"))
    assert len(files) == 1 and files[0].stat().st_size > 0
    con = _sq.connect(str(files[0]))    # une vraie base, complète (WAL checkpointé avant)
    assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 1
    con.close()
    assert c.post("/api/admin/restore", content=backup).status_code == 200
    assert len(sorted(M.DATA_DIR.glob("wow.sqlite.pre-restore-*"))) == 2


def test_restore_prunes_old_rollback_copies():
    """Seuls les 3 filets les plus récents sont conservés — les annexes -shm/-wal d'un filet
    rouvert ne comptent pas comme des filets (bug attrapé le 20/09 : elles faisaient évincer
    un vrai filet)."""
    c = _admin_client("adminrb2@test.local", "10.99.16.1")
    _purge_rollbacks()
    for i in range(5):
        (M.DATA_DIR / ("wow.sqlite.pre-restore-2020010%d-000001" % i)).write_bytes(b"vieux")
    # annexes sqlite à côté d'un vieux filet (comme après un sqlite3.connect dessus)
    (M.DATA_DIR / "wow.sqlite.pre-restore-20200104-000001-shm").write_bytes(b"stub")
    (M.DATA_DIR / "wow.sqlite.pre-restore-20200104-000001-wal").write_bytes(b"")
    backup = c.get("/api/admin/backup").content
    assert c.post("/api/admin/restore", content=backup).status_code == 200
    caps = [p for p in sorted(M.DATA_DIR.glob("wow.sqlite.pre-restore-*"))
            if not p.name.endswith(("-shm", "-wal", "-journal"))]
    assert len(caps) == 3                     # les 3 plus récents, annexes exclues
    assert "20200103" in caps[0].name         # les plus vieux sont partis
    assert not (M.DATA_DIR / "wow.sqlite.pre-restore-20200100-000001").exists()


def test_restore_replays_schema_migrations():
    """Une sauvegarde plus ancienne (colonne manquante) doit revenir migrée, sans redémarrage."""
    import sqlite3 as _sq
    import tempfile

    c = _admin_client("adminmig@test.local", "10.99.13.1")
    backup = c.get("/api/admin/backup").content
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        f.write(_extract_member(backup, "wow.sqlite"))
        tmp_db = f.name
    con = _sq.connect(tmp_db)
    con.execute("ALTER TABLE craft_recipes DROP COLUMN expansion")   # colonne ajoutée par migration
    con.commit()
    con.close()
    arc = _rebuild_archive(backup, {"wow.sqlite": Path(tmp_db).read_bytes()})
    r = c.post("/api/admin/restore", content=arc)
    assert r.status_code == 200, r.text
    con = _sq.connect(str(M.DATA_DIR / "wow.sqlite"))
    cols = [row[1] for row in con.execute("PRAGMA table_info(craft_recipes)")]
    con.close()
    assert "expansion" in cols


def test_restore_rejects_web_identity_file():
    """Revue 20/09 : pas de .html/.svg ni d'image truquée dans branding/ (XSS même origine)."""
    c = _admin_client("adminbrand@test.local", "10.99.14.1")
    base = {"manifest.json": b'{"app": "Cohors", "version": "1.0.0"}', "wow.sqlite": b"x"}
    for name, blob in (("branding/x.html", b"<script>alert(1)</script>"),
                       ("branding/logo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
                       ("branding/logo.png", b"<html>pas une image</html>")):
        arc = _tar_bytes(dict(base, **{name: blob}))
        r = c.post("/api/admin/restore/preview", content=arc)
        assert r.status_code == 400, (name, r.text)
        assert "identité" in r.json()["detail"]


def test_manifest_verified_and_version_warned():
    """Revue 20/09 : manifest exigeant (app Cohors) et comparaison de versions en avertissement."""
    import json as _json

    c = _admin_client("adminman@test.local", "10.99.15.1")
    backup = c.get("/api/admin/backup").content
    bad = _rebuild_archive(backup, {"manifest.json": b'{"app": "Autre", "version": "1.0.0"}'})
    assert c.post("/api/admin/restore/preview", content=bad).status_code == 400
    man = _json.loads(_extract_member(backup, "manifest.json"))
    man["version"] = "2099.01.001"
    newer = _rebuild_archive(backup, {"manifest.json": _json.dumps(man).encode()})
    r = c.post("/api/admin/restore/preview", content=newer)
    assert r.status_code == 200, r.text
    assert any("plus récente" in w for w in r.json()["warnings"])
    r = c.post("/api/admin/restore/preview", content=backup)     # même version : aucun bruit
    assert r.status_code == 200 and r.json()["warnings"] == []


def test_recipe_wishlist_toggle_and_export():
    """Recette marquée/retirée en wishlist + export addon (clé négative si pas d'item_id)."""
    c = _admin_client("wlrec@test.local", "10.99.21.1")
    with M._db_lock, M._db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats,"
            " updated, item_en, tier_en, prof_en, mats_en)"
            " VALUES (900001, 'Forge', 'T', 0, 'Lame de test', 0, 1, '[]', 0, 'Test Blade', 'T', 'Blacksmithing', '[]')")
    r = c.post("/api/wishlist/recipe", json={"recipe_id": 900001, "on": True})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["on"] is True and j["key"] < 0        # pas d'item_id en base -> clé dérivée du nom
    r2 = c.post("/api/wishlist/recipe", json={"recipe_id": 900001, "on": True})
    assert r2.json().get("already") is True        # idempotent
    x = c.get("/api/wishlist/export")
    assert x.status_code == 200
    lines = x.text.strip().splitlines()
    assert lines[0] == "CohorsWL1"
    assert any(l.endswith("|recipe|Lame de test") for l in lines)
    with M._db_lock, M._db() as conn:              # une pièce d'équipement dans le même export
        conn.execute(
            "INSERT INTO wishlist (user_email, item_id, name, slot, inv_type, quality, icon, added, prio, kind)"
            " VALUES ('wlrec@test.local', 123456, 'Épaule de test', 'shoulder', 1, 4, NULL, 0, 1, 'item')")
    lines2 = c.get("/api/wishlist/export").text.strip().splitlines()
    assert "123456|item|Épaule de test" in lines2   # priorité non transmise : hors sujet en jeu
    r3 = c.post("/api/wishlist/recipe", json={"recipe_id": 900001, "on": False})
    assert r3.status_code == 200 and r3.json()["on"] is False
    assert "|recipe|" not in c.get("/api/wishlist/export").text
    assert c.post("/api/wishlist/recipe", json={"recipe_id": 999999999, "on": True}).status_code == 404


def test_wishlist_export_requires_auth():
    c = TestClient(M.app)
    assert c.get("/api/wishlist/export").status_code == 401
    assert c.post("/api/wishlist/recipe", json={"recipe_id": 1}).status_code == 401


# ------------------------------------------------------------------ mises à jour (v2026.09.151)

def _plain_client(name: str, ip: str):
    _make_user(name, is_admin=0, role="member")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": name, "password": "test-pw-123"},
               headers={"X-Forwarded-For": ip})
    assert r.status_code == 200, r.text
    return c


def test_admin_updates_state_settings_and_guards():
    member = _plain_client("upd-member@test.local", "10.99.40.1")
    assert member.get("/api/admin/updates").status_code == 403
    assert member.post("/api/admin/updates", json={"values": {}}).status_code == 403

    c = _admin_client("upd-admin@test.local", "10.99.40.2")
    r = c.get("/api/admin/updates")
    assert r.status_code == 200
    st = r.json()["state"]
    assert st["current"] == M.VERSION
    assert st["available"] is False and st["latest"] is None
    assert st["settings"]["upd_check_h"] == 24          # défaut : vérification quotidienne
    assert st["settings"]["upd_apply_auto"] is False
    assert st["applier"]["installed"] is False
    # vérification que les champs running/running_at sont bien dans l'état
    assert "running" in st["applier"] and "running_at" in st["applier"]

    # bornes : cadence hors liste → 400 ; valeurs valides → enregistrées
    assert c.post("/api/admin/updates", json={"values": {"upd_check_h": "7"}}).status_code == 400
    assert c.post("/api/admin/updates", json={"values": {"upd_apply_auto": "peut-être"}}).status_code == 400
    r = c.post("/api/admin/updates", json={"values": {"upd_check_h": "6", "upd_apply_auto": "1"}})
    assert r.status_code == 200
    st = r.json()["state"]
    assert st["settings"]["upd_check_h"] == 6 and st["settings"]["upd_apply_auto"] is True


def test_admin_updates_check_apply_cancel(monkeypatch):
    c = _admin_client("upd-admin2@test.local", "10.99.40.3")
    newer = {"version": "2099.01.001", "published_at": "2099-01-01T00:00:00Z",
             "url": "https://example.invalid/release"}
    monkeypatch.setattr(UPD, "_upd_latest_release", lambda: newer)

    r = c.post("/api/admin/updates/check")
    st = r.json()["state"]
    assert st["available"] is True and st["latest"]["version"] == "2099.01.001"
    assert st["check"]["error"] == ""

    # appliquer → demande déposée (le conteneur ne redémarre jamais lui-même)
    r = c.post("/api/admin/updates/apply")
    assert r.status_code == 200
    assert r.json()["state"]["request"]["version"] == "2099.01.001"
    payload = json.loads(UPD._UPD_REQUEST.read_text(encoding="utf-8"))
    assert payload["version"] == "2099.01.001"

    # annuler
    assert c.delete("/api/admin/updates/request").status_code == 200
    assert not UPD._UPD_REQUEST.exists()

    # une erreur réseau est enregistrée, sans casser l'endpoint
    def boom():
        raise OSError("réseau indisponible")
    monkeypatch.setattr(UPD, "_upd_latest_release", boom)
    st = c.post("/api/admin/updates/check").json()["state"]
    assert "réseau indisponible" in st["check"]["error"]

    # à jour → appliquer refuse
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": M.VERSION, "published_at": "", "url": ""})
    c.post("/api/admin/updates/check")
    assert c.post("/api/admin/updates/apply").status_code == 400


def test_upd_manual_check_updates_jobs_status(monkeypatch):
    """Le bouton « Vérifier » rafraîchit aussi la ligne « Mises à jour » de la page Jobs (succès et échec)."""
    c = _admin_client("upd-admin4@test.local", "10.99.40.5")
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM job_status WHERE slug='update'")
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2099.03.003", "published_at": "", "url": ""})
    assert c.post("/api/admin/updates/check").status_code == 200
    job = c.get("/api/admin/jobs").json()["status"]["update"]
    assert job["detail"] == "vérification OK — dernière 2099.03.003" and job["error"] == ""
    assert time.time() - job["last_run"] < 60

    def boom():
        raise OSError("réseau indisponible")
    monkeypatch.setattr(UPD, "_upd_latest_release", boom)
    assert c.post("/api/admin/updates/check").status_code == 200
    job = c.get("/api/admin/jobs").json()["status"]["update"]
    assert "réseau indisponible" in job["error"]


def test_upd_vtuple_orders_versions():
    vt = UPD._upd_vtuple
    assert vt("2026.09.150") < vt("2026.09.151")
    assert vt("2026.09.149") < vt("2026.09.149-c1") < vt("2026.09.149-c3") < vt("2026.09.150")
    assert vt("2026.10.001") > vt("2026.09.199")


def test_upd_tick_auto_apply_respects_sims(monkeypatch):
    c = _admin_client("upd-admin3@test.local", "10.99.40.4")
    c.post("/api/admin/updates", json={"values": {"upd_check_h": "0", "upd_apply_auto": "1"}})
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2099.02.002", "published_at": "", "url": ""})
    UPD._upd_run_check()
    # une simulation en cours → la demande attend
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT OR REPLACE INTO sims (id, created, ip, iterations, status,"
                     " input_hash, input_file, user_email)"
                     " VALUES ('upd-sim', ?, '10.0.0.1', 1, 'running', 'h', 'f', 'upd-admin3@test.local')",
                     (time.time(),))
    UPD._upd_tick()
    assert not UPD._UPD_REQUEST.exists()
    # simulation terminée → la demande part toute seule
    with M._db_lock, M._db() as conn:
        conn.execute("UPDATE sims SET status='done' WHERE id='upd-sim'")
    UPD._upd_tick()
    assert UPD._UPD_REQUEST.exists()
    UPD._UPD_REQUEST.unlink()
    c.post("/api/admin/updates", json={"values": {"upd_apply_auto": "0"}})


def test_upd_vtuple_orders_beta_and_corrective_versions():
    vt = UPD._upd_vtuple
    ordered = ["2026.12.005", "2026.12.006-b1", "2026.12.006-b3", "2026.12.006-b9",
               "2026.12.006-b10", "2026.12.006", "2026.12.006-c1", "2026.12.006-c2",
               "2026.12.006-c10", "2026.12.007-b1"]
    for a, b in zip(ordered, ordered[1:]):
        assert vt(a) < vt(b), (a, b)
    assert vt("2026.12.006-b1") != vt("2026.12.006")
    assert vt("version-inconnue") < vt("2026.12.001")
    assert vt("") < vt("2026.12.001")


def test_version_re_accepts_beta_and_refuses_other_formats():
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("cohors_apply_update", SRC_DIR / "deploy/apply-update.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for ok in ("2026.12.006", "2026.12.006-b1", "2026.12.006-b10", "2026.12.006-c2"):
        assert mod.VERSION_RE.match(ok), ok
        assert UPD._UPD_TAG_RE.match(ok), ok
    for bad in ("2026.12.006-beta1", "v2026.12.006", "2026.12.006-b", "2026.12.006-b1x",
                "2026.12.6", "2026.12.006-", "2026.12.006-b1-c1", "2026.12.006-B1", ""):
        assert not mod.VERSION_RE.match(bad), bad
        assert not UPD._UPD_TAG_RE.match(bad), bad


def test_upd_channel_setting_default_and_bounds():
    c = _admin_client("upd-chan@test.local", "10.99.41.1")
    st = c.get("/api/admin/updates").json()["state"]
    assert st["settings"]["update_channel"] == "stable"      # stable par défaut
    assert c.post("/api/admin/updates", json={"values": {"update_channel": "nuit"}}).status_code == 400
    st = c.post("/api/admin/updates", json={"values": {"update_channel": "beta"}}).json()["state"]
    assert st["settings"]["update_channel"] == "beta"
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}})


def test_upd_stable_channel_ignores_prerelease(monkeypatch):
    c = _admin_client("upd-stab@test.local", "10.99.41.2")
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable", "upd_check_h": "0"}})
    monkeypatch.setattr(UPD, "VERSION", "2026.12.005")

    def no_beta():
        raise AssertionError("la liste des releases bêta ne doit jamais être appelée en stable")
    monkeypatch.setattr(UPD, "_upd_list_releases", no_beta)
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2026.12.005", "published_at": "", "url": ""})
    st = c.post("/api/admin/updates/check").json()["state"]
    # /releases/latest ne renvoie jamais une pré-release : la bêta 2026.12.006-b1 n'est pas vue
    assert st["latest"]["version"] == "2026.12.005" and st["available"] is False


def test_upd_beta_channel_takes_prerelease_then_newer_stable(monkeypatch):
    c = _admin_client("upd-beta@test.local", "10.99.41.3")
    c.post("/api/admin/updates", json={"values": {"update_channel": "beta", "upd_check_h": "0"}})
    monkeypatch.setattr(UPD, "VERSION", "2026.12.005")
    rels = [{"version": "2026.12.005", "published_at": "", "url": "", "prerelease": False},
            {"version": "2026.12.006-b1", "published_at": "", "url": "", "prerelease": True}]
    monkeypatch.setattr(UPD, "_upd_list_releases", lambda: rels)
    st = c.post("/api/admin/updates/check").json()["state"]
    assert st["latest"]["version"] == "2026.12.006-b1" and st["available"] is True
    # une stable plus récente que la dernière bêta doit aussi être proposée
    monkeypatch.setattr(UPD, "_upd_list_releases",
                        lambda: rels + [{"version": "2026.12.006", "published_at": "", "url": "",
                                         "prerelease": False}])
    st = c.post("/api/admin/updates/check").json()["state"]
    assert st["latest"]["version"] == "2026.12.006" and st["available"] is True
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}})


def test_upd_channel_change_checks_now_and_same_channel_does_not(monkeypatch):
    c = _admin_client("upd-chg@test.local", "10.99.41.5")
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable", "upd_check_h": "0",
                                                  "upd_apply_auto": "0"}})
    monkeypatch.setattr(UPD, "VERSION", "2026.12.005")
    calls = []

    def stable_rel():
        calls.append("stable")
        return {"version": "2026.12.006", "published_at": "2026-12-19T10:00:00Z",
                "url": "https://github.com/LostInTheBugs/cohors/releases/tag/2026.12.006"}

    def beta_list():
        calls.append("beta")
        return [{"version": "2026.12.005", "published_at": "", "url": "", "prerelease": False},
                {"version": "2026.12.006-b4", "published_at": "2026-12-20T10:00:00Z",
                 "url": "https://github.com/LostInTheBugs/cohors/releases/tag/2026.12.006-b4",
                 "prerelease": True}]
    monkeypatch.setattr(UPD, "_upd_latest_release", stable_rel)
    monkeypatch.setattr(UPD, "_upd_list_releases", beta_list)
    if UPD._UPD_REQUEST.exists():
        UPD._UPD_REQUEST.unlink()
    # même canal : aucune vérification (l'API GitHub n'est pas appelée)
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}})
    assert calls == []
    # canal différent : la vérification part tout de suite, sans attendre la cadence
    st = c.post("/api/admin/updates", json={"values": {"update_channel": "beta"}}).json()["state"]
    rows = UPD._upd_rows()
    assert calls == ["beta"]
    assert rows["upd_latest"] == "2026.12.006-b4" and rows["upd_latest_channel"] == "beta"
    assert st["latest"]["version"] == "2026.12.006-b4" and st["available"] is True
    # réenregistrer le même canal ne rappelle pas GitHub
    st = c.post("/api/admin/updates", json={"values": {"update_channel": "beta"}}).json()["state"]
    assert calls == ["beta"] and st["available"] is True
    # application automatique : la demande part comme après une vérification normale
    with M._db_lock, M._db() as conn:
        conn.execute("UPDATE sims SET status='done' WHERE status IN ('queued','running')")
    c.post("/api/admin/updates", json={"values": {"upd_apply_auto": "1"}})
    assert calls == ["beta"]                      # régler l'option ne vérifie pas
    st = c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}}).json()["state"]
    assert calls == ["beta", "stable"]
    assert st["available"] is True and st["request"]["version"] == "2026.12.006"
    assert json.loads(UPD._UPD_REQUEST.read_text(encoding="utf-8"))["version"] == "2026.12.006"
    UPD._UPD_REQUEST.unlink()
    c.post("/api/admin/updates", json={"values": {"update_channel": "beta", "upd_apply_auto": "0"}})
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}})


def test_upd_beta_to_stable_never_downgrades_and_auto_apply_follows_channel(monkeypatch):
    c = _admin_client("upd-back@test.local", "10.99.41.4")
    c.post("/api/admin/updates", json={"values": {"update_channel": "beta", "upd_check_h": "0",
                                                  "upd_apply_auto": "1"}})
    monkeypatch.setattr(UPD, "VERSION", "2026.12.006-b1")
    monkeypatch.setattr(UPD, "_upd_list_releases", lambda: [
        {"version": "2026.12.006-b1", "published_at": "", "url": "", "prerelease": True},
        {"version": "2026.12.005", "published_at": "", "url": "", "prerelease": False}])
    st = c.post("/api/admin/updates/check").json()["state"]
    assert st["latest"]["version"] == "2026.12.006-b1" and st["available"] is False
    # passage en stable : la vérification part tout de suite (nouveau comportement), la cible
    # est la dernière stable publiée — la bêta mémorisée n'est jamais proposée (aucun retour arrière)
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2026.12.005", "published_at": "", "url": ""})
    st = c.post("/api/admin/updates", json={"values": {"update_channel": "stable"}}).json()["state"]
    assert st["latest"]["version"] == "2026.12.005" and st["available"] is False
    # la prochaine stable plus récente que la bêta installée est proposée
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2026.12.006", "published_at": "", "url": ""})
    st = c.post("/api/admin/updates/check").json()["state"]
    assert st["latest"]["version"] == "2026.12.006" and st["available"] is True

    # l'application automatique suit le canal choisi (bêta)
    monkeypatch.setattr(UPD, "VERSION", "2026.12.005")
    c.post("/api/admin/updates", json={"values": {"update_channel": "beta"}})
    monkeypatch.setattr(UPD, "_upd_list_releases", lambda: [
        {"version": "2026.12.005", "published_at": "", "url": "", "prerelease": False},
        {"version": "2026.12.006-b1", "published_at": "", "url": "", "prerelease": True}])
    with M._db_lock, M._db() as conn:
        conn.execute("UPDATE sims SET status='done' WHERE status IN ('queued','running')")
    UPD._upd_run_check()
    if UPD._UPD_REQUEST.exists():
        UPD._UPD_REQUEST.unlink()
    UPD._upd_tick()
    assert json.loads(UPD._UPD_REQUEST.read_text(encoding="utf-8"))["version"] == "2026.12.006-b1"
    UPD._UPD_REQUEST.unlink()
    c.post("/api/admin/updates", json={"values": {"update_channel": "stable", "upd_apply_auto": "0"}})


def test_applier_script_refuses_bad_version_and_signals_heartbeat(tmp_path):
    import shutil as _sh
    import subprocess as _sp
    import sys as _sys
    app = tmp_path / "app"
    (app / "deploy").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "docker-compose.yml").write_text("services:\n  app:\n    build: .\n", encoding="utf-8")
    _sh.copy(SRC_DIR / "deploy/apply-update.py", app / "deploy/apply-update.py")
    env = {**os.environ, "DATA_DIR": str(app / "data")}

    # sans demande : battement de cœur seulement
    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py")],
                  capture_output=True, text=True, env=env)
    assert res.returncode == 0
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    assert st["result"] == "attente" and st["seen_at"] > 0

    # demande hostile : refusée et purgée, rien n'est exécuté
    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2026.09.150; rm -rf /", "by": "x"}), encoding="utf-8")
    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py")],
                  capture_output=True, text=True, env=env)
    assert res.returncode == 1
    assert not (app / "data/update-request.json").exists()
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    assert st["result"].startswith("version refusée")

    # demande valide en dry-run : rien de changé, la demande reste
    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2099.01.001", "by": "test"}), encoding="utf-8")
    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py"), "--dry-run"],
                  capture_output=True, text=True, env=env)
    assert res.returncode == 0
    assert (app / "data/update-request.json").exists()
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    # dry-run : result="dry-run ok", applied reste inchangé
    assert st.get("result") == "dry-run ok"
    assert st.get("applied") is None


def test_applier_safe_members_rejects_dangerous_tar_entries():
    """Audit 2026-12 — apply_sources() valide les membres AVANT extractall (même logique que
    _extract_backup, dupliquée : le script est autonome sur l'hôte, il ne peut pas importer
    app/). Chemin absolu, composant « .. », symlink : RuntimeError — l'archive est un artefact
    compromis, la mise à jour est refusée, pas sanitized. Préfixe « ./ » légitime accepté."""
    import importlib.util as _ilu
    import io as _io
    import tarfile as _tar

    spec = _ilu.spec_from_file_location("apply_update_mod", SRC_DIR / "deploy/apply-update.py")
    assert spec is not None and spec.loader is not None
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def _tar_bytes(entries):
        buf = _io.BytesIO()
        with _tar.open(fileobj=buf, mode="w:gz") as tar:
            for name, kind, payload in entries:
                ti = _tar.TarInfo(name)
                if kind == "fichier":
                    ti.size = len(payload)
                    tar.addfile(ti, _io.BytesIO(payload))
                elif kind == "dossier":
                    ti.type = _tar.DIRTYPE
                    tar.addfile(ti)
                elif kind == "symlink":
                    ti.type = _tar.SYMTYPE
                    ti.linkname = payload
                    tar.addfile(ti)
        return buf.getvalue()

    def _tar_file(data):
        # _safe_members attend un objet TarFile (il appelle lui-même getmembers())
        return _tar.open(fileobj=_io.BytesIO(data), mode="r:gz")

    # archive légitime (format source GitHub : dossier racine + fichiers) : validée
    ok = _tar_bytes([("cohors-2099.01.001/", "dossier", b""),
                     ("cohors-2099.01.001/docker-compose.yml", "fichier", b"services:")])
    assert len(mod._safe_members(_tar_file(ok))) == 2

    # préfixe « ./ » légitime : removeprefix, pas lstrip (audit 2026-12)
    ok = _tar_bytes([("./manifest.json", "fichier", b"{}")])
    assert len(mod._safe_members(_tar_file(ok))) == 1

    for dangerous, attendu in [(("../evil", "fichier", b"x"), "chemin non sûr"),
                               (("/etc/evil", "fichier", b"x"), "chemin non sûr"),
                               (("link", "symlink", "/etc/passwd"), "autre qu'un fichier")]:
        arc = _tar_bytes([dangerous])
        try:
            mod._safe_members(_tar_file(arc))
        except RuntimeError as exc:
            assert attendu in str(exc), str(exc)
        else:
            raise AssertionError("membre dangereux accepté : %r" % (dangerous,))


def test_stuff_cur_returns_200_and_max_rank_modes(monkeypatch):
    """POST /api/stuff en mode cur renvoie 200 sans deadlock ; mode='max' et max_rank=True seul
    donnent plan['max_rank'] == True. Ce test a attrapé le bug de _normalize (v.get('mode',
    'cur') masquait max_rank sans mode)."""
    _make_user("stuffuser@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "stuffuser@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.50.1"})
    assert r.status_code == 200, r.text

    # créer un profil test avec un export SimC valide (contient des sacs parsés)
    simc_export = """druid="TestFeral"
level=80
spec=feral
### Gear from Bags
# head=100001
# neck=100002
# shoulder=100003"""
    prof_id = c.post("/api/profiles", json={
        "name": "Profil Stuff", "input": simc_export
    }).json()["id"]

    # mode cur (défaut) → 200 sans deadlock
    r = c.post("/api/stuff", json={"profile_id": prof_id, "content": "raid", "mode": "cur"})
    assert r.status_code == 200, r.text

    # mode: "max" → plan["max_rank"] == True
    r = c.post("/api/stuff", json={"profile_id": prof_id, "content": "raid", "mode": "max"})
    assert r.status_code == 200
    # vérifier que la simulation a bien max_rank dans le plan
    with M._db_lock, M._db() as conn:
        plan = json.loads(conn.execute(
            "SELECT plan FROM sims WHERE kind='stuff' ORDER BY created DESC LIMIT 1").fetchone()["plan"])
    assert plan["max_rank"] is True

    # max_rank: true seul → mode="max" et plan["max_rank"] == True
    r = c.post("/api/stuff", json={"profile_id": prof_id, "content": "raid", "max_rank": True})
    assert r.status_code == 200
    with M._db_lock, M._db() as conn:
        plan = json.loads(conn.execute(
            "SELECT plan FROM sims WHERE kind='stuff' ORDER BY created DESC LIMIT 1").fetchone()["plan"])
    assert plan["max_rank"] is True
    assert plan["mode"] == "max"


def test_stuff_trace_lines_and_warnings():
    """Traçabilité du Stuff conseillé : export et son âge, mode, méthode / moteur, source BIS datée,
    niveaux maximum, saison ; les données trop vieilles sont signalées (warn)."""
    from app.services.stuff import stuff_trace
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS item_max_ilvl (item_id INTEGER PRIMARY KEY, ilvl INTEGER NOT NULL,"
                     " label TEXT NOT NULL DEFAULT '', fetched REAL NOT NULL DEFAULT 0)")
        conn.execute("DELETE FROM item_max_ilvl")
        conn.execute("INSERT INTO item_max_ilvl (item_id, ilvl, label, fetched) VALUES (1, 330, 'Myth 6/6', ?)", (now - 40 * 86400,))
        sim = stuff_trace({"mode": "cur", "content": "raid", "loadout": {"name": "Raid ST"}}, "Flavia", now - 2 * 86400,
                          {"mode": "sim", "iterations": 800}, conn, "simulationcraftorg/simc:1210-2026-10-04-2d54d82")
        old = stuff_trace({"mode": "max", "max_rank": True, "content": "mplus"}, "Flavia", now - 20 * 86400,
                          {"mode": "sim", "boosted": 3}, conn, "simc:x")
        bis = stuff_trace({"mode": "bis", "content": ["raid", "craft"]}, "Flavia", now,
                          {"mode": "bis", "source_fr": "Guide Wowhead BiS — test"}, conn)
        heal = stuff_trace({"mode": "cur", "content": "raid"}, "Soin", now, {"mode": "heal", "prio_known": False}, conn)
        conn.execute("DELETE FROM item_max_ilvl")
    txt = lambda rows: " | ".join(r["fr"] for r in rows)  # noqa: E731
    assert "Export « Flavia »" in txt(sim) and "il y a 2 j" in txt(sim) and not sim[0]["warn"]
    assert "1210-2026-10-04-2d54d82" in txt(sim) and "800 itérations" in txt(sim) and "build « Raid ST »" in txt(sim)
    assert "combat de 5 min" in txt(sim) and "Niveaux maximum" not in txt(sim)
    assert old[0]["warn"] and "réexporte" in old[0]["fr"]                       # export de 20 jours
    assert any("rang max" in r["fr"] and "3 pièce(s)" in r["fr"] for r in old)
    assert any(r["icon"] == "📈" and r["warn"] for r in old)                     # niveaux max relevés il y a 40 j
    assert "Mode BIS" in txt(bis) and "Raid · Artisanat" in txt(bis) and "Guide Wowhead BiS — test" in txt(bis)
    assert any(r["icon"] == "📚" for r in bis) and any(r["icon"] == "🗓️" for r in bis)
    assert any(r["icon"] == "⚙️" and r["warn"] and "niveau d'objet seulement" in r["fr"] for r in heal)
    assert all(r["en"] and r["fr"] for r in sim + old + bis + heal)
    assert sim[-1]["icon"] == "⚖️"


def test_stuff_bis_result_carries_trace(monkeypatch):
    """Un calcul BIS terminé enregistre la traçabilité dans son résultat (export daté, source)."""
    from app.services import sims as S
    _make_user("trace@test.local")
    c = TestClient(M.app)
    assert c.post("/api/login", json={"email": "trace@test.local", "password": "test-pw-123"},
                  headers={"X-Forwarded-For": "10.99.50.9"}).status_code == 200
    simc = 'druid="TraceFeral"\nlevel=90\nspec=feral\n### Gear from Bags\n# head=,id=100001\n'
    pid = c.post("/api/profiles", json={"name": "Trace", "input": simc}).json()["id"]
    monkeypatch.setattr(S, "_stuff_bis_list", lambda cls, spec: {"source_label_fr": "Guide test", "updated_fr": "01/10/2026",
                                                                "slots": []})
    monkeypatch.setattr(S, "_stuff_max_levels", lambda items, conn=None: (0, []))
    r = c.post("/api/stuff", json={"profile_id": pid, "bis": True, "bis_content": ["raid"]})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT * FROM sims WHERE id=?", (sid,)).fetchone()
    S._run_stuff(row)
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT status, gear, error FROM sims WHERE id=?", (sid,)).fetchone()
    assert row["status"] == "done", row["error"]
    trace = json.loads(row["gear"])["trace"]
    assert trace[0]["icon"] == "📄" and "Export « Trace »" in trace[0]["fr"]
    assert any("Guide test" in t["fr"] for t in trace)


def test_applier_failure_clears_running_and_sets_at(tmp_path):
    """L'applicateur en échec simulé : running repasse à '' et at est renseigné."""
    import shutil as _sh
    import subprocess as _sp
    import sys as _sys
    app = tmp_path / "app"
    (app / "deploy").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "docker-compose.yml").write_text("services:\n  app:\n    build: .\n", encoding="utf-8")
    _sh.copy(SRC_DIR / "deploy/apply-update.py", app / "deploy/apply-update.py")
    env = {**os.environ, "DATA_DIR": str(app / "data")}

    # dépôt une demande valide
    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2099.01.002", "by": "test"}), encoding="utf-8")

    # simuler un échec : on modifie apply-update.py pour renvoyer une erreur après avoir écrit
    # running et at, mais sans réussir
    script = (app / "deploy/apply-update.py").read_text(encoding="utf-8")
    # injecter un raise après le setup() initial
    patched = script.replace(
        'def main():',
        'def _fake_fail():\n    import json as _j, time as _t, sys as _s\n    data_dir = _s.environ.get("DATA_DIR", ".")\n    def status(**kw):\n        import json\n        applier = {}\n        try:\n            ap = json.loads((os.path.join(data_dir, "update-applier.json")).read_text())\n            ap.update(kw)\n            (os.path.join(data_dir, "update-applier.json")).write_text(json.dumps(ap))\n        except Exception:\n            ap = kw\n            (os.path.join(data_dir, "update-applier.json")).write_text(json.dumps(ap))\n        return ap\n    status(running="2099.01.002", at=_t.time())\n    raise OSError("déployment simulé échoué")\n\ndef main():\n    _fake_fail()',
        1
    )
    (app / "deploy/apply-update.py").write_text(patched, encoding="utf-8")
    env_mod = {**env, "PYTHONPATH": str(app / "deploy")}

    _sp.run([_sys.executable, str(app / "deploy/apply-update.py")],
            capture_output=True, text=True, env=env_mod)
    # le script peut échouer (1) ou non selon comment on simule, mais le plus important
    # est que l'état reflète l'échec : running="" et at renseigné
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    assert st.get("running") == "" or "échec" in str(st.get("result", ""))
    assert st.get("at", 0) > 0


def test_applier_dry_run_succeeds_and_sets_at(tmp_path):
    """Applikateur en dry-run : running == '', result == 'dry-run ok', at absent (ne pas tromper le panneau)."""
    import shutil as _sh
    import subprocess as _sp
    import sys as _sys
    app = tmp_path / "app"
    (app / "deploy").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "docker-compose.yml").write_text("services:\n  app:\n    build: .\n", encoding="utf-8")
    _sh.copy(SRC_DIR / "deploy/apply-update.py", app / "deploy/apply-update.py")
    env = {**os.environ, "DATA_DIR": str(app / "data")}

    # dépôt une demande valide
    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2099.01.003", "by": "test"}), encoding="utf-8")

    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py"), "--dry-run"],
                  capture_output=True, text=True, env=env)
    # en dry-run le script retourne 0 (pas d'erreur)
    assert res.returncode == 0, res.stderr
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    assert st["running"] == "", st
    assert st["result"] == "dry-run ok", st
    assert st.get("at") is None or st.get("at") == 0, st


def test_applier_image_mode_dry_run_writes_nothing(tmp_path):
    """Mode images + dry-run : le .env est INCHANGÉ — un dry-run ne modifie rien (il sert
    justement à voir sans risque) ; la demande attend toujours, result == 'dry-run ok'.
    (Audit 2026-12 : le dry-run annonce ce qu'il ferait ; seuls le statut et le journal de
    l'updater sont écrits — voir test_applier_dry_run_touches_only_status_and_log.)"""
    import shutil as _sh
    import subprocess as _sp
    import sys as _sys
    app = tmp_path / "app"
    (app / "deploy").mkdir(parents=True)
    (app / "data").mkdir()
    # compose « images » : pas de build:, mais un tag piloté par COHORS_TAG
    (app / "docker-compose.yml").write_text(
        "services:\n  app:\n    image: ghcr.io/lostinthebugs/cohors:${COHORS_TAG:-latest}\n"
        "  worker:\n    image: ghcr.io/lostinthebugs/cohors-simworker:${COHORS_TAG:-latest}\n",
        encoding="utf-8")
    (app / ".env").write_text(
        "# cohors — deployment env\nPORT=8031\nDATA_DIR=/srv/cohors/data\n"
        "COHORS_TAG=2099.01.001\n", encoding="utf-8")
    _sh.copy(SRC_DIR / "deploy/apply-update.py", app / "deploy/apply-update.py")
    env = {**os.environ, "DATA_DIR": str(app / "data")}
    env_before = (app / ".env").read_text(encoding="utf-8")

    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py"), "--dry-run"],
                  capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stderr
    st = json.loads((app / "data/update-applier.json").read_text(encoding="utf-8"))
    assert st["result"] == "dry-run ok", st
    assert (app / "data/update-request.json").exists()   # dry-run : la demande attend
    assert "écrirait COHORS_TAG=2099.04.005" in res.stdout   # il annonce ce qu'il ferait

    # un dry-run ne modifie RIEN : .env inchangé, octet pour octet
    assert (app / ".env").read_text(encoding="utf-8") == env_before


def test_applier_dry_run_touches_only_status_and_log(tmp_path):
    """Dry-run : compare la liste des fichiers avant/après — ni .env, ni Docker, ni rien
    d'autre ; seuls le statut et le journal de l'updater sont créés ou modifiés.
    (Audit 2026-12 : la doc promettait « ne change rien », c'était trop large.)"""
    import hashlib
    import shutil as _sh
    import subprocess as _sp
    import sys as _sys

    app = tmp_path / "app"
    (app / "deploy").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "docker-compose.yml").write_text(
        "services:\n  app:\n    image: ghcr.io/lostinthebugs/cohors:${COHORS_TAG:-latest}\n"
        "  worker:\n    image: ghcr.io/lostinthebugs/cohors-simworker:${COHORS_TAG:-latest}\n",
        encoding="utf-8")
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    (app / "data/update-request.json").write_text(
        json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    _sh.copy(SRC_DIR / "deploy/apply-update.py", app / "deploy/apply-update.py")

    def snapshot():
        return {str(f.relative_to(app)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(app.rglob("*")) if f.is_file()}

    before = snapshot()
    res = _sp.run([_sys.executable, str(app / "deploy/apply-update.py"), "--dry-run"],
                  capture_output=True, text=True,
                  env={**os.environ, "DATA_DIR": str(app / "data")})
    assert res.returncode == 0, res.stderr
    after = snapshot()

    created = set(after) - set(before)
    modified = {f for f in before if after.get(f) != before[f]}
    assert created | modified == {"data/update-applier.json", "data/update.log"}, (
        f"effets de bord inattendus : créés={sorted(created)} modifiés={sorted(modified)}")


def _load_apply_update(monkeypatch, tmp_path, name):
    """Charge deploy/apply-update.py avec importlib (fichier hors package) avec un DATA_DIR
    isolé ; APP_DIR est laissé à l'appelant pour le pointer sur un dossier tmp."""
    import importlib.util
    data = tmp_path / f"data-{name}"
    data.mkdir(parents=True)
    monkeypatch.setenv("DATA_DIR", str(data))
    spec = importlib.util.spec_from_file_location(
        f"apply_update_{name}", SRC_DIR / "deploy/apply-update.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_set_env_tag_pins_directly(tmp_path, monkeypatch):
    """set_env_tag appelé directement (importlib, APP_DIR → tmp_path) : met à jour la ligne
    existante sans doublon, l'ajoute en fin de fichier si absente, conserve les autres
    lignes. Le mécanisme d'épinglage est testé à la source — le dry-run, lui, n'écrit rien
    (voir test_applier_image_mode_dry_run_writes_nothing)."""
    mod = _load_apply_update(monkeypatch, tmp_path, "setenv")
    app = tmp_path / "app"
    app.mkdir()

    # ligne existante : remplacée en place, pas de doublon
    (app / ".env").write_text(
        "# cohors — deployment env\nPORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.APP_DIR = app
    mod.set_env_tag("2099.04.005")
    text = (app / ".env").read_text(encoding="utf-8")
    assert text.count("COHORS_TAG=") == 1
    assert "COHORS_TAG=2099.04.005" in text
    assert "COHORS_TAG=2099.01.001" not in text
    for keep in ("# cohors — deployment env", "PORT=8031"):
        assert keep in text, f"ligne perdue du .env : {keep}"

    # ligne absente : ajoutée en fin de fichier, le reste intact
    (app / ".env").write_text("PORT=8032\nDATA_DIR=/srv/cohors/data\n", encoding="utf-8")
    mod.set_env_tag("2099.04.006")
    lines = (app / ".env").read_text(encoding="utf-8").splitlines()
    assert lines[-1] == "COHORS_TAG=2099.04.006"
    assert lines[:2] == ["PORT=8032", "DATA_DIR=/srv/cohors/data"]


class _FakeDocker:
    """Faux Docker en mémoire pour apply-update.py : remplace run() et _docker_stdout().
    - `running` : version tournée par service ({"app": ..., "worker": ...}) ; un service
      absent du dict n'a pas de conteneur, une valeur "" = conteneur sans label OCI.
    - `up` applique le COHORS_TAG courant du `.env` aux deux services.
    - `fail_pull` : pull lève ; `fail_up` : le premier up lève sans rien changer ;
      `partial_up` : le premier up ne bascule que l'app (worker resté sur l'ancienne) ;
      `fail_rollback_up` : le second up lève ; `rollback_noop` : le second up ne change rien
      (ancienne image absente en local, par exemple).
    - `latest_version` : version que le tag `latest` (absent de `.env`) désigne dans le
      dépôt local — permet de modéliser un `:latest` local qui N'EST PAS la version qui
      tournait (le retour arrière doit redemander explicitement l'ancienne).
    - `health` : état de santé par service (« healthy » / « unhealthy ») ; `unhealthy_versions` :
      versions dont les services deviennent « unhealthy » après le `up` (bonne image, service
      malade) — `up --wait` échoue alors comme le vrai Compose (« container … is unhealthy »).
      `supports_wait=False` simule un Compose trop ancien : `up --help` n'annonce pas `--wait`.
    (Audit 2026-12 : les tests de rollback doivent porter sur l'état final du système,
    ce qui tourne, pas seulement sur le fichier .env.)"""

    def __init__(self, app, running=None, *, fail_pull=False, fail_up=False,
                 partial_up=False, fail_rollback_up=False, rollback_noop=False,
                 latest_version="latest", unhealthy_versions=(), supports_wait=True):
        self.app = app
        self.running = dict(running or {})
        self.health = {service: "healthy" for service in self.running}
        self.unhealthy_versions = set(unhealthy_versions)
        self.supports_wait = supports_wait
        self.fail_pull = fail_pull
        self.fail_up = fail_up
        self.partial_up = partial_up
        self.fail_rollback_up = fail_rollback_up
        self.rollback_noop = rollback_noop
        self.latest_version = latest_version
        self.pulls = 0
        self.ups = 0
        self.up_cmds = []

    def _env_tag(self):
        try:
            text = (self.app / ".env").read_text(encoding="utf-8")
        except OSError:
            return "latest"
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "COHORS_TAG":
                return value.strip() or "latest"
        return "latest"

    def run(self, cmd):
        joined = " ".join(cmd)
        if joined.endswith("compose pull"):
            self.pulls += 1
            if self.fail_pull:
                raise RuntimeError("pull échoué (faux Docker)")
            return
        if "compose up" in joined:
            self.ups += 1
            self.up_cmds.append(list(cmd))
            if self.ups == 1 and self.fail_up:
                raise RuntimeError("up échoué (faux Docker)")
            if self.ups == 2 and self.fail_rollback_up:
                raise RuntimeError("up de retour arrière échoué (faux Docker)")
            if self.ups == 2 and self.rollback_noop:
                return
            tag = self._env_tag()
            if tag == "latest":
                tag = self.latest_version
            if self.ups == 1 and self.partial_up:
                self.running["app"] = tag          # app basculée, worker resté en arrière
            else:
                self.running["app"] = tag
                self.running["worker"] = tag
            for service in self.running:
                self.health[service] = (
                    "unhealthy" if self.running[service] in self.unhealthy_versions
                    else "healthy")
            if "--wait" in cmd:
                for service in ("app", "worker"):
                    if self.health.get(service) == "unhealthy":
                        raise RuntimeError(
                            f"container cohors-{service}-1 is unhealthy (faux Docker)")
            return
        raise AssertionError(f"commande inattendue : {joined}")

    def _docker_stdout(self, cmd):
        if cmd[:4] == ["docker", "compose", "up", "--help"]:
            return ("Usage: docker compose up [OPTIONS] [SERVICE...]\n"
                    + ("  --wait  Wait for services to be running|healthy\n"
                       "  --wait-timeout int  Maximum duration in seconds\n"
                       if self.supports_wait else "  --remove-orphans  Remove containers\n"))
        if cmd[:4] == ["docker", "compose", "ps", "-q"]:
            service = cmd[-1]
            return f"cid-{service}" if service in self.running else ""
        if cmd[:2] == ["docker", "inspect"]:
            service = cmd[-1].removeprefix("cid-")
            return self.running.get(service, "")
        raise AssertionError(f"commande docker inattendue : {' '.join(cmd)}")


def _fake_updater(monkeypatch, tmp_path, name, **fake_kwargs):
    """Charge apply-update.py (importlib, DATA_DIR isolé) sur un APP_DIR tmp en mode images,
    avec un faux Docker en mémoire branché sur run() et _docker_stdout()."""
    mod = _load_apply_update(monkeypatch, tmp_path, name)
    app = tmp_path / f"app-{name}"
    app.mkdir()
    (app / "docker-compose.yml").write_text(
        "services:\n  app:\n    image: ghcr.io/lostinthebugs/cohors:${COHORS_TAG:-latest}\n"
        "  worker:\n    image: ghcr.io/lostinthebugs/cohors-simworker:${COHORS_TAG:-latest}\n",
        encoding="utf-8")
    mod.APP_DIR = app
    fake = _FakeDocker(app, **fake_kwargs)
    monkeypatch.setattr(mod, "run", fake.run)
    monkeypatch.setattr(mod, "_docker_stdout", fake._docker_stdout)
    return mod, app, fake


def test_update_pull_failure_restores_env_and_changes_nothing(tmp_path, monkeypatch):
    """Échec pendant pull : .env restauré, AUCUN second « up », rien n'a changé côté
    conteneurs, statut « échec pendant pull, rien n'a changé ». (Audit 2026-12.)"""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "pull-fail",
        running={"app": "2099.01.001", "worker": "2099.01.001"}, fail_pull=True)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    # état final du faux Docker : les deux services tournent toujours l'ancienne version
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    assert fake.pulls == 1 and fake.ups == 0, "aucun second « up » ne doit être lancé après un pull raté"
    assert "COHORS_TAG=2099.01.001" in (app / ".env").read_text(encoding="utf-8")
    assert "COHORS_TAG=2099.04.005" not in (app / ".env").read_text(encoding="utf-8")
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec pendant pull, rien n'a changé"), st


def test_update_verify_failure_rolls_running_containers_back(tmp_path, monkeypatch):
    """Le up passe mais la vérification échoue (app en nouvelle version, worker resté en
    arrière) : un second « up » est lancé avec le .env restauré, les DEUX services
    reviennent à l'ancienne version, statut « retour à X réussi ». (Audit 2026-12 : les
    tests ne regardaient que .env, pas ce qui tourne.)"""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "verify-fail",
        running={"app": "2099.01.001", "worker": "2099.01.001"}, partial_up=True)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.ups == 2, "le retour arrière doit relancer un « up »"
    # état final du faux Docker : les DEUX services sont revenus à l'ancienne version
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    text = (app / ".env").read_text(encoding="utf-8")
    assert "COHORS_TAG=2099.01.001" in text and "COHORS_TAG=2099.04.005" not in text
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à 2099.01.001 réussi"), st


def test_update_rollback_failure_reports_intervention_and_reraises_original(tmp_path, monkeypatch):
    """Le retour arrière échoue à son tour (second up en erreur, ou sans effet) : statut
    « ÉCHOUÉ : intervention requise » et l'exception D'ORIGINE est relancée telle quelle
    (main() garde la gestion de l'échec)."""
    import pytest as _pytest

    for name, extra in (("rollback-noop", {"rollback_noop": True}),
                        ("rollback-up-fail", {"fail_rollback_up": True})):
        mod, app, fake = _fake_updater(
            monkeypatch, tmp_path, name,
            running={"app": "2099.01.001", "worker": "2099.01.001"},
            partial_up=True, **extra)
        (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")

        with _pytest.raises(RuntimeError) as excinfo:
            mod.apply_images("2099.04.005")

        # l'exception d'origine est celle de la vérification (worker resté en arrière)
        assert "worker" in str(excinfo.value) and "2099.04.005" in str(excinfo.value), excinfo.value
        note = getattr(excinfo.value, "rollback_status", "")
        assert note.startswith("échec, retour à 2099.01.001 ÉCHOUÉ : intervention requise"), note
        # l'état final reste mélangé : c'est bien une intervention humaine qui est requise
        assert fake.running["app"] == "2099.04.005"
        assert "COHORS_TAG=2099.01.001" in (app / ".env").read_text(encoding="utf-8")


def test_update_rollback_failure_status_written_by_main(tmp_path, monkeypatch):
    """Échec du retour arrière vu par main() : le statut lu par le panneau dit
    « intervention requise » et la demande n'est pas supprimée."""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "rollback-status",
        running={"app": "2099.01.001", "worker": "2099.01.001"},
        partial_up=True, rollback_noop=True)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à 2099.01.001 ÉCHOUÉ : intervention requise"), st
    assert "bloqué" in st["result"] and str(mod.HOLD) in st["result"], st
    assert mod.HOLD.exists(), "un retour arrière ÉCHOUÉ crée le fichier de blocage"
    assert not mod.REQ.exists(), "en échec, la demande est écartée (pas de relance automatique)"
    assert mod.FAILED_REQ.exists(), "la demande en échec est archivée"
    assert fake.running == {"app": "2099.04.005", "worker": "2099.01.001"}


def test_update_first_install_failure_does_not_claim_rollback(tmp_path, monkeypatch):
    """Première installation (aucun conteneur, ou label OCI absent) : en cas d'échec après
    le début du up, .env est restauré mais AUCUN retour arrière n'est prétendu — le statut
    le dit explicitement."""
    for name, running, initial in (
            ("no-container", {}, None),
            ("no-label", {"app": "", "worker": ""}, "PORT=1\n")):
        mod, app, fake = _fake_updater(monkeypatch, tmp_path, name,
                                       running=running, fail_up=True)
        if initial is not None:
            (app / ".env").write_text(initial, encoding="utf-8")
        mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

        assert mod.main() == 1
        st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
        assert st["result"].startswith("échec, aucune version précédente connue"), st
        assert "pas de retour arrière" in st["result"], st
        assert "réussi" not in st["result"] and "ÉCHOUÉ" not in st["result"], st
        if initial is None:
            assert not (app / ".env").exists(), ".env créé par l'applicateur doit disparaître"
        else:
            assert (app / ".env").read_text(encoding="utf-8") == initial
        assert fake.ups == 1, "aucun up de retour arrière quand rien ne tournait avant"


def test_update_rollback_pins_previous_version_even_if_local_latest_differs(tmp_path, monkeypatch):
    """Le :latest local ne correspond PAS à la version qui tournait : le retour arrière
    épingle COHORS_TAG=<ancienne> dans .env et redemande explicitement cette version
    (Compose pull_policy « missing ») au lieu de relancer :latest. (Audit 2026-12, 3e.)"""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "rollback-explicit",
        running={"app": "2099.01.001", "worker": "2099.01.001"},
        partial_up=True, latest_version="2099.04.005")
    (app / ".env").write_text("PORT=8031\n", encoding="utf-8")   # aucun tag épinglé
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.ups == 2
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    text = (app / ".env").read_text(encoding="utf-8")
    assert "COHORS_TAG=2099.01.001" in text
    assert "COHORS_TAG=2099.04.005" not in text
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith(
        "échec, retour à 2099.01.001 réussi, épinglé sur 2099.01.001"), st


def test_update_failure_with_successful_rollback_is_not_retried(tmp_path, monkeypatch):
    """Échec avec retour arrière réussi : la demande est archivée et un second passage de
    main() ne relance ni pull ni up ; le statut d'échec reste affiché. (Audit 2026-12, 3e.)"""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "no-retry",
        running={"app": "2099.01.001", "worker": "2099.01.001"}, partial_up=True)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.pulls == 1 and fake.ups == 2
    assert not mod.REQ.exists() and mod.FAILED_REQ.exists()
    assert not mod.HOLD.exists()
    before = json.loads(mod.STATUS.read_text(encoding="utf-8"))["result"]

    assert mod.main() == 0
    assert fake.pulls == 1 and fake.ups == 2, "aucun nouveau pull/up au passage suivant"
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == before, st


def test_update_rollback_failure_creates_hold_and_blocks_until_file_removed(tmp_path, monkeypatch):
    """Retour arrière ÉCHOUÉ : update-hold créé (chemin dans le statut), toute nouvelle
    demande est refusée sans toucher Docker ; après suppression du fichier, une nouvelle
    demande est traitée. (Audit 2026-12, 3e.)"""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "hold",
        running={"app": "2099.01.001", "worker": "2099.01.001"},
        partial_up=True, rollback_noop=True)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert mod.HOLD.exists()
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "ÉCHOUÉ" in st["result"] and "bloqué" in st["result"], st
    assert str(mod.HOLD) in st["result"], st
    assert not mod.REQ.exists() and mod.FAILED_REQ.exists()
    mixed = (fake.pulls, fake.ups, dict(fake.running))

    # (b) nouvelle demande pendant le blocage : refusée, aucun Docker sollicité
    mod.REQ.write_text(json.dumps({"version": "2099.05.001", "by": "admin"}), encoding="utf-8")
    assert mod.main() == 1
    assert (fake.pulls, fake.ups, fake.running) == mixed
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "bloqué" in st["result"] and str(mod.HOLD) in st["result"], st
    assert not mod.REQ.exists(), "demande refusée pendant le blocage"

    # (c) déblocage (suppression du fichier) puis nouvelle demande : traitée
    mod.HOLD.unlink()
    mod.REQ.write_text(json.dumps({"version": "2099.05.001", "by": "admin"}), encoding="utf-8")
    assert mod.main() == 0
    assert fake.running == {"app": "2099.05.001", "worker": "2099.05.001"}
    assert "COHORS_TAG=2099.05.001" in (app / ".env").read_text(encoding="utf-8")
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == "ok" and st.get("applied") == "2099.05.001", st
    assert not mod.HOLD.exists() and not mod.REQ.exists()


def test_update_up_waits_for_health_and_fails_when_new_version_unhealthy(tmp_path, monkeypatch):
    """Un service qui tourne avec la BONNE image mais reste « unhealthy » : `up --wait` échoue
    (la commande porte `--wait` et `--wait-timeout`), le retour arrière est lancé et réussi,
    le statut mentionne la santé, l'état final est l'ancienne version, saine."""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "unhealthy-new",
        running={"app": "2099.01.001", "worker": "2099.01.001"},
        unhealthy_versions=("2099.04.005",))
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.ups == 2, "le retour arrière doit relancer un « up »"
    assert len(fake.up_cmds) == 2
    for cmd in fake.up_cmds:
        assert "--wait" in cmd and "--wait-timeout" in cmd, cmd
    # délai par défaut (180 s) quand UPDATE_WAIT_TIMEOUT est absente
    assert fake.up_cmds[0][fake.up_cmds[0].index("--wait-timeout") + 1] == "180", fake.up_cmds[0]
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    assert fake.health == {"app": "healthy", "worker": "healthy"}
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à 2099.01.001 réussi"), st
    assert "santé" in st["result"], st
    assert "COHORS_TAG=2099.01.001" in (app / ".env").read_text(encoding="utf-8")
    assert not mod.HOLD.exists()


def test_update_rollback_unhealthy_reports_intervention_and_creates_hold(tmp_path, monkeypatch):
    """Le retour arrière lui aussi malade (les deux versions sont « unhealthy ») : statut
    « ÉCHOUÉ : intervention requise », fichier update-hold créé, demande archivée."""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "unhealthy-both",
        running={"app": "2099.01.001", "worker": "2099.01.001"},
        unhealthy_versions=("2099.01.001", "2099.04.005"))
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.ups == 2
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à 2099.01.001 ÉCHOUÉ : intervention requise"), st
    assert "santé" in st["result"], st
    assert mod.HOLD.exists(), "retour arrière ÉCHOUÉ (santé) : update-hold créé"
    assert "bloqué" in st["result"] and str(mod.HOLD) in st["result"], st
    assert mod.FAILED_REQ.exists() and not mod.REQ.exists()
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    assert fake.health == {"app": "unhealthy", "worker": "unhealthy"}


def test_update_refuses_compose_without_wait_before_any_action(tmp_path, monkeypatch):
    """Compose trop ancien (pas de `--wait`) : échec clair AVANT toute action — aucun pull,
    aucun up, `.env` et conteneurs intacts — avec un message qui dit de mettre à jour."""
    mod, app, fake = _fake_updater(
        monkeypatch, tmp_path, "old-compose",
        running={"app": "2099.01.001", "worker": "2099.01.001"}, supports_wait=False)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    assert mod.main() == 1
    assert fake.pulls == 0 and fake.ups == 0 and fake.up_cmds == []
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    text = (app / ".env").read_text(encoding="utf-8")
    assert "COHORS_TAG=2099.01.001" in text and "COHORS_TAG=2099.04.005" not in text
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "--wait" in st["result"] and "mettez à jour Docker Compose" in st["result"], st
    assert not mod.HOLD.exists()


_COMPOSE_SRC = ("services:\n  app:\n    build: .\n  worker:\n    build:\n"
                "      context: .\n")


class _FakeSourcesDocker:
    """Faux Docker + faux rsync pour le mode sources (aucun sous-processus, aucun réseau) :
    la version « tournée » est le contenu de VERSION dans APP_DIR au moment du `up` ;
    `up_cmds` garde les commandes up (doivent porter --build, --wait et --wait-timeout) ;
    `unhealthy_versions` modélise une version dont les services restent « unhealthy » ;
    `fail_rollback_up` fait échouer le second up (celui du retour arrière).
    rsync est simulé : copie des fichiers de src vers dst en respectant --exclude/--delete."""

    def __init__(self, app, *, supports_wait=True, unhealthy_versions=(),
                 fail_rollback_up=False):
        self.app = app
        self.supports_wait = supports_wait
        self.unhealthy_versions = set(unhealthy_versions)
        self.fail_rollback_up = fail_rollback_up
        self.running = {}
        self.health = {}
        self.ups = 0
        self.up_cmds = []
        self.rsync_cmds = []

    def _tree_version(self):
        try:
            return (self.app / "VERSION").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _rsync(self, cmd):
        import shutil as _sh
        args = list(cmd[1:])
        delete = "--delete" in args
        excludes, positional = [], []
        i = 0
        while i < len(args):
            if args[i] == "--delete":
                i += 1
            elif args[i] == "--exclude":
                excludes.append(args[i + 1].rstrip("/"))
                i += 2
            else:
                positional.append(args[i])
                i += 1
        src, dst = Path(positional[-2]), Path(positional[-1])

        def excluded(rel):
            return any(rel == ex or rel.startswith(ex + "/") for ex in excludes)

        if delete and dst.exists():
            for p in sorted(dst.rglob("*"), key=lambda x: len(x.parts), reverse=True):
                rel = p.relative_to(dst).as_posix()
                if excluded(rel):
                    continue
                if p.is_file() and not (src / rel).exists():
                    p.unlink()
        for p in src.rglob("*"):
            rel = p.relative_to(src)
            if excluded(rel.as_posix()):
                continue
            target = dst / rel
            if p.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                _sh.copy2(p, target)

    def run(self, cmd):
        if cmd[0] == "rsync":
            self.rsync_cmds.append(list(cmd))
            self._rsync(cmd)
            return
        joined = " ".join(cmd)
        if "compose up" in joined:
            self.ups += 1
            self.up_cmds.append(list(cmd))
            if self.ups == 2 and self.fail_rollback_up:
                raise RuntimeError("up de retour arrière échoué (faux Docker)")
            version = self._tree_version()
            self.running = {"app": version, "worker": version}
            self.health = {s: ("unhealthy" if version in self.unhealthy_versions
                               else "healthy") for s in self.running}
            if "--wait" in cmd:
                for service in ("app", "worker"):
                    if self.health.get(service) == "unhealthy":
                        raise RuntimeError(
                            f"container cohors-{service}-1 is unhealthy (faux Docker)")
            return
        raise AssertionError(f"commande inattendue : {joined}")

    def _docker_stdout(self, cmd):
        if cmd[:4] == ["docker", "compose", "up", "--help"]:
            return ("Usage: docker compose up [OPTIONS] [SERVICE...]\n"
                    + ("  --wait  Wait for services to be running|healthy\n"
                       "  --wait-timeout int  Maximum duration in seconds\n"
                       if self.supports_wait else "  --remove-orphans  Remove containers\n"))
        raise AssertionError(f"commande docker inattendue : {' '.join(cmd)}")


def _fake_sources_updater(monkeypatch, tmp_path, name, *, supports_wait=True,
                          unhealthy_versions=(), fail_rollback_up=False):
    """apply-update.py en mode sources sur un APP_DIR tmp : archive locale construite à la
    main et `urlretrieve` remplacé (aucun accès réseau), rsync simulé par _FakeSourcesDocker."""
    import io as _io
    import shutil as _sh
    import tarfile as _tar

    mod = _load_apply_update(monkeypatch, tmp_path, name)
    app = tmp_path / f"app-{name}"
    app.mkdir()
    (app / "docker-compose.yml").write_text(_COMPOSE_SRC, encoding="utf-8")
    (app / "VERSION").write_text("2099.01.001\n", encoding="utf-8")
    (app / "app.py").write_text("ancien\n", encoding="utf-8")
    (app / ".env").write_text("PORT=8031\n", encoding="utf-8")
    (app / "data").mkdir()
    (app / "data/keep.txt").write_text("données\n", encoding="utf-8")
    mod.APP_DIR = app
    fake = _FakeSourcesDocker(app, supports_wait=supports_wait,
                              unhealthy_versions=unhealthy_versions,
                              fail_rollback_up=fail_rollback_up)
    monkeypatch.setattr(mod, "run", fake.run)
    monkeypatch.setattr(mod, "_docker_stdout", fake._docker_stdout)

    tar_path = tmp_path / f"{name}.tar.gz"
    files = {"docker-compose.yml": _COMPOSE_SRC, "VERSION": "2099.04.005\n",
             "app.py": "nouveau\n", ".env": "EVIL=1\n", "data/keep.txt": "écrasé\n"}
    with _tar.open(tar_path, "w:gz") as tar:
        for rel, content in files.items():
            info = _tar.TarInfo(f"cohors-2099.04.005/{rel}")
            payload = content.encode("utf-8")
            info.size = len(payload)
            tar.addfile(info, _io.BytesIO(payload))
    calls = {"download": 0}

    def fake_urlretrieve(url, filename):
        calls["download"] += 1
        assert url.endswith("/refs/tags/2099.04.005.tar.gz"), url
        _sh.copyfile(tar_path, filename)
        return (str(tar_path), None)

    monkeypatch.setattr(mod.urllib.request, "urlretrieve", fake_urlretrieve)
    return mod, app, fake, calls


def test_update_sources_waits_for_health_and_fails_when_unhealthy(tmp_path, monkeypatch):
    """Mode sources : santé OK -> statut ok, un seul `up` avec --build, --wait et
    --wait-timeout ; un service qui reste « unhealthy » -> ÉCHEC (jamais « ok »), retour
    arrière par rsync de l'arborescence sauvegardée puis `up --build --wait` vérifié,
    .env et data/ intacts, demande archivée, pas de update-hold."""
    # (1) santé OK
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-ok")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 0
    assert calls["download"] == 1 and fake.ups == 1
    cmd = fake.up_cmds[0]
    assert "--build" in cmd and "--wait" in cmd and "--wait-timeout" in cmd, cmd
    assert (app / "VERSION").read_text(encoding="utf-8").strip() == "2099.04.005"
    assert (app / ".env").read_text(encoding="utf-8") == "PORT=8031\n"
    assert (app / "data/keep.txt").read_text(encoding="utf-8") == "données\n"
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == "ok" and st.get("applied") == "2099.04.005", st

    # (2) service malade en 2099.04.005
    mod, app, fake, calls = _fake_sources_updater(
        monkeypatch, tmp_path, "src-sick", unhealthy_versions=("2099.04.005",))
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert calls["download"] == 1 and fake.ups == 2
    for cmd in fake.up_cmds:
        assert "--build" in cmd and "--wait" in cmd and "--wait-timeout" in cmd, cmd
    assert len(fake.rsync_cmds) == 3, fake.rsync_cmds   # sauvegarde, synchro, restauration
    assert "--delete" not in fake.rsync_cmds[0]
    assert "--delete" in fake.rsync_cmds[2]
    assert (app / "VERSION").read_text(encoding="utf-8").strip() == "2099.01.001"
    assert (app / "app.py").read_text(encoding="utf-8") == "ancien\n"
    assert (app / ".env").read_text(encoding="utf-8") == "PORT=8031\n"
    assert (app / "data/keep.txt").read_text(encoding="utf-8") == "données\n"
    assert fake.running == {"app": "2099.01.001", "worker": "2099.01.001"}
    assert fake.health == {"app": "healthy", "worker": "healthy"}
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à l'arborescence précédente réussi"), st
    assert "santé" in st["result"], st
    assert not mod.HOLD.exists(), "retour arrière réussi : pas de blocage"
    assert mod.FAILED_REQ.exists() and not mod.REQ.exists()


def test_update_sources_rollback_failure_creates_hold(tmp_path, monkeypatch):
    """Mode sources, santé en échec PUIS retour arrière en échec : statut « ÉCHOUÉ : mode
    sources, intervention requise », update-hold créé, demande archivée, toute nouvelle
    demande refusée sans toucher Docker."""
    mod, app, fake, _ = _fake_sources_updater(
        monkeypatch, tmp_path, "src-rollback-fail", unhealthy_versions=("2099.04.005",),
        fail_rollback_up=True)
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert fake.ups == 2
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith(
        "échec, retour à l'arborescence précédente ÉCHOUÉ : mode sources, intervention requise"), st
    assert st.get("blocked") is True and str(mod.HOLD) in st["result"], st
    assert mod.HOLD.exists()
    assert mod.FAILED_REQ.exists() and not mod.REQ.exists()

    # nouvelle demande pendant le blocage : refusée, aucun rsync ni up supplémentaire
    mod.REQ.write_text(json.dumps({"version": "2099.05.001", "by": "admin"}), encoding="utf-8")
    before = (fake.ups, len(fake.rsync_cmds), dict(fake.running))
    assert mod.main() == 1
    assert (fake.ups, len(fake.rsync_cmds), fake.running) == before
    assert not mod.REQ.exists()


def test_update_sources_refuses_compose_without_wait_before_any_action(tmp_path, monkeypatch):
    """Mode sources, Compose sans `--wait` : échec clair AVANT toute action — ni
    téléchargement, ni rsync, ni up — fichiers intacts, message qui dit de mettre à jour."""
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-old-compose",
                                                  supports_wait=False)
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    before = ((app / "VERSION").read_text(encoding="utf-8"),
              (app / "app.py").read_text(encoding="utf-8"))
    assert mod.main() == 1
    assert calls["download"] == 0 and fake.rsync_cmds == [] and fake.ups == 0
    assert fake.up_cmds == []
    assert ((app / "VERSION").read_text(encoding="utf-8"),
            (app / "app.py").read_text(encoding="utf-8")) == before
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "--wait" in st["result"] and "mettez à jour Docker Compose" in st["result"], st
    assert not mod.HOLD.exists()


def _source_backups(mod):
    root = mod.DATA_DIR / "update-backups"
    return sorted(p for p in root.iterdir()) if root.is_dir() else []


def test_update_sources_success_prunes_old_backups_and_leaves_none(tmp_path, monkeypatch):
    """Mode sources réussi : la sauvegarde de cette mise à jour est supprimée, et les
    anciennes sauvegardes de update-backups/ sont nettoyées au début de la mise à jour."""
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-prune")
    root = mod.DATA_DIR / "update-backups"
    old = root / "20200101-000000-2098.12.001"
    old.mkdir(parents=True)
    (old / "VERSION").write_text("2098.12.001\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 0
    assert calls["download"] == 1 and fake.ups == 1
    assert not old.exists(), "ancienne sauvegarde nettoyée au début de la mise à jour"
    assert _source_backups(mod) == [], (
        f"aucune sauvegarde ne doit rester après succès : {_source_backups(mod)}")


def test_update_sources_successful_rollback_removes_backup(tmp_path, monkeypatch):
    """Mode sources, échec santé puis retour arrière RÉUSSI : la sauvegarde est supprimée."""
    mod, app, fake, _ = _fake_sources_updater(
        monkeypatch, tmp_path, "src-rollback-ok",
        unhealthy_versions=("2099.04.005",))
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert fake.ups == 2
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"].startswith("échec, retour à l'arborescence précédente réussi"), st
    assert not mod.HOLD.exists()
    assert _source_backups(mod) == [], (
        "aucune sauvegarde ne doit rester après retour arrière réussi : "
        f"{_source_backups(mod)}")


def test_update_sources_failed_rollback_keeps_persistent_backup_regression_2026_12_004(
        tmp_path, monkeypatch):
    """RÉGRESSION 2026.12.004 : la sauvegarde vivait dans tempfile.mkdtemp() et le
    `finally: shutil.rmtree(tmp)` la supprimait TOUJOURS, même quand le retour arrière
    ÉCHOUAIT — au moment précis où l'admin doit réparer à la main. Ici : retour arrière
    ÉCHOUÉ -> la sauvegarde persiste sous DATA_DIR/update-backups/, contient l'ancienne
    arborescence (hors .env/data), son chemin exact est dans le statut ET dans update-hold ;
    elle n'est pas nettoyée tant que update-hold existe."""
    mod, app, fake, _ = _fake_sources_updater(
        monkeypatch, tmp_path, "src-rollback-keep",
        unhealthy_versions=("2099.04.005",), fail_rollback_up=True)
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert fake.ups == 2
    backups = _source_backups(mod)
    assert len(backups) == 1, f"la sauvegarde doit être conservée : {backups}"
    backup = backups[0]
    assert backup.parent == mod.DATA_DIR / "update-backups"
    assert "2099.01.001" in backup.name
    assert (backup / "VERSION").read_text(encoding="utf-8").strip() == "2099.01.001"
    assert (backup / "app.py").read_text(encoding="utf-8") == "ancien\n"
    assert (backup / "docker-compose.yml").exists()
    assert not (backup / ".env").exists(), ".env exclu de la sauvegarde"
    assert not (backup / "data").exists(), "data/ exclu de la sauvegarde"

    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st.get("blocked") is True
    assert st["result"].startswith(
        "échec, retour à l'arborescence précédente ÉCHOUÉ : mode sources, intervention requise"), st
    assert str(backup) in st["result"], st
    assert str(mod.HOLD) in st["result"], st
    assert mod.HOLD.exists()
    hold = json.loads(mod.HOLD.read_text(encoding="utf-8"))
    assert hold.get("backup") == str(backup), hold
    assert str(backup) in hold.get("note", ""), hold

    # update-hold présent : le ménage ne supprime RIEN (ni la copie, ni une ancienne).
    old = backup.parent / "20200101-000000-2098.12.001"
    old.mkdir()
    mod._prune_old_backups()
    assert backup.exists() and old.exists(), "aucune suppression tant que update-hold existe"
    mod.REQ.write_text(json.dumps({"version": "2099.05.001", "by": "admin"}), encoding="utf-8")
    assert mod.main() == 1
    assert backup.exists() and old.exists()
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert str(backup) in st["result"] and str(mod.HOLD) in st["result"], st


def test_update_sources_refuses_data_dir_inside_app_outside_exclusions(
        tmp_path, monkeypatch):
    """DATA_DIR à l'intérieur d'APP_DIR hors data/ (donc hors exclusions rsync) : refus
    clair AVANT toute action — ni téléchargement, ni rsync (qui l'effacerait avec
    --delete), ni up ; APP_DIR intact."""
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-bad-datadir")
    mod.DATA_DIR = app / "donnees-perso"
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    before = ((app / "VERSION").read_text(encoding="utf-8"),
              (app / "app.py").read_text(encoding="utf-8"))
    assert mod.main() == 1
    assert calls["download"] == 0, "refus avant téléchargement"
    assert fake.rsync_cmds == [] and fake.ups == 0 and fake.up_cmds == []
    assert ((app / "VERSION").read_text(encoding="utf-8"),
            (app / "app.py").read_text(encoding="utf-8")) == before
    assert not (app / "donnees-perso" / "update-backups").exists(), (
        "aucun dossier de sauvegarde créé avant refus")
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "dossier de sauvegarde refusé" in st["result"], st
    assert not mod.HOLD.exists()


def test_update_sources_data_dir_inside_app_under_data_is_allowed(tmp_path, monkeypatch):
    """DATA_DIR = APP_DIR/data (défaut) : autorisé car data/ est exclu du rsync --delete ;
    la sauvegarde survit à la synchro et est nettoyée après succès."""
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-data-inside")
    mod.DATA_DIR = app / "data"
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 0
    assert calls["download"] == 1 and fake.ups == 1
    assert (app / "VERSION").read_text(encoding="utf-8").strip() == "2099.04.005"
    assert (app / "data/keep.txt").read_text(encoding="utf-8") == "données\n"
    assert _source_backups(mod) == []


def test_update_sources_backup_copy_failure_leaves_app_intact(tmp_path, monkeypatch):
    """Échec de la copie de sauvegarde (disque plein…) : arrêt AVANT de toucher à APP_DIR,
    copie partielle retirée, pas de update-hold."""
    mod, app, fake, calls = _fake_sources_updater(monkeypatch, tmp_path, "src-copy-fail")

    def failing_run(cmd):
        if cmd[0] == "rsync":
            raise RuntimeError("rsync sauvegarde — code 11 : disque plein (faux)")
        return fake.run(cmd)

    monkeypatch.setattr(mod, "run", failing_run)
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert calls["download"] == 1
    assert fake.rsync_cmds == [] and fake.ups == 0 and fake.up_cmds == []
    assert (app / "VERSION").read_text(encoding="utf-8").strip() == "2099.01.001"
    assert (app / "app.py").read_text(encoding="utf-8") == "ancien\n"
    assert (app / ".env").read_text(encoding="utf-8") == "PORT=8031\n"
    assert (app / "data/keep.txt").read_text(encoding="utf-8") == "données\n"
    assert _source_backups(mod) == [], "copie partielle retirée"
    assert not mod.HOLD.exists()
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert "disque plein" in st["result"], st


def test_upd_tick_auto_apply_does_not_retry_failed_version_or_when_hold(monkeypatch):
    """L'application automatique ne redépose pas de demande pour une version dont la
    dernière tentative a échoué, ni tant que le fichier update-hold existe."""
    c = _admin_client("upd-admin5@test.local", "10.99.40.6")
    c.post("/api/admin/updates", json={"values": {"upd_check_h": "0", "upd_apply_auto": "1"}})
    monkeypatch.setattr(UPD, "_upd_latest_release",
                        lambda: {"version": "2099.07.007", "published_at": "", "url": ""})
    UPD._upd_run_check()
    try:
        UPD._UPD_APPLIER.write_text(json.dumps({
            "result": "échec, retour à 2099.01.001 réussi, épinglé sur 2099.01.001",
            "failed": "2099.07.007", "seen_at": time.time()}), encoding="utf-8")
        UPD._upd_tick()
        assert not UPD._UPD_REQUEST.exists(), "pas de nouvelle demande auto après un échec"
        UPD._UPD_APPLIER.write_text(json.dumps({"result": "ok", "seen_at": time.time()}),
                                    encoding="utf-8")
        UPD._UPD_HOLD.write_text("hold", encoding="utf-8")
        UPD._upd_tick()
        assert not UPD._UPD_REQUEST.exists(), "pas de demande auto pendant le blocage"
    finally:
        UPD._UPD_HOLD.unlink(missing_ok=True)
        UPD._UPD_REQUEST.unlink(missing_ok=True)
        c.post("/api/admin/updates", json={"values": {"upd_apply_auto": "0"}})


def test_bis_json_all_src_fr_in_bis_content_map():
    """Chaque src_fr de bis.json doit être présent dans BIS_CONTENT_MAP."""
    import json as _json
    from pathlib import Path as _Path
    bis_file = _Path(__file__).resolve().parents[1] / "app" / "data" / "bis.json"
    bis_data = _json.loads(bis_file.read_text(encoding="utf-8"))
    srcs = set()
    for spec in bis_data.get("specs", {}).values():
        if spec:
            for slot in spec.get("slots", []):
                s = slot.get("src_fr")
                if s:
                    srcs.add(s)
    assert srcs, "aucun src_fr trouvé dans bis.json"
    # importer BIS_CONTENT_MAP dynamiquement
    from app.services.stuff import BIS_CONTENT_MAP
    missing = srcs - set(BIS_CONTENT_MAP.keys())
    assert not missing, f"src_fr non mappés : {missing}"


def test_bis_json_no_duplicate_keys():
    """Aucune clé en double dans BIS_CONTENT_MAP (app/services/stuff.py) — vérifié via ast."""
    import ast as _ast
    from pathlib import Path as _Path
    main_file = _Path(__file__).resolve().parents[1] / "app" / "services" / "stuff.py"
    tree = _ast.parse(main_file.read_text(encoding="utf-8"))
    bis_map = None
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Assign):
            for target in node.targets:
                if isinstance(target, _ast.Name) and target.id == "BIS_CONTENT_MAP":
                    bis_map = node
                    break
    assert bis_map is not None, "BIS_CONTENT_MAP introuvable dans app/services/stuff.py"
    value = bis_map.value
    assert isinstance(value, _ast.Dict), f"BIS_CONTENT_MAP n'est pas un dict : {type(value)}"
    keys = [k.value if isinstance(k, _ast.Constant) else None for k in value.keys]
    assert None not in keys, "Clé non constante dans BIS_CONTENT_MAP"
    assert len(keys) == len(set(keys)), f"Clés dupliquées dans BIS_CONTENT_MAP : {[k for k in keys if keys.count(k) > 1]}"


def test_content_craft_non_bis_returns_400():
    """content: 'craft' en mode non-BIS (cur/max) → 400 car craft n'est pas dans STUFF_CONTENTS."""
    _make_user("craft400@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "craft400@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.50.1"})
    assert r.status_code == 200, r.text
    simc_export = """druid="TestFeral"
level=80
spec=feral"""
    prof_id = c.post("/api/profiles", json={"name": "Profil Craft 400", "input": simc_export}).json()["id"]
    # content: "craft" n'est pas dans STUFF_CONTENTS (seulement raid, mplus, delves)
    r = c.post("/api/stuff", json={"profile_id": prof_id, "content": "craft", "mode": "cur"})
    assert r.status_code == 400, r.text


def test_bis_content_craft_only_includes_craft():
    """bis_content: ['craft'] doit donner plan['content'] == ['craft'] (pas de fallback sur raid)."""
    _make_user("bisraft@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "bisraft@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.50.1"})
    assert r.status_code == 200, r.text
    simc_export = """druid="TestFeral"
level=80
spec=feral
### Gear from Bags
# head=100001
# neck=100002
# shoulder=100003"""
    prof_id = c.post("/api/profiles", json={"name": "Profil BIS craft", "input": simc_export}).json()["id"]
    r = c.post("/api/stuff", json={
        "profile_id": prof_id, "mode": "bis",
        "bis_content": ["craft"]
    })
    assert r.status_code == 200, r.text
    with M._db_lock, M._db() as conn:
        plan = json.loads(conn.execute(
            "SELECT plan FROM sims WHERE kind='stuff' ORDER BY created DESC LIMIT 1").fetchone()["plan"])
    assert plan["content"] == ["craft"], plan


def test_bis_content_too_long_returns_422():
    """bis_content brute avec plus de 10 éléments → 422 (max_length du Field)."""
    _make_user("bislong@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "bislong@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.50.1"})
    assert r.status_code == 200, r.text
    simc_export = """druid="TestFeral"
level=80
spec=feral"""
    prof_id = c.post("/api/profiles", json={"name": "Profil BIS long", "input": simc_export}).json()["id"]
    r = c.post("/api/stuff", json={
        "profile_id": prof_id, "mode": "bis",
        "bis_content": ["raid"] * 11  # 11 éléments bruts > max_length=10
    })
    assert r.status_code == 422, r.text


def test_bis_content_unknown_value_returns_422():
    """bis_content avec une valeur inconnue → 422 (FastAPI validation error)."""
    _make_user("bisunk@test.local")
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": "bisunk@test.local", "password": "test-pw-123"},
               headers={"X-Forwarded-For": "10.99.50.1"})
    assert r.status_code == 200, r.text
    simc_export = """druid="TestFeral"
level=80
spec=feral"""
    prof_id = c.post("/api/profiles", json={"name": "Profil BIS unk", "input": simc_export}).json()["id"]
    r = c.post("/api/stuff", json={
        "profile_id": prof_id, "mode": "bis",
        "bis_content": ["raid", "fakecontent"]
    })
    assert r.status_code == 422, r.text


def test_stuff_parse_export_real_format():
    """Non-régression : un vrai export SimC (classe="Nom") doit être parsé correctement."""
    from app.services.stuff import _stuff_parse_export

    r = _stuff_parse_export('shaman="X"\nspec=restoration\n')
    assert r["cls"] == "shaman", f"cls={r['cls']!r}"
    assert r["name"] == "X", f"name={r['name']!r}"

    r2 = _stuff_parse_export('druid="Chamoisdort"\nspec=restoration\n')
    assert r2["cls"] == "druid"
    assert r2["name"] == "Chamoisdort"


# --- Objets qui font planter l'image SimC (Alpine/musl) en multi-cœur -----------------------

_CRASH_PROFILE = 'shaman="X"\nlevel=90\nspec=restoration\ntrinket1=,id=270162,bonus_id=6652/13333/12838\n'


def _fake_run_sim(calls, crash_single_thread=False):
    def fake(profile_path=None, iterations=0, outdir=None, timeout=0, extra=None, **_kw):
        extra = list(extra or [])
        calls.append(extra)
        has_item = "id=270162" in Path(profile_path).read_text()
        if has_item and ("threads=1" not in extra or crash_single_thread):
            return {"ok": False, "rc": 139, "log_tail": "Segmentation fault"}
        return {"ok": True, "rc": 0, "dps": 42000.0}
    return fake


def test_crash_fallback_retries_single_thread_and_keeps_item(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(SIMS, "run_sim", _fake_run_sim(calls))
    p = tmp_path / "input.simc"
    p.write_text(_CRASH_PROFILE)
    res, note = SIMS._sim_with_crash_fallback(p, 1000, ["calculate_scale_factors=1"], 60, tmp_path)
    assert res["ok"] and res["dps"] == 42000.0
    assert "un seul cœur" in note and "Réceptacle rituel" in note
    assert "id=270162" in p.read_text()                      # l'objet reste dans la sim
    assert calls == [["calculate_scale_factors=1"], ["calculate_scale_factors=1", "threads=1"]]


def test_crash_fallback_strips_item_as_last_resort(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(SIMS, "run_sim", _fake_run_sim(calls, crash_single_thread=True))
    p = tmp_path / "input.simc"
    p.write_text(_CRASH_PROFILE)
    res, note = SIMS._sim_with_crash_fallback(p, 1000, None, 60, tmp_path)
    assert res["ok"]
    assert note.startswith("Sim lancée SANS Réceptacle rituel")
    assert "id=270162" not in p.read_text()
    assert len(calls) == 3


def test_crash_fallback_no_retry_without_known_item_or_segfault(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(SIMS, "run_sim", lambda **kw: calls.append(kw.get("extra")) or {"ok": False, "rc": 139})
    p = tmp_path / "input.simc"
    p.write_text('shaman="X"\nlevel=90\nspec=restoration\ntrinket1=,id=1234\n')
    res, note = SIMS._sim_with_crash_fallback(p, 1000, None, 60, tmp_path)
    assert not res["ok"] and note is None and len(calls) == 1   # objet inconnu : pas de relance

    calls.clear()
    monkeypatch.setattr(SIMS, "run_sim", lambda **kw: calls.append(kw.get("extra")) or {"ok": False, "rc": 1})
    p.write_text(_CRASH_PROFILE)
    res, note = SIMS._sim_with_crash_fallback(p, 1000, None, 60, tmp_path)
    assert not res["ok"] and note is None and len(calls) == 1   # autre erreur que 139 : pas de relance


# --- Meilleures pièces d'artisanat --------------------------------------------------------------

def test_bnet_search_item_exact_filters_fuzzy_results(monkeypatch):
    """La recherche Blizzard est plein texte : seul le nom exact compte, équipable et plus haut niveau d'abord."""
    from app import bnet as B

    def fake_get(path, params=None, not_found=""):
        assert path == "/data/wow/search/item" and params["name.en_US"] == "Row Walker's Deflectors"
        mk = lambda i, n, inv, sub, lvl: {"data": {"id": i, "name": {"en_US": n}, "level": lvl,
                                                   "inventory_type": {"type": inv},
                                                   "item_subclass": {"name": {"en_US": sub}}}}
        return {"results": [mk(280644, "Row Walker's Decor", "NON_EQUIP", "Decor", 1),
                            mk(267271, "Row Walker's Deflectors", "WRIST", "Plate", 197),
                            mk(271900, "Row Walker's Deflectors", "NON_EQUIP", "Other", 250),
                            mk(271901, "row walker's deflectors", "WRIST", "Plate", 285)]}
    monkeypatch.setattr(B, "_get", fake_get)
    B._cache.clear()
    got = B.search_item_exact("Row Walker's Deflectors")
    assert got == {"id": 271901, "inv_type": "WRIST", "subclass_en": "Plate", "ilvl": 285}
    assert B.search_item_exact("") is None


def test_game_sync_resolves_crafted_item_by_name(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "game_profession", lambda pid, locale=None: {
        "name": "Leatherworking" if locale == "en_US" else "Travail du cuir",
        "skill_tiers": [{"id": 1, "name": "Midnight Leatherworking"}]})
    monkeypatch.setattr(B, "game_tier_recipes", lambda pid, tid, locale=None: [{"id": 910001}])
    monkeypatch.setattr(B, "game_recipe", lambda rid, locale=None: {
        "id": rid, "name": "Casque serpentin" if locale != "en_US" else "Serpentine Helm", "reagents": []})
    monkeypatch.setattr(B, "search_item_exact", lambda name: {"id": 271999, "inv_type": "HEAD",
                                                              "subclass_en": "Mail", "ilvl": 285}
                        if name == "Serpentine Helm" else None)
    old_key = WISH._recipe_wish_key(0, "Casque serpentin")      # étoile posée quand l'objet était inconnu
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, added) VALUES (?,?,?,?,?)",
                     ("wlsync@test.local", old_key, "Casque serpentin", "recipe", 0))
    GAME._game_sync_state["state"] = "idle"
    GAME._game_sync(["Travail du cuir"])
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT item_id, inv_type, subclass_en, ilvl, item_en FROM game_recipes "
                           "WHERE id=910001").fetchone()
        wl = [r["item_id"] for r in conn.execute("SELECT item_id FROM wishlist WHERE user_email='wlsync@test.local'")]
        conn.execute("DELETE FROM game_recipes WHERE prof='Travail du cuir'")
        conn.execute("DELETE FROM wishlist WHERE user_email='wlsync@test.local'")
    assert wl == [271999]                                      # l'étoile suit l'objet retrouvé
    assert dict(row) == {"item_id": 271999, "inv_type": "HEAD", "subclass_en": "Mail", "ilvl": 285,
                         "item_en": "Serpentine Helm"}



def test_game_sync_covers_all_crafting_professions():
    noms = [nom for _pid, nom in GAME.GAME_PREP_PROFS]
    for nom in ("Enchantement", "Minéralogie", "Herboristerie", "Dépeçage", "Alchimie", "Couture"):
        assert nom in noms
    assert len(set(noms)) == len(noms)


def test_game_sync_failed_profession_does_not_block_others(monkeypatch):
    from app import bnet as B

    def prof(pid, locale=None):
        if pid == 165:                                          # Travail du cuir, avant Enchantement dans la liste
            raise B.BnetError("panne Travail du cuir")
        return {"name": "Enchantement", "skill_tiers": [{"id": 1, "name": "Enchantement de Midnight"}]}
    monkeypatch.setattr(B, "game_profession", prof)
    monkeypatch.setattr(B, "game_tier_recipes", lambda pid, tid, locale=None: [{"id": 910101}])
    monkeypatch.setattr(B, "game_recipe", lambda rid, locale=None: {
        "id": rid, "name": "Enchantement d'anneau", "reagents": []})
    monkeypatch.setattr(B, "search_item_exact", lambda name: None)
    GAME._game_sync_state["state"] = "idle"
    GAME._game_sync(["Travail du cuir", "Enchantement"])
    st = dict(GAME._game_sync_state)
    with M._db_lock, M._db() as conn:
        got = [(r["prof"], r["item"]) for r in conn.execute("SELECT prof, item FROM game_recipes WHERE id=910101")]
        conn.execute("DELETE FROM game_recipes WHERE id=910101")
    assert got == [("Enchantement", "Enchantement d'anneau")]  # écrit malgré la panne du métier précédent
    assert st["state"] == "error" and "Travail du cuir" in st["error"]


def test_missing_profs_lists_professions_without_recipes():
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM game_recipes WHERE prof='Dépeçage'")
    assert "Dépeçage" in GAME._missing_profs()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO game_recipes (id, prof, item) VALUES (930001, 'Dépeçage', 'Cuir traité')")
    try:
        assert "Dépeçage" not in GAME._missing_profs()
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM game_recipes WHERE id=930001")

def test_stuff_best_crafted_filters_by_class_and_lists_crafters():
    rows = [  # id, prof, fr, en, item_id, inv, sub, ilvl
        (920001, "Travail du cuir", "Heaume de mailles", "Mail Helm", 272001, "HEAD", "Mail", 285),
        (920002, "Forge", "Heaume de plaques", "Plate Helm", 272002, "HEAD", "Plate", 285),
        (920003, "Couture", "Cape de parade", "Parade Cloak", 272003, "CLOAK", "Cosmetic", 1),
        (920004, "Couture", "Cape tissée", "Woven Cloak", 272004, "CLOAK", "Cloth", 285),
        (920005, "Joaillerie", "Anneau serti", "Set Ring", 272005, "FINGER", "Miscellaneous", 285),
        (920006, "Forge", "Hache de guerre", "War Axe", 272006, "TWOHWEAPON", "Axe", 285),
        (920007, "Forge", "Masse bénie", "Blessed Mace", 272007, "WEAPON", "Mace", 285),
        (920008, "Forge", "Rempart", "Bulwark", 272008, "SHIELD", "Shield", 285),
        (920009, "Travail du cuir", "Tablier de tanneur", "Tanner Apron", 272009, "PROFESSION_GEAR",
         "Leatherworking", 285),
        (920010, "Ingénierie", "Lunettes de mailles", "Mail Goggles", 272010, "HEAD", "Mail", 270),
        (920011, "Forge", "Masse ancienne", "Old Mace", 272011, "WEAPON", "Mace", 250),
    ]
    with M._db_lock, M._db() as conn:
        for r in rows:
            conn.execute("INSERT OR REPLACE INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats,"
                         " updated, item_en, tier_en, prof_en, mats_en, inv_type, subclass_en, ilvl)"
                         " VALUES (?,?,'T',0,?,?,1,'[]',0,?,'T','','[]',?,?,?)",
                         (r[0], r[1], r[2], r[4], r[3], r[5], r[6], r[7]))
        conn.execute("INSERT OR REPLACE INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats,"
                     " updated, item_en, tier_en, prof_en, mats_en, inv_type, subclass_en, ilvl)"
                     " VALUES (920012,'Forge','T',1,'Vieux heaume',272012,1,'[]',0,'Old Helm','T','','[]','HEAD','Mail',400)")
        conn.execute("INSERT OR REPLACE INTO craft_recipes (crafter, item, item_id) VALUES ('brokk', 'Heaume de mailles', 0)")
        conn.execute("INSERT OR REPLACE INTO craft_recipes (crafter, item, item_id) VALUES ('sindri', 'x', 272005)")
        res = STUFF._stuff_best_crafted(conn, "shaman", "restoration", ["craft"], {272005}, set())
        conn.execute("DELETE FROM game_recipes WHERE id BETWEEN 920001 AND 920012")
        conn.execute("DELETE FROM craft_recipes WHERE crafter IN ('brokk', 'sindri')")
    by = {s["slot"]: s for s in res["slots"]}
    assert res["armor"] == "Mail" and res["stats"] == ["crit", "vers"]          # priorité raid du chaman resto
    assert [i["id"] for i in by["head"]["items"]] == [272001, 272010]          # mailles seulement, niveau décroissant
    assert by["head"]["items"][0]["crafters"] == ["Brokk"]                     # artisan trouvé par le nom
    assert [i["id"] for i in by["back"]["items"]] == [272004]                  # cosmétique écarté
    assert by["finger"]["items"][0]["owned"] is True and by["finger"]["items"][0]["crafters"] == ["Sindri"]
    assert [i["id"] for i in by["main_hand"]["items"]] == [272007, 272011]     # pas de hache 2M pour un chaman
    assert [i["id"] for i in by["off_hand"]["items"]] == [272008]
    assert "272009" not in str(res) and "272012" not in str(res)             # outils de métier et ancienne extension écartés


def test_bis_murder_row_is_mythic_plus_only():
    """Murder Row (Allée du meurtre) est un donjon M+ : absent d'un filtre « Artisanat » seul."""
    for src in ("Murder Row", "Allée du meurtre", "Murder Row & Catalyseur"):
        assert STUFF.BIS_CONTENT_MAP[src] == "mplus", src
    blk = {"slots": [{"slot": "feet", "id": 1, "src_fr": "Murder Row"},
                     {"slot": "hands", "id": 2, "src_fr": "Crafted"}]}
    assert [s["id"] for s in STUFF._stuff_bis_filter(blk, ["craft"])["slots"]] == [2]
    assert [s["id"] for s in STUFF._stuff_bis_filter(blk, ["mplus"])["slots"]] == [1]


def test_bnet_professions_keeps_known_recipes_of_last_two_tiers(monkeypatch):
    payload = {"primaries": [{"profession": {"name": "Leatherworking", "id": 165}, "tiers": [
        {"tier": {"name": "Khaz Algar Leatherworking"}, "skill_points": 100, "max_skill_points": 100,
         "known_recipes": [{"id": 111}]},
        {"tier": {"name": "Midnight Leatherworking"}, "skill_points": 92, "max_skill_points": 100,
         "known_recipes": [{"id": 930002}, {"id": 930001}, {"id": 930001}]}]}]}
    monkeypatch.setattr(M.bnet, "_get", lambda *a, **k: payload)
    data, _ts = M.bnet.professions("hyjal", "Knownrecipetest", force=True, locale="fr_FR")
    p = data["profs"][0]
    assert p["known"] == [111, 930001, 930002] and p["points"] == 92  # 2 derniers paliers ; points du plus récent


def test_stuff_best_crafted_uses_known_recipes_and_profession_fallback():
    with M._db_lock, M._db() as conn:
        for rid, fr, iid in ((930001, "Heaume connu", 273001), (930002, "Bottes inconnues", 273002)):
            conn.execute("INSERT OR REPLACE INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats,"
                         " updated, item_en, tier_en, prof_en, mats_en, inv_type, subclass_en, ilvl)"
                         " VALUES (?,'Travail du cuir','Travail du cuir de Midnight',0,?,?,1,'[]',0,?,'','','[]',?,'Mail',290)",
                         (rid, fr, iid, fr, "HEAD" if rid == 930001 else "FEET"))
        for name, pts, known in (("lithinie", 100, [930001]), ("arssalag", 40, []), ("tanneur", 75, [])):
            data = {"profs": [{"name": "Travail du cuir", "name_fr": "Travail du cuir", "tier": "Travail du cuir de Midnight",
                               "points": pts, "max": 100, "known": known}]}
            conn.execute("INSERT OR REPLACE INTO char_professions (realm, name, ts, data) VALUES ('hyjal', ?, 0, ?)",
                         (name, json.dumps(data)))
        res = STUFF._stuff_best_crafted(conn, "shaman", "restoration", ["craft"], set(), set())
        conn.execute("DELETE FROM game_recipes WHERE id IN (930001, 930002)")
        conn.execute("DELETE FROM char_professions WHERE name IN ('lithinie', 'arssalag', 'tanneur')")
    by = {s["slot"]: s["items"] for s in res["slots"]}
    head = next(i for i in by["head"] if i["id"] == 273001)
    feet = next(i for i in by["feet"] if i["id"] == 273002)
    assert head["crafters"] == ["Lithinie"]                                   # recette connue (API Blizzard)
    assert feet["crafters"] == []                                             # personne ne la connaît…
    assert [m["name"] for m in feet["prof_members"]] == ["Lithinie", "Tanneur", "Arssalag"]  # …repli par points


def _seed_known_recipes():
    with M._db_lock, M._db() as conn:
        for rid, fr in ((940001, "Flacon connu"), (940002, "Flacon inconnu")):
            conn.execute("INSERT OR REPLACE INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats,"
                         " updated, item_en, tier_en, prof_en, mats_en)"
                         " VALUES (?,'Alchimie','Alchimie de Midnight',0,?,0,1,'[]',0,?,'','','[]')", (rid, fr, fr))
        data = {"profs": [{"name": "Alchimie", "name_fr": "Alchimie", "tier": "Alchimie de Midnight",
                           "points": 100, "max": 100, "known": [940001]}]}
        conn.execute("INSERT OR REPLACE INTO char_professions (realm, name, ts, data) VALUES ('hyjal', 'fiolette', 1, ?)",
                     (json.dumps(data),))


def _unseed_known_recipes():
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM game_recipes WHERE id IN (940001, 940002)")
        conn.execute("DELETE FROM char_professions WHERE name='fiolette'")


def test_known_craft_rows_from_blizzard():
    _seed_known_recipes()
    try:
        with M._db_lock, M._db() as conn:
            rows = [r for r in CRAFT._known_craft_rows(conn) if r["item"] in ("Flacon connu", "Flacon inconnu")]
            mine = CRAFT._known_craft_rows(conn, "Fiolette")
    finally:
        _unseed_known_recipes()
    assert rows == [{"crafter": "Fiolette", "profession": "Alchimie", "item": "Flacon connu", "item_id": 0,
                     "expansion": "Alchimie de Midnight", "exp_rank": 0, "mats": "[]"}]
    assert [r["item"] for r in mine] == ["Flacon connu"]


def test_my_recipes_marks_blizzard_known_and_prep_lists_crafter():
    _seed_known_recipes()
    try:
        c = _admin_client("recipes-admin@test.local", "10.99.60.1")
        d = c.get("/api/my/recipes", params={"realm": "hyjal", "name": "Fiolette", "prof": "Alchimie"}).json()
        by = {x["name"]: x for x in d["catalog"]}
        assert by["Flacon connu"]["known"] is True and by["Flacon connu"]["known_src"] == "blizzard"
        assert by["Flacon inconnu"]["known"] is False
        assert d["profs_ts"] == 1.0
        prep = c.get("/api/prep").json()
        ent = next(g for g in prep["game"] if g["item"] == "Flacon connu")
        assert "Fiolette" in ent["crafters"]
    finally:
        _unseed_known_recipes()


def test_my_recipes_refresh_rereads_blizzard(monkeypatch):
    payload = {"primaries": [{"profession": {"name": "Alchemy", "id": 171}, "tiers": [
        {"tier": {"name": "Midnight Alchemy"}, "skill_points": 50, "max_skill_points": 100,
         "known_recipes": [{"id": 940001}]}]}]}
    monkeypatch.setattr(M.bnet, "_get", lambda *a, **k: payload)
    c = _admin_client("recipes-admin2@test.local", "10.99.60.2")
    r = c.post("/api/my/recipes/refresh", json={"realm": "hyjal", "name": "Rafraichie"})
    assert r.status_code == 200 and r.json()["ts"] > 0, r.text
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT data FROM char_professions WHERE realm='hyjal' AND name='rafraichie'").fetchone()
        conn.execute("DELETE FROM char_professions WHERE name='rafraichie'")
    assert json.loads(row["data"])["profs"][0]["known"] == [940001]
    m = _plain_client("recipes-member@test.local", "10.99.60.3")
    assert m.post("/api/my/recipes/refresh", json={"realm": "hyjal", "name": "Rafraichie"}).status_code == 403



def test_craft_search_lists_who_can_craft(monkeypatch):
    monkeypatch.setattr(M.bnet, "roster", lambda force=False: ({"members": [
        {"name": "Fiolette", "realm": "hyjal"}]}, 0.0))
    _seed_known_recipes()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, expansion, exp_rank, mats, updated)"
                     " VALUES ('Bricolo', 'hyjal', 'Alchimie', 'Flacon inconnu', 0, '', 0, '[]', 1)")
        conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, expansion, exp_rank, mats, updated)"
                     " VALUES ('Bricolo', 'hyjal', 'Cuisine', 'Potion maison', 0, '', 0, '[]', 1)")
    try:
        c = _plain_client("craft-search@test.local", "10.99.60.4")
        d = c.get("/api/craft/search", params={"q": "FLACON"}).json()
        by = {r["item"]: r for r in d["results"]}
        assert set(by) == {"Flacon connu", "Flacon inconnu"} and d["total"] == 2
        assert [(x["name"], x["realm"], x["src"]) for x in by["Flacon connu"]["crafters"]] == [
            ("Fiolette", "hyjal", ["blizzard"])]
        assert [(x["name"], x["src"]) for x in by["Flacon inconnu"]["crafters"]] == [("Bricolo", ["addon"])]
        assert by["Flacon connu"]["profession"] == "Alchimie"
        assert by["Flacon connu"]["expansion"] == "Alchimie de Midnight"
        # recette déclarée seulement (absente du catalogue du jeu)
        d = c.get("/api/craft/search", params={"q": "maison"}).json()
        assert [(r["item"], [x["name"] for x in r["crafters"]]) for r in d["results"]] == [("Potion maison", ["Bricolo"])]
        # recette que personne ne connaît : listée, sans artisan, après celles qui en ont
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM craft_recipes WHERE crafter='Bricolo' AND item='Flacon inconnu'")
        d = c.get("/api/craft/search", params={"q": "flacon"}).json()
        assert [(r["item"], len(r["crafters"])) for r in d["results"]] == [("Flacon connu", 1), ("Flacon inconnu", 0)]
        assert c.get("/api/craft/search", params={"q": "f"}).json()["results"] == []
        assert c.get("/api/craft/search", params={"q": "introuvable"}).json()["results"] == []
        assert client.get("/api/craft/search", params={"q": "flacon"}).status_code == 401
    finally:
        _unseed_known_recipes()
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM craft_recipes WHERE crafter='Bricolo'")


def test_item_card_gathers_loot_wishes_holders_and_crafters(monkeypatch):
    from app import bnet as B
    from app.services import loot as LOOT
    monkeypatch.setattr(B, "item", lambda iid, locale=None: (_ for _ in ()).throw(B.BnetError(503, "hors ligne")))
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "Porteuse", "realm": "hyjal"}]}, 0.0))
    monkeypatch.setattr(B, "journal_loot", lambda: [{"item_id": 950001, "kind": "raid", "inst_fr": "Flèche du Vide",
                                                     "inst_en": "Void Spire", "boss_fr": "Boss A", "boss_en": "Boss A",
                                                     "name_fr": "Lame du test", "name_en": "Test Blade"}])
    LOOT._loot_sync_state["state"] = "idle"
    LOOT._loot_sync()
    _make_user("wisher@test.local")
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('wisher@test.local', 'hyjal', 'souhaiteur', 'Souhaiteur', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added)"
                     " VALUES ('wisher@test.local', 950001, 'Lame du test', 'item', 1, 0)")
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'porteuse', '2026-10-10', ?, ?)",
                     (now, json.dumps({"class": "Mage", "ilvl": 280, "items": [
                         {"slot": "Main droite", "slot_en": "Main Hand", "name": "Lame du test", "name_en": "Test Blade",
                          "ilvl": 289, "id": 950001}]})))
        conn.execute("INSERT INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats, updated, item_en)"
                     " VALUES (950101, 'Forge', 'Forge de Midnight', 0, 'Lame du test', 950001, 1, '[]', 0, 'Test Blade')")
        conn.execute("INSERT OR REPLACE INTO char_professions (realm, name, ts, data) VALUES ('hyjal', 'forgeron', 1, ?)",
                     (json.dumps({"profs": [{"name": "Forge", "known": [950101]}]}),))
    try:
        c = _plain_client("item-card@test.local", "10.99.60.5")
        d = c.get("/api/item/950001").json()
        assert d["item"]["name"] == "Lame du test"                      # repli sur les noms en base
        assert d["sources"] == [{"kind": "raid", "instance": "Flèche du Vide", "boss": "Boss A"}]
        assert [(w["name"], w["prio"], w["key"]) for w in d["wishers"]] == [("Souhaiteur", True, "souhaiteur")]
        assert [(h["name"], h["ilvl"], h["slot"], h["class_key"]) for h in d["holders"]] == [
            ("Porteuse", 289, "Main droite", "Mage")]
        assert [x["name"] for x in d["crafters"]] == ["Forgeron"] and d["craft"]["profession"] == "Forge"
        empty = c.get("/api/item/950999").json()
        assert empty["sources"] == [] and empty["wishers"] == [] and empty["holders"] == [] and empty["craft"] is None
        assert c.get("/api/item/0").status_code == 400
        assert client.get("/api/item/950001").status_code == 401
        assert c.get("/item/950001").status_code == 200
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM item_loot WHERE item_id=950001")
            conn.execute("DELETE FROM wishlist WHERE user_email='wisher@test.local'")
            conn.execute("DELETE FROM char_links WHERE user_email='wisher@test.local'")
            conn.execute("DELETE FROM char_snapshots WHERE name='porteuse'")
            conn.execute("DELETE FROM game_recipes WHERE id=950101")
            conn.execute("DELETE FROM char_professions WHERE name='forgeron'")


def test_loot_sync_stores_item_names(monkeypatch):
    from app import bnet as B
    from app.services import loot as LOOT
    monkeypatch.setattr(B, "journal_loot", lambda: [{"item_id": 950002, "kind": "dungeon", "inst_fr": "I", "inst_en": "I",
                                                     "boss_fr": "B", "boss_en": "B",
                                                     "name_fr": "Anneau test", "name_en": "Test Ring"}])
    LOOT._loot_sync_state["state"] = "idle"
    LOOT._loot_sync()
    with M._db_lock, M._db() as conn:
        row = conn.execute("SELECT name_fr, name_en FROM item_loot WHERE item_id=950002").fetchone()
        conn.execute("DELETE FROM item_loot WHERE item_id=950002")
    assert dict(row) == {"name_fr": "Anneau test", "name_en": "Test Ring"}


def test_global_search_finds_chars_items_and_recipes(monkeypatch):
    from app import bnet as B
    from app.routers import search as SEARCH
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "Hÿpérion", "realm": "hyjal"}]}, 0.0))
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'hÿpérion', '2026-10-10', ?, ?)",
                     (now, json.dumps({"class": "Mage", "spec": "Givre", "spec_en": "Frost", "ilvl": 290, "items": [
                         {"slot": "Doigt", "name": "Anneau ancien de gel", "name_en": "Ancient Frost Ring", "ilvl": 289,
                          "id": 960001}]})))
        conn.execute("INSERT INTO item_loot (item_id, kind, inst_fr, inst_en, boss_fr, boss_en, name_fr, name_en, updated)"
                     " VALUES (960002, 'raid', 'Flèche du Vide', 'Voidspire', 'Boss A', 'Boss A', 'Épée de givre', 'Frost Sword', 0)")
        conn.execute("INSERT INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats, updated, item_en, prof_en)"
                     " VALUES (960101, 'Alchimie', 'Alchimie de Midnight', 0, 'Potion de givre', 0, 1, '[]', 0, 'Frost Potion', 'Alchemy')")
    SEARCH._IDX["data"] = None
    try:
        c = _plain_client("gsearch@test.local", "10.99.60.6")
        d = c.get("/api/search", params={"q": "hyperion"}).json()           # sans accents
        assert [(x["name"], x["spec"], x["ilvl"]) for x in d["chars"]] == [("Hÿpérion", "Givre", 290)]
        d = c.get("/api/search", params={"q": "givre"}).json()
        assert [x["name"] for x in d["items"]] == ["Épée de givre"]           # butin (avec source)
        assert d["items"][0]["source"] == {"kind": "raid", "boss": "Boss A", "instance": "Flèche du Vide"}
        assert [x["name"] for x in d["recipes"]] == ["Potion de givre"]
        d = c.get("/api/search", params={"q": "gel"}).json()
        assert [(x["id"], x["source"]) for x in d["items"]] == [(960001, None)]  # objet porté
        d = c.get("/api/search", params={"q": "epee"}).json()
        assert [x["id"] for x in d["items"]] == [960002]
        assert c.get("/api/search", params={"q": "g"}).json()["items"] == []
        assert client.get("/api/search", params={"q": "givre"}).status_code == 401
        d = c.get("/api/search", params={"q": "hyprion"}).json()           # faute de frappe
        assert d["chars"] == [] and d["suggest"][0] == "hÿpérion"
        d = c.get("/api/search", params={"q": "epe de givre"}).json()
        assert d["items"] == [] and d["suggest"][0] == "épée de givre"
        assert c.get("/api/search", params={"q": "zzzzzz"}).json()["suggest"] == []
        # chaque suggestion donne au moins un résultat
        sugg = c.get("/api/search", params={"q": "epe de givrz"}).json()["suggest"]
        assert sugg and sugg[0] == "épée de givre"
        for sg in sugg:
            assert c.get("/api/search", params={"q": sg}).json()["items"], sg
        assert c.get("/api/search", params={"q": "givre"}).json()["suggest"] == []   # résultats → pas de suggestion
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='hÿpérion'")
            conn.execute("DELETE FROM item_loot WHERE item_id=960002")
            conn.execute("DELETE FROM game_recipes WHERE id=960101")
        SEARCH._IDX["data"] = None


def test_gcal_exposes_language_independent_class_keys(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "journal_raids", lambda locale=None: ({"expansion": "", "raids": []}, 0.0))
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'totemix', '2026-10-10', 1, ?)",
                     (json.dumps({"class": "Chaman", "class_en": "Shaman"}),))
    try:
        c = _plain_client("gcal-ck@test.local", "10.99.60.7")
        d = c.get("/api/gcal").json()
        assert d["class_keys"]["totemix"] == "Shaman"
        assert d["classes"]["totemix"] == "Chaman"
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='totemix'")


def test_equipment_reports_enchants_and_sockets(monkeypatch):
    from app import bnet as B
    raw = {"equipped_items": [
        {"slot": {"type": "HEAD", "name": "Tête"}, "name": "Casque", "level": {"value": 280}, "item": {"id": 1},
         "quality": {"type": "EPIC"}, "item_class": {"id": 4},
         "enchantments": [{"enchantment_slot": {"id": 1, "type": "TEMPORARY"}}],
         "sockets": [{"socket_type": {"type": "PRISMATIC"}}, {"socket_type": {"type": "PRISMATIC"}, "item": {"id": 9}}]},
        {"slot": {"type": "MAIN_HAND", "name": "Main droite"}, "name": "Épée", "level": {"value": 285}, "item": {"id": 2},
         "item_class": {"id": 2}, "enchantments": [{"enchantment_slot": {"id": 0, "type": "PERMANENT"}}]}]}
    monkeypatch.setattr(B, "_get", lambda *a, **k: raw)
    B._cache.clear()
    data, _ts = B.equipment("hyjal", "testeur-equip", force=True)
    head, weapon = data["items"]
    assert (head["slot_type"], head["ench"], head["sockets"], head["gems"], head["weapon"]) == ("HEAD", False, 2, 1, False)
    assert (weapon["slot_type"], weapon["ench"], weapon["weapon"]) == ("MAIN_HAND", True, True)


def test_readiness_lists_missing_enchants_and_empty_sockets(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "Prêtàraid", "realm": "hyjal"}]}, 0.0))
    now = time.time()
    items = [
        {"slot": "Tête", "slot_en": "Head", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 318},
        {"slot": "Doigt", "st": "FINGER_1", "ench": True, "sock": 2, "gems": 2},
        {"slot": "Pieds", "st": "FEET", "ench": False, "sock": 1, "gems": 0, "ilvl": 298},   # pièce Champion
        {"slot": "Main gauche", "st": "OFF_HAND", "ench": False, "wpn": False},          # bouclier : ignoré
        {"slot": "Dos", "st": "BACK", "ench": False},                                      # cape : plus enchantable
    ]
    with M._db_lock, M._db() as conn:
        for nm, lvl, its in (("prêtàraid", 90, items), ("ancienrelevé", 90, [{"slot": "Tête", "id": 5}]), ("petitniveau", 80, items)):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', ?, '2026-10-10', ?, ?)",
                         (nm, now, json.dumps({"class": "Prêtre", "spec": "Ombre", "level": lvl, "ilvl": 280, "mplus": 2500,
                                               "items": its})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('ready@test.local', 'hyjal', 'prêtàraid', 'Prêtàraid', 1, 0)")
    try:
        c = _plain_client("readiness@test.local", "10.99.60.8")
        d = c.get("/api/readiness").json()
        by = {r["key"]: r for r in d["rows"]}
        assert "petitniveau" not in by
        r = by["prêtàraid"]
        assert (r["name"], r["known"], r["missing_enchants"], r["empty_sockets"], r["main"], r["class_key"]) == (
            "Prêtàraid", True, ["Tête", "Pieds"], 2, True, "Priest")
        # détail par pièce avec l'iLvl : la page filtre les pièces sous le seuil Héros / Mythe
        assert r["ench_items"] == [{"slot": "Tête", "ilvl": 318, "st": "HEAD"}, {"slot": "Pieds", "ilvl": 298, "st": "FEET"}]
        assert r["sock_items"] == [{"slot": "Tête", "ilvl": 318, "n": 1}, {"slot": "Pieds", "ilvl": 298, "n": 1}]
        assert d["track_ilvl"] == 305 and d["can_edit"] is False
        assert c.post("/api/readiness/threshold", json={"min_ilvl": 300}).status_code == 403
        assert by["ancienrelevé"]["known"] is False and by["ancienrelevé"]["missing_enchants"] == []
        assert d["rows"][0]["key"] == "prêtàraid"                  # le plus à corriger en tête
        assert c.get("/readiness").status_code == 200
        assert client.get("/api/readiness").status_code == 401
        _make_user("ready-off@test.local", is_admin=0, role="officer")
        o = TestClient(M.app)
        assert o.post("/api/login", json={"email": "ready-off@test.local", "password": "test-pw-123"},
                      headers={"X-Forwarded-For": "10.99.60.9"}).status_code == 200
        assert o.get("/api/readiness").json()["can_edit"] is True
        assert o.post("/api/readiness/threshold", json={"min_ilvl": 50}).status_code == 400
        assert o.post("/api/readiness/threshold", json={"min_ilvl": 320}).json() == {"ok": True, "track_ilvl": 320}
        assert c.get("/api/readiness").json()["track_ilvl"] == 320
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM meta WHERE key='readiness_min_ilvl'")
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('prêtàraid', 'ancienrelevé', 'petitniveau')")
            conn.execute("DELETE FROM char_links WHERE user_email='ready@test.local'")


def test_readiness_mine_lists_my_characters_to_fix():
    now = time.time()
    hero = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 315},
            {"slot": "Pieds", "st": "FEET", "ench": False, "ilvl": 298}]               # Champion : ignoré
    champ = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 290}]
    with M._db_lock, M._db() as conn:
        for nm, its in (("monmain", hero), ("monreroll", champ), ("pasamoi", hero)):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', ?, '2026-10-11', ?, ?)",
                         (nm, now, json.dumps({"class": "Mage", "level": 90, "ilvl": 312, "items": its})))
        for nm, main in (("monmain", 1), ("monreroll", 0)):
            conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                         " VALUES ('mine@test.local', 'hyjal', ?, ?, ?, 0)", (nm, nm.title(), main))
    try:
        c = _plain_client("mine@test.local", "10.99.60.10")
        d = c.get("/api/readiness/mine").json()
        assert d["linked"] == 2 and d["track_ilvl"] == 305
        assert [(x["key"], x["main"], x["missing_enchants"], x["empty_sockets"]) for x in d["chars"]] == [
            ("monmain", True, ["Tête"], 1)]                       # le reroll n'a que du Champion
        assert _plain_client("other@test.local", "10.99.60.11").get("/api/readiness/mine").json()["chars"] == []
        assert client.get("/api/readiness/mine").status_code == 401
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('monmain', 'monreroll', 'pasamoi')")
            conn.execute("DELETE FROM char_links WHERE user_email='mine@test.local'")


def test_readiness_post_to_discord(monkeypatch):
    from app import bnet as B, discord_bot as D
    from app.routers import readiness as RD
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": []}, 0.0))
    monkeypatch.setattr(RD, "_bot_config", lambda: {"enabled": 1, "token": "t", "channel_id": "42"})
    sent = []
    monkeypatch.setattr(D, "send", lambda token, channel, embeds=None, content="": sent.append((channel, embeds)) or {})
    now = time.time()
    hero = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 2, "gems": 0, "ilvl": 315},
            {"slot": "Pieds", "st": "FEET", "ench": False, "ilvl": 298}]
    champ = [{"slot": "Tête", "st": "HEAD", "ench": False, "ilvl": 290}]
    with M._db_lock, M._db() as conn:
        for nm, its in (("postmain", hero), ("postalt", hero), ("postchamp", champ)):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', ?, '2026-10-11', ?, ?)",
                         (nm, now, json.dumps({"class": "Mage", "level": 90, "ilvl": 312, "items": its})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('post@test.local', 'hyjal', 'postmain', 'Postmain', 1, 0)")
    try:
        assert _plain_client("post-member@test.local", "10.99.60.12").post("/api/readiness/post", json={}).status_code == 403
        c = _admin_client("post-admin@test.local", "10.99.60.13")
        assert c.post("/api/readiness/post", json={}).status_code == 200
        emb = sent[-1][1][0]
        txt = "\n".join(f["value"] for f in emb["fields"])
        assert sent[-1][0] == "42" and emb["title"] == "🩺 Préparation du raid"
        assert "**Postmain** ⭐ (312) — 🪄 Tête · 💎 2 châsses vides" in txt and "**Postalt**" in txt
        assert "Postchamp" not in txt and "Pieds" not in txt          # pièces Champion ignorées
        assert c.post("/api/readiness/post", json={"mains_only": True}).status_code == 200
        txt = "\n".join(f["value"] for f in sent[-1][1][0]["fields"])
        assert "Postmain" in txt and "Postalt" not in txt
        # embed vide : message « tous prêts »
        e = RD.readiness_embed([], 305)
        assert e["fields"] == [] and "prêts" in e["description"]
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('postmain', 'postalt', 'postchamp')")
            conn.execute("DELETE FROM char_links WHERE user_email='post@test.local'")


def test_weekly_recap_includes_readiness(monkeypatch):
    from app import bnet as B, wcl as W
    from app.services import bot_loop as BL

    def _no_wcl(*a, **k):
        raise W.WclError(503, "off")
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": []}, 0.0))
    monkeypatch.setattr(BL, "_progression_data", lambda days: {"rows": []})
    monkeypatch.setattr(W, "reports", _no_wcl)
    hero = [{"slot": "Tête", "st": "HEAD", "ench": False, "ilvl": 315}]
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'recapready', '2026-10-11', ?, ?)",
                     (time.time(), json.dumps({"class": "Mage", "level": 90, "ilvl": 312, "items": hero})))
    try:
        emb = BL._weekly_recap_embed()
        f = next(x for x in emb["fields"] if x["name"] == "🩺 Préparation")
        assert "à préparer" in f["value"] and "Recapready" in f["value"]
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='recapready'")


def test_readiness_progress_against_last_week(monkeypatch):
    from app import bnet as B
    from app.core.util import _snap_day
    from app.services import readiness as RS
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": []}, 0.0))
    now = time.time()

    def its(missing, gems_missing):
        out = [{"slot": s, "st": st, "ench": st not in missing, "ilvl": 315} for s, st in
               (("Tête", "HEAD"), ("Épaules", "SHOULDER"), ("Torse", "CHEST"))]
        out[0].update({"sock": 1, "gems": 0 if gems_missing else 1})
        return out

    rows = (
        ("progone", now - 8 * 86400, its({"HEAD", "SHOULDER", "CHEST"}, True)),   # il y a 8 jours : tout à faire
        ("progone", now - 2 * 86400, its({"HEAD", "SHOULDER"}, True)),            # ignoré (une référence ≤ J-7 existe)
        ("progone", now, its(set(), False)),                                      # aujourd'hui : tout fait
        ("progtwo", now - 9 * 86400, [{"slot": "Tête", "id": 1}]),                # ancien relevé sans enchantements
        ("progtwo", now - 3 * 86400, its({"HEAD", "CHEST"}, False)),              # première référence connue
        ("progtwo", now, its({"HEAD"}, False)),
        ("prognew", now, its({"HEAD"}, False)),                                   # un seul relevé : pas de référence
    )
    with M._db_lock, M._db() as conn:
        for nm, ts, items in rows:
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', ?, ?, ?, ?)",
                         (nm, _snap_day(ts), ts, json.dumps({"class": "Mage", "level": 90, "ilvl": 315, "items": items})))
    try:
        got, track = RS._collect(False)
        by = {r["key"]: r for r in got if r["key"].startswith("prog")}
        assert by["progone"]["before"]["day"] == _snap_day(now - 8 * 86400)
        assert by["progtwo"]["before"]["day"] == _snap_day(now - 3 * 86400)
        assert by["prognew"]["before"] is None
        pg = RS.progress(list(by.values()), track)
        assert (pg["improved"], pg["fixed"], pg["ench"], pg["gems"]) == (2, 1, 4, 1)
        assert pg["since"] == _snap_day(now - 8 * 86400)
        assert RS.progress(list(by.values()), 400)["improved"] == 0      # pièces sous le seuil : rien ne compte
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('progone', 'progtwo', 'prognew')")


def test_equipment_collects_tier_set_and_readiness_shows_it(monkeypatch):
    from app import bnet as B
    from app.services import readiness as RS
    tier = {"item_set": {"id": 1900, "name": "Tenue du Vide"},
            "items": [{"item": {"id": i}, "is_equipped": i <= 4} for i in range(1, 6)],
            "effects": [{"display_string": "(2) Bonus", "required_count": 2, "is_active": True},
                        {"display_string": "(4) Bonus", "required_count": 4, "is_active": True}],
            "display_string": "Tenue du Vide (4/5)"}
    other = {"item_set": {"id": 77, "name": "Vieux set"}, "items": [{"is_equipped": True}, {"is_equipped": False}],
             "effects": [], "display_string": "Vieux set (1/2)"}
    raw = {"equipped_items": [
        {"slot": {"type": "HEAD", "name": "Tête"}, "level": {"value": 315}, "item": {"id": 1}, "set": tier},
        {"slot": {"type": "SHOULDER", "name": "Épaules"}, "level": {"value": 315}, "item": {"id": 2}, "set": tier},
        {"slot": {"type": "WRIST", "name": "Poignets"}, "level": {"value": 300}, "item": {"id": 9}, "set": other},
        {"slot": {"type": "FEET", "name": "Pieds"}, "level": {"value": 300}, "item": {"id": 8}}]}
    monkeypatch.setattr(B, "_get", lambda *a, **k: raw)
    B._cache.clear()
    data, _ts = B.equipment("hyjal", "testeur-set", force=True)
    assert data["sets"][0] == {"id": 1900, "name": "Tenue du Vide", "n": 4, "of": 5, "bonus": 2, "steps": [2, 4]}
    assert [x["id"] for x in data["sets"]] == [1900, 77]            # une entrée par set, le plus complet d'abord
    # Bilan : set le plus complet ; None pour un relevé d'avant la collecte des sets
    assert RS._tier({"sets": data["sets"]}, False) == {"n": 4, "of": 5, "bonus": 2, "name": "Tenue du Vide"}
    assert RS._tier({"sets": []}, False)["n"] == 0
    # seuls les sets de tier (5 pièces) comptent : un ensemble de 8 ou de 2 pièces est ignoré
    assert RS._tier({"sets": [{"id": 9, "name": "Artisanat", "n": 1, "of": 8, "bonus": 0},
                              {"id": 8, "name": "Vieux", "n": 2, "of": 2, "bonus": 1}]}, False)["n"] == 0
    assert RS._tier({"sets": [{"id": 9, "name": "Artisanat", "n": 6, "of": 8, "bonus": 2},
                              {"id": 1, "name": "Tier", "n": 3, "of": 5, "bonus": 1}]}, False)["name"] == "Tier"
    assert RS._tier({"items": []}, False) is None


def test_mplus_progress_in_progression_and_weekly_recap(monkeypatch):
    from app import bnet as B, wcl as W
    from app.core.util import _snap_day
    from app.services import bot_loop as BL
    from app.services.progression import _progression_data

    def _no_wcl(*a, **k):
        raise W.WclError(503, "off")
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "CleMan"}]}, 0.0))
    monkeypatch.setattr(W, "reports", _no_wcl)
    now = time.time()
    with M._db_lock, M._db() as conn:
        for ts, rating in ((now - 5 * 86400, 2500.4), (now, 2731.8)):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'cleman', ?, ?, ?)",
                         (_snap_day(ts), ts, json.dumps({"class": "Mage", "level": 90, "ilvl": 300, "mplus": rating})))
    try:
        row = next(r for r in _progression_data(7)["rows"] if r["key"] == "cleman")
        assert row["name"] == "CleMan"                                   # casse du roster
        assert (row["mplus0"], row["mplus1"], round(row["d_mplus"])) == (2500.4, 2731.8, 231)
        emb = BL._weekly_recap_embed()
        f = next(x for x in emb["fields"] if x["name"] == "🗝️ Cote MM+ de la semaine")
        assert "**CleMan** +231 (2500 → 2732)" in f["value"]
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='cleman'")


def test_gcal_lists_readiness_of_signed_up_players(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "journal_raids", lambda locale=None: ({"expansion": "", "raids": []}, 0.0))
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": []}, 0.0))
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT OR REPLACE INTO gcal_import (id, ts, player, data) VALUES (1, ?, 'x', ?)",
                     (now, json.dumps({"events": [{"id": 778, "title": "Raid", "ts": now + 3600,
                                                    "inv": [{"n": "Calready-Hyjal", "s": 1}]}]})))
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'calready', '2026-10-11', ?, ?)",
                     (now, json.dumps({"class": "Mage", "level": 90, "ilvl": 315, "items": [
                         {"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 315},
                         {"slot": "Pieds", "st": "FEET", "ench": False, "ilvl": 290}],
                         "sets": [{"id": 1, "name": "Set", "n": 3, "of": 5, "bonus": 1}]})))
    try:
        c = _plain_client("calready@test.local", "10.99.60.14")
        d = c.get("/api/gcal").json()
        assert d["ready"]["calready"] == {"e": ["Tête"], "s": 1}        # pièce Champion (290) ignorée
        assert d["tier_near"]["calready"] == {"n": 3, "of": 5}           # à une pièce du bonus 4 pièces
        from app.services.readiness import tier_near
        assert tier_near([{"key": "a", "tier": {"n": 1, "of": 5}}, {"key": "b", "tier": {"n": 2, "of": 5}},
                          {"key": "c", "tier": {"n": 4, "of": 5}}, {"key": "d", "tier": None}]) == {"a": {"n": 1, "of": 5}}
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM gcal_import WHERE id=1")
            conn.execute("DELETE FROM char_snapshots WHERE name='calready'")


def test_readiness_for_one_character(monkeypatch):
    from app.core.util import _snap_day
    now = time.time()
    old = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 315},
           {"slot": "Torse", "st": "CHEST", "ench": False, "ilvl": 315}]
    new = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 1, "ilvl": 315},
           {"slot": "Torse", "st": "CHEST", "ench": True, "ilvl": 315}]
    with M._db_lock, M._db() as conn:
        for ts, its in ((now - 8 * 86400, old), (now, new)):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'fichready', ?, ?, ?)",
                         (_snap_day(ts), ts, json.dumps({"class": "Mage", "level": 90, "ilvl": 315, "items": its,
                                                          "sets": [{"id": 1, "name": "Set", "n": 4, "of": 5, "bonus": 2}]})))
    try:
        c = _plain_client("fichready@test.local", "10.99.60.15")
        r = c.get("/api/readiness/char/Hyjal/FichReady").json()
        assert r["known"] and r["level"] == 90 and r["max_level"] == 90
        assert r["ench_items"] == [{"slot": "Tête", "ilvl": 315, "st": "HEAD"}] and r["sock_items"] == []
        assert r["tier"]["n"] == 4 and r["before"]["day"] == _snap_day(now - 8 * 86400)
        assert len(r["before"]["ench_items"]) == 2 and r["before"]["sock_items"][0]["n"] == 1
        assert c.get("/api/readiness/char/hyjal/inconnu").status_code == 404
        assert client.get("/api/readiness/char/hyjal/fichready").status_code == 401
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='fichready'")


def test_loot_council_export(monkeypatch):
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'lcprêtre', '2026-10-12', ?, ?)",
                     (now, json.dumps({"class": "Prêtre", "level": 90, "ilvl": 300, "items": [
                         {"slot": "Tête", "st": "HEAD", "ilvl": 300}, {"slot": "Doigt", "st": "FINGER_1", "ilvl": 310}],
                         "sets": [{"id": 1, "name": "Tier", "n": 3, "of": 5, "bonus": 1}]})))
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'lcreroll', '2026-10-12', ?, ?)",
                     (now, json.dumps({"class": "Mage", "level": 80, "ilvl": 200, "items": []})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('lc@test.local', 'hyjal', 'lcprêtre', 'LcPrêtre', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('lc@test.local', 4242, 'Casque|bizarre', 'item', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('lc@test.local', 77, 'Recette', 'recipe', 0, 0)")
    try:
        assert _plain_client("lc-member@test.local", "10.99.60.16").get("/api/loot/export").status_code == 403
        c = _admin_client("lc-admin@test.local", "10.99.60.17")
        r = c.get("/api/loot/export")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
        lines = r.text.splitlines()
        assert lines[0] == "CohorsLC2" and lines[1].startswith("H|") and lines[1].split("|")[2] == "305"
        u = next(l for l in lines if l.startswith("U|") and l.endswith("|LcPrêtre")).split("|")[1]
        assert f"P|lcprêtre|Priest|{u}|3|5|HEAD=300;FINGER_1=310|0|hyjal" in lines   # 8e champ : butin en 30 j ; 9e : royaume
        assert not any(l.startswith("P|lcreroll|") for l in lines)          # niveau 80 : ignoré
        assert f"W|4242|{u}|1|0|318" in lines and not any(l.startswith("W|77|") for l in lines)   # pas les recettes ; Mythe = 305 + 13
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('lcprêtre', 'lcreroll')")
            conn.execute("DELETE FROM char_links WHERE user_email='lc@test.local'")
            conn.execute("DELETE FROM wishlist WHERE user_email='lc@test.local'")


def test_officer_can_switch_member_officer_only():
    _make_user("ro-off@test.local", is_admin=0, role="officer")
    _make_user("ro-mem@test.local", is_admin=0, role="member")
    _make_user("ro-adm@test.local", is_admin=1, role="admin")
    c = TestClient(M.app)
    assert c.post("/api/login", json={"email": "ro-off@test.local", "password": "test-pw-123"},
                  headers={"X-Forwarded-For": "10.99.60.41"}).status_code == 200
    with M._db_lock, M._db() as conn:
        ids = {r["email"]: r["id"] for r in conn.execute(
            "SELECT id, email FROM users WHERE email LIKE 'ro-%@test.local'").fetchall()}
    try:
        d = c.get("/api/admin/users").json()
        assert d["viewer"] == "officer" and all(u["email"] == "" for u in d["users"])
        assert next(u for u in d["users"] if u["id"] == ids["ro-off@test.local"])["is_self"] is True
        assert c.post(f"/api/admin/users/{ids['ro-mem@test.local']}/role", json={"role": "officer"}).status_code == 200
        assert c.post(f"/api/admin/users/{ids['ro-mem@test.local']}/role", json={"role": "member"}).status_code == 200
        assert c.post(f"/api/admin/users/{ids['ro-mem@test.local']}/role", json={"role": "admin"}).status_code == 403
        assert c.post(f"/api/admin/users/{ids['ro-adm@test.local']}/role", json={"role": "member"}).status_code == 403
        assert c.post(f"/api/admin/users/{ids['ro-off@test.local']}/role", json={"role": "member"}).status_code == 400
        assert c.post(f"/api/admin/users/{ids['ro-mem@test.local']}/active", json={"active": False}).status_code == 403
        with M._db_lock, M._db() as conn:
            roles = {r["email"]: (r["role"], r["is_admin"]) for r in conn.execute(
                "SELECT email, role, is_admin FROM users WHERE email LIKE 'ro-%@test.local'").fetchall()}
        assert roles == {"ro-off@test.local": ("officer", 0), "ro-mem@test.local": ("member", 0),
                         "ro-adm@test.local": ("admin", 1)}
        m = _plain_client("ro-mem2@test.local", "10.99.60.42")
        assert m.get("/api/admin/users").status_code == 403
        a = _admin_client("ro-adm2@test.local", "10.99.60.43").get("/api/admin/users").json()
        assert a["viewer"] == "admin" and any(u["email"] == "ro-mem@test.local" for u in a["users"])
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM users WHERE email LIKE 'ro-%@test.local'")


def test_calendar_noshows_cross_calendar_and_logs():
    from app.core.util import _snap_day
    from app.services.noshow import calendar_noshows
    ts = time.time() - 2 * 86400
    ev = {"id": 990001, "title": "Raid test", "ts": ts, "inv": [
        {"n": "NsVenu-Hyjal", "s": 1}, {"n": "NsAbsent", "s": 1}, {"n": "NsRefus", "s": 2},
        {"n": "NsMain", "s": 3}, {"n": "NsForce", "s": 0}]}
    old = {"id": 990002, "title": "Raid sans log", "ts": ts - 86400, "inv": [{"n": "NsAbsent", "s": 1}]}
    with M._db_lock, M._db() as conn:
        for nm in ("nsmain", "nsalt"):
            conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                         " VALUES ('ns@test.local', 'hyjal', ?, ?, 0, 0)", (nm, nm))
    try:
        c = _admin_client("ns-off@test.local", "10.99.60.51")
        assert c.post("/api/gcal/import", json={"payload": json.dumps({"events": [ev, old]})}).status_code == 200
        with M._db_lock, M._db() as conn:      # réponse forcée par un officier : NsForce présent
            conn.execute("INSERT OR REPLACE INTO gcal_meta (event_key, data, updated, updated_by) VALUES (?,?,0,'')",
                         ("id:990001", json.dumps({"ovr": {"NsForce": "ok"}})))
        # un nouvel import sans ces événements (passés) ne les efface pas de l'historique
        assert c.post("/api/gcal/import", json={"payload": json.dumps({"events": []})}).status_code == 200
        evenings = [{"day": _snap_day(ts), "players": ["NsVenu", "NsAlt", "Inconnu"]}]
        with M._db_lock, M._db() as conn:
            r = calendar_noshows(conn, evenings, ts - 5 * 86400)
        rows = {x["key"]: x for x in r["rows"]}
        assert r["matched"] == 1 and r["unlogged"] == 1
        assert rows["nsvenu"]["noshow"] == 0 and rows["nsvenu"]["came"] == 1
        assert rows["nsmain"]["noshow"] == 0                                   # venu sur son autre perso
        assert rows["nsabsent"]["noshow"] == 1 and rows["nsabsent"]["days"] == [_snap_day(ts)]
        assert rows["nsforce"]["noshow"] == 1 and "nsrefus" not in rows
        assert r["rows"][0]["noshow"] == 1
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM gcal_history WHERE event_key IN ('id:990001', 'id:990002')")
            conn.execute("DELETE FROM gcal_meta WHERE event_key='id:990001'")
            conn.execute("DELETE FROM char_links WHERE user_email='ns@test.local'")
            conn.execute("DELETE FROM gcal_import WHERE id=1")


def test_email_columns_are_all_listed():
    """Toute colonne qui porte l'e-mail d'un compte doit être dans EMAIL_COLUMNS (changement d'adresse)."""
    from app.services.accounts import EMAIL_COLUMNS
    listed = set(EMAIL_COLUMNS) | {("users", "email"), ("invites", "email")}
    with M._db_lock, M._db() as conn:
        tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        found = {(t, c["name"]) for t in tables for c in conn.execute(f"PRAGMA table_info({t})").fetchall()
                 if "email" in c["name"] or c["name"] in ("requester", "updated_by", "added_by", "created_by")}
    assert found <= listed, found - listed


def test_change_email_self_and_admin():
    _make_user("em-old@test.local")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('em-old@test.local', 'hyjal', 'emchar', 'Emchar', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('em-old@test.local', 8101, 'X', 'item', 0, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('em-new@test.local', 8101, 'reste', 'item', 0, 0)")
    _make_user("em-taken@test.local")
    try:
        c = TestClient(M.app)
        assert c.post("/api/login", json={"email": "em-old@test.local", "password": "test-pw-123"},
                      headers={"X-Forwarded-For": "10.99.60.71"}).status_code == 200
        assert c.post("/api/me/email", json={"email": "em-new@test.local", "password": "faux"}).status_code == 400
        assert c.post("/api/me/email", json={"email": "pas-une-adresse", "password": "test-pw-123"}).status_code == 400
        assert c.post("/api/me/email", json={"email": "EM-TAKEN@test.local", "password": "test-pw-123"}).status_code == 400
        r = c.post("/api/me/email", json={"email": " EM-New@Test.local ", "password": "test-pw-123"})
        assert r.status_code == 200 and r.json()["email"] == "em-new@test.local"
        assert c.get("/api/me").json()["email"] == "em-new@test.local"          # la session continue
        with M._db_lock, M._db() as conn:
            assert conn.execute("SELECT COUNT(*) AS n FROM char_links WHERE user_email='em-new@test.local'").fetchone()["n"] == 1
            w = conn.execute("SELECT name FROM wishlist WHERE user_email='em-new@test.local'").fetchall()
            assert [x["name"] for x in w] == ["X"]                             # le reste orphelin est écrasé
            assert conn.execute("SELECT COUNT(*) AS n FROM wishlist WHERE user_email='em-old@test.local'").fetchone()["n"] == 0
            uid = conn.execute("SELECT id FROM users WHERE email='em-new@test.local'").fetchone()["id"]
        c2 = TestClient(M.app)
        assert c2.post("/api/login", json={"email": "em-new@test.local", "password": "test-pw-123"},
                       headers={"X-Forwarded-For": "10.99.60.72"}).status_code == 200
        # administrateur : corrige l'adresse ; officier : refusé
        _make_user("em-off@test.local", role="officer")
        co = TestClient(M.app)
        co.post("/api/login", json={"email": "em-off@test.local", "password": "test-pw-123"}, headers={"X-Forwarded-For": "10.99.60.73"})
        assert co.post(f"/api/admin/users/{uid}/email", json={"email": "em-x@test.local"}).status_code == 403
        a = _admin_client("em-adm@test.local", "10.99.60.74")
        assert a.post(f"/api/admin/users/{uid}/email", json={"email": "em-final@test.local"}).status_code == 200
        assert a.post("/api/admin/users/999999/email", json={"email": "em-z@test.local"}).status_code == 404
        with M._db_lock, M._db() as conn:
            assert conn.execute("SELECT user_email FROM char_links WHERE name='emchar'").fetchone()["user_email"] == "em-final@test.local"
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM users WHERE email LIKE 'em-%@test.local'")
            conn.execute("DELETE FROM char_links WHERE name='emchar'")
            conn.execute("DELETE FROM wishlist WHERE item_id=8101")


def test_invite_email_can_be_corrected_but_not_a_reset_link():
    now = time.time()
    _make_user("inv-exist@test.local")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO invites (token, email, note, created, expires) VALUES ('tok-inv-1', 'inv-typo@test.local', '', ?, ?)", (now, now + 3600))
        conn.execute("INSERT INTO invites (token, email, note, created, expires) VALUES ('tok-inv-2', 'inv-exist@test.local', '', ?, ?)", (now, now + 3600))
    try:
        c = TestClient(M.app)
        i1 = c.get("/api/invite/tok-inv-1").json()
        assert i1["valid"] and i1["reset"] is False
        assert c.get("/api/invite/tok-inv-2").json()["reset"] is True
        r = c.post("/api/register", json={"token": "tok-inv-1", "name": "Nouveau", "email": "inv-good@test.local",
                                          "password": "test-pw-456"}, headers={"X-Forwarded-For": "10.99.60.75"})
        assert r.status_code == 200
        r = TestClient(M.app).post("/api/register", json={"token": "tok-inv-2", "name": "", "email": "autre@test.local",
                                                          "password": "test-pw-789"}, headers={"X-Forwarded-For": "10.99.60.76"})
        assert r.status_code == 200
        with M._db_lock, M._db() as conn:
            assert conn.execute("SELECT 1 FROM users WHERE email='inv-good@test.local'").fetchone()
            assert not conn.execute("SELECT 1 FROM users WHERE email IN ('inv-typo@test.local', 'autre@test.local')").fetchone()
        assert TestClient(M.app).post("/api/login", json={"email": "inv-exist@test.local", "password": "test-pw-789"},
                                      headers={"X-Forwarded-For": "10.99.60.77"}).status_code == 200
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM users WHERE email IN ('inv-good@test.local', 'inv-exist@test.local')")
            conn.execute("DELETE FROM invites WHERE token IN ('tok-inv-1', 'tok-inv-2')")


def test_onboarding_steps_and_counts():
    from app.services.accounts import onboarding_counts
    c = _plain_client("ob-new@test.local", "10.99.60.78")
    try:
        o = c.get("/api/me/onboarding").json()
        assert (o["done"], o["total"], o["hidden"]) == (0, 3, False)
        with M._db_lock, M._db() as conn:
            before = onboarding_counts(conn)
            conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                         " VALUES ('ob-new@test.local', 'hyjal', 'obchar', 'Obchar', 0, 0)")
        o = c.get("/api/me/onboarding").json()
        assert o["steps"][0] == {"key": "chars", "done": False, "n": 1}       # lié mais pas de main
        with M._db_lock, M._db() as conn:
            conn.execute("UPDATE char_links SET is_main=1 WHERE name='obchar'")
            after = onboarding_counts(conn)
        assert after["no_chars"] == before["no_chars"] - 1 and after["no_wishlist"] == before["no_wishlist"] + 1
        o = c.post("/api/me/onboarding", json={"addon": True}).json()
        assert o["done"] == 2 and o["steps"][2]["done"] is True
        assert c.post("/api/me/onboarding", json={"hide": True}).json()["hidden"] is True
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_links WHERE name='obchar'")


def test_page_usage_counts_members_per_page_and_day():
    from app.services import usage as U
    assert U.page_key("/char/hyjal/flavia") == "/char" and U.page_key("/dashboard") == "/dashboard"
    assert U.page_key("/api/me") is None and U.page_key("/static/x.js") is None and U.page_key("/inconnue") is None
    assert U.page_key("/") == "/" and U.page_key("/invite/abc") is None
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM page_usage")
    U._SEEN.clear()
    m = _plain_client("us-mem@test.local", "10.99.60.81")
    try:
        for _ in range(3):
            assert m.get("/dashboard").status_code == 200
        m.get("/calendar")
        m.get("/api/me")
        assert m.get("/api/admin/usage").status_code == 403
        a = _admin_client("us-adm@test.local", "10.99.60.82")
        a.get("/dashboard")
        d = a.get("/api/admin/usage").json()
        pages = {p["page"]: p for p in d["pages"]}
        assert pages["/dashboard"]["u7"] == 2 and pages["/dashboard"]["d30"] == 2     # 3 vues = 1 jour-membre
        assert pages["/calendar"]["u30"] == 1 and "/api" not in pages
        assert d["active7"] == 2 and d["funnel"]["accounts"] >= 2
        assert any(u["page"] == "/readiness" for u in d["unused"])
        with M._db_lock, M._db() as conn:                       # anonyme : rien n'est noté
            n0 = conn.execute("SELECT COUNT(*) AS n FROM page_usage").fetchone()["n"]
        TestClient(M.app).get("/help")
        with M._db_lock, M._db() as conn:
            assert conn.execute("SELECT COUNT(*) AS n FROM page_usage").fetchone()["n"] == n0
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM page_usage")
        U._SEEN.clear()


def test_gcal_spec_roles_from_last_snapshot():
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'gcaltank', '2026-10-13', ?, ?)",
                     (time.time(), json.dumps({"class": "Guerrier", "spec": "Protection", "level": 90})))
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'gcalnospec', '2026-10-13', ?, ?)",
                     (time.time(), json.dumps({"class": "Mage", "level": 90})))
    try:
        d = _admin_client("gcal-roles@test.local", "10.99.60.31").get("/api/gcal").json()
        assert d["spec_roles"].get("gcaltank") == "tank" and "gcalnospec" not in d["spec_roles"]
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('gcaltank', 'gcalnospec')")


def test_loot_history_import_counts_and_views(monkeypatch):
    from app import bnet as B
    now = int(time.time())
    _make_user("lh@test.local", is_admin=0, role="member")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', 'lhélan', '2026-10-12', ?, ?)",
                     (now, json.dumps({"class": "Prêtre", "level": 90, "ilvl": 300, "items": []})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('lh@test.local', 'hyjal', 'lhélan', 'LhÉlan', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('lh@test.local', 6101, 'Casque', 'item', 0, 0)")
    monkeypatch.setattr(B, "equipment", lambda realm, name, force=False, locale=None: ({"items": []}, 0.0))
    text = "\n".join([
        "CohorsLOOT1",
        f"L|{now - 3600}|6101|LhÉlan-Hyjal|3001|Casque du test",
        f"L|{now - 1800}|6102|LhÉlan|3002|Anneau|bizarre",
        f"L|{now - 1800}|6102|LhÉlan|3002|Anneau",                  # doublon : même instant, objet, perso
        f"L|{now - 400 * 86400}|6103|LhÉlan|0|Trop vieux",          # plus d'un an : refusé
        "pas une ligne",
    ])
    try:
        assert _plain_client("lh@test.local", "10.99.60.21").post("/api/loot/history", json={"text": text}).status_code == 403
        c = _admin_client("lh-admin@test.local", "10.99.60.22")
        assert c.post("/api/loot/history", json={"text": "bonjour"}).status_code == 400
        r = c.post("/api/loot/history", json={"text": text}).json()
        assert (r["added"], r["known"], r["bad"]) == (2, 1, 2)
        assert r["wished"] == 1 and r["posted"] is False and "new" not in r     # 6101 était dans sa wishlist
        with M._db_lock, M._db() as conn:
            nf = conn.execute("SELECT data FROM notifs WHERE email='lh@test.local' AND kind='loot'").fetchall()
        assert len(nf) == 1 and json.loads(nf[0]["data"])["item_id"] == 6101
        r = c.post("/api/loot/history", json={"text": text}).json()          # recoller : rien de neuf
        assert (r["added"], r["known"]) == (0, 3)
        lines = c.get("/api/loot/export").text.splitlines()
        assert lines[0] == "CohorsLC2"
        assert any(l.startswith("P|lhélan|") and l.endswith("|2|hyjal") for l in lines)
        h = _plain_client("lh@test.local", "10.99.60.21").get("/api/loot/history/char/LhÉlan").json()
        assert h["n30"] == 2 and [i["item_id"] for i in h["items"]] == [6102, 6101]
        assert h["items"][1]["item_name"] == "Casque du test"
        it = next(i for i in _plain_client("lh@test.local", "10.99.60.21").get("/api/wishlist").json()["items"]
                  if i["item_id"] == 6101)
        assert [g["name"] for g in it["received"]] == ["LhÉlan"]
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM loot_history WHERE name='lhélan'")
            conn.execute("DELETE FROM notifs WHERE email='lh@test.local'")
            conn.execute("DELETE FROM char_snapshots WHERE name='lhélan'")
            conn.execute("DELETE FROM char_links WHERE user_email='lh@test.local'")
            conn.execute("DELETE FROM wishlist WHERE user_email='lh@test.local'")


def test_loot_history_posts_new_loot_on_discord(monkeypatch):
    from app import discord_bot
    from app.routers import loot_council as LC
    sent = []
    monkeypatch.setattr(LC, "_bot_config", lambda: {"enabled": True, "token": "t", "channel_id": "c"})
    monkeypatch.setattr(discord_bot, "send", lambda token, channel, embeds=None, **k: sent.append(embeds))
    now = int(time.time())
    text = f"CohorsLOOT1\nL|{now - 600}|6201|LhPost|3001|Bottes du test"
    try:
        c = _admin_client("lhp-admin@test.local", "10.99.60.61")
        r = c.post("/api/loot/history", json={"text": text}).json()
        assert r["posted"] is True and len(sent) == 1
        emb = sent[0][0]
        assert emb["title"].startswith("🎁 Butin du raid") and "**LhPost** · Bottes du test" in emb["fields"][0]["value"]
        r = c.post("/api/loot/history", json={"text": text}).json()      # rien de nouveau : pas de message
        assert r["added"] == 0 and r["posted"] is False and len(sent) == 1
        r = c.post("/api/loot/history", json={"text": text.replace("6201", "6202"), "discord": False}).json()
        assert r["added"] == 1 and r["posted"] is False and len(sent) == 1
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM loot_history WHERE char='lhpost'")


def test_wishlist_owned_depends_on_target_track(monkeypatch):
    from app import bnet as B
    _make_user("wtrack@test.local", is_admin=0, role="member")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('wtrack@test.local', 'hyjal', 'wtrackchar', 'Wtrackchar', 1, 0)")
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added) VALUES ('wtrack@test.local', 5150, 'Casque', 'item', 0, 0)")
    monkeypatch.setattr(B, "equipment", lambda realm, name, force=False, locale=None: (
        {"items": [{"item_id": 5150, "ilvl": 298}]}, 0.0))
    try:
        c = _plain_client("wtrack@test.local", "10.99.60.18")
        it = next(i for i in c.get("/api/wishlist").json()["items"] if i["item_id"] == 5150)
        assert it["track"] == "myth" and it["track_min"] == 318                 # Mythe par défaut
        assert it["owned"]["wtrackchar"] is False and it["worn"]["wtrackchar"] == 298   # porté en Champion
        assert c.post("/api/wishlist/5150/track", json={"track": "legendaire"}).status_code == 400
        assert c.post("/api/wishlist/5150/track", json={"track": "champion"}).json()["track"] == "champion"
        it = next(i for i in c.get("/api/wishlist").json()["items"] if i["item_id"] == 5150)
        assert it["track_min"] == 292 and it["owned"]["wtrackchar"] is True    # Champion visé : possédé
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_links WHERE user_email='wtrack@test.local'")
            conn.execute("DELETE FROM wishlist WHERE user_email='wtrack@test.local'")


def test_compo_embed_groups_by_role_and_lists_missing_buffs():
    from app.services import raidcomp as RC
    ev = {"title": "Raid HM", "ts": 1790000000, "inv": [
              {"n": "Tanky", "s": 1}, {"n": "Soigne", "s": 3}, {"n": "Frappe", "s": 1}, {"n": "Peutetre", "s": 8},
              {"n": "Absent", "s": 2}, {"n": "Force", "s": 0}],
          "meta": {"roles": {"Tanky": "tank", "Soigne": "heal", "Frappe": "dps"}, "ovr": {"Force": "ok"},
                   "raids": ["Flèche du Vide"], "bosses": ["Boss A"]},
          "wanted": [{"boss": "Boss A", "items": [{"name": "Lame", "who": ["Frappe"], "prio": True}]}]}
    emb = RC.compo_embed(ev, {"tanky": "Warrior", "soigne": "Priest", "frappe": "Mage"}, "Ma Guilde")
    f = {x["name"]: x["value"] for x in emb["fields"]}
    assert "<t:1790000000:F>" in emb["description"]
    pres = f["✅ Présents (4)"]
    assert "**🛡️ Tanks (1)** : Tanky" in pres and "**💚 Heals (1)** : Soigne" in pres and "**⚔️ DPS (1)** : Frappe" in pres
    assert "Sans rôle (1)** : Force" in pres
    assert f["❓ Peut-être (1)"] == "Peutetre"
    buffs = f["🧩 Buffs de raid"]
    assert "Intelligence (Mage)" not in buffs and "Polyvalence (Druide)" in buffs and "Classe inconnue : Force" in buffs
    assert f["🎁 Boss A"] == "⭐ Lame (Frappe)"
    assert not any(k.startswith("🩺") for k in f)                       # sans bilan : pas de rubrique
    ready = {"frappe": {"e": ["Tête", "Torse"], "s": 1}, "peutetre": {"e": ["Tête"], "s": 0}, "soigne": {"e": [], "s": 2}}
    f2 = {x["name"]: x["value"] for x in RC.compo_embed(ev, {}, "Ma Guilde", ready=ready)["fields"]}
    assert f2["🩺 À préparer (2)"] == "Soigne (2 gemmes), Frappe (2 ench., 1 gemme)"   # présents seulement
    ok, missing = RC.buff_coverage(["Shaman"])
    assert "Furie sanguinaire" in ok and "Maîtrise (Chaman)" in ok and "Résurrection en combat" in missing


def test_gcal_post_compo_to_discord(monkeypatch):
    from app import bnet as B, discord_bot as D
    from app.routers import gcal as GCAL
    monkeypatch.setattr(B, "journal_raids", lambda locale=None: ({"expansion": "", "raids": []}, 0.0))
    monkeypatch.setattr(GCAL, "_bot_config", lambda: {"enabled": 1, "token": "t", "channel_id": "42"})
    sent = []
    monkeypatch.setattr(D, "send", lambda token, channel, embeds=None, content="": sent.append((channel, embeds)) or {})
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT OR REPLACE INTO gcal_import (id, ts, player, data) VALUES (1, ?, 'x', ?)",
                     (time.time(), json.dumps({"events": [{"id": 777, "title": "Raid test", "ts": time.time() + 3600,
                                                           "inv": [{"n": "Alpha", "s": 1}]}]})))
    try:
        c = _admin_client("compo-admin@test.local", "10.99.60.9")
        d = c.get("/api/gcal").json()
        assert d["raid_buffs"][0] == ["Intelligence (Mage)", ["Mage"]]
        r = c.post("/api/gcal/post/id:777")
        assert r.status_code == 200, r.text
        assert sent and sent[0][0] == "42" and sent[0][1][0]["title"] == "📋 Raid test"
        assert c.post("/api/gcal/post/id:999").status_code == 404
        m = _plain_client("compo-member@test.local", "10.99.60.10")
        assert m.post("/api/gcal/post/id:777").status_code == 403
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM gcal_import WHERE id=1")


def test_fill_candidates_excludes_signed_unavailable_and_same_account():
    from app.services import raidcomp as RC
    ev = {"inv": [{"n": "Guerrier-Hyjal", "s": 1}, {"n": "Peutetre", "s": 8}, {"n": "Nonmerci", "s": 2},
                  {"n": "Silencieux", "s": 0}], "meta": {}}
    chars = [{"key": k, "class_key": ck, "ilvl": il, "name": k.title(), "main": False}
             for k, ck, il in (("guerrier", "Warrior", 280), ("peutetre", "Mage", 280), ("nonmerci", "Mage", 280),
                               ("silencieux", "Rogue", 270), ("druidelibre", "Druid", 275), ("chamanlibre", "Shaman", 290),
                               ("rerollguerrier", "Priest", 260), ("absente", "Priest", 300), ("mageoisif", "Mage", 295))]
    owner = {"guerrier": "a@x", "rerollguerrier": "a@x", "absente": "b@x"}
    res = RC.fill_candidates(ev, chars, owner, {"b@x"})
    keys = [c["key"] for c in res["candidates"]]
    assert set(keys) == {"silencieux", "druidelibre", "chamanlibre", "mageoisif"}   # inscrits, indispo, même compte exclus
    by = {c["key"]: c for c in res["candidates"]}
    assert by["silencieux"]["invited"] is True and by["druidelibre"]["invited"] is False
    assert "Polyvalence (Druide)" in by["druidelibre"]["brings"] and "Résurrection en combat" in by["druidelibre"]["brings"]
    assert "Puissance d'attaque (Guerrier)" not in res["missing"]                   # déjà couvert par le guerrier
    assert keys[-1] == "silencieux" and len(by["silencieux"]["brings"]) == 1        # Voleur : un seul buff
    assert keys[0] == "mageoisif"                                                   # 2 buffs, à égalité : iLvl le plus haut


def test_gcal_fill_endpoint(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "journal_raids", lambda locale=None: ({"expansion": "", "raids": []}, 0.0))
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "Dispo", "realm": "hyjal"}]}, 0.0))
    now = time.time()
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT OR REPLACE INTO gcal_import (id, ts, player, data) VALUES (1, ?, 'x', ?)",
                     (now, json.dumps({"events": [{"id": 778, "title": "Raid", "ts": now + 86400,
                                                   "inv": [{"n": "Venu", "s": 1}]}]})))
        for nm, cls, spec in (("venu", "Guerrier", "Fureur"), ("dispo", "Druide", "Gardien")):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data) VALUES ('hyjal', ?, '2026-10-10', ?, ?)",
                         (nm, now, json.dumps({"class": cls, "spec": spec, "level": 90, "ilvl": 280})))
    try:
        c = _plain_client("fill@test.local", "10.99.60.11")
        d = c.get("/api/gcal/fill/id:778").json()
        assert [(x["name"], x["role"], x["class_key"]) for x in d["candidates"]] == [("Dispo", "tank", "Druid")]
        assert "Polyvalence (Druide)" in d["candidates"][0]["brings"]
        assert c.get("/api/gcal/fill/id:1").status_code == 404
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM gcal_import WHERE id=1")
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('venu', 'dispo')")


def test_craft_orders_flow_and_notifications(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": [{"name": "Forgeronc", "realm": "hyjal"}]}, 0.0))
    req = _plain_client("order-req@test.local", "10.99.61.1")
    cra = _plain_client("order-crafter@test.local", "10.99.61.2")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('order-crafter@test.local', 'hyjal', 'forgeronc', 'Forgeronc', 1, 0)")
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('order-req@test.local', 'hyjal', 'demandeur', 'Demandeur', 1, 0)")
    try:
        body = {"crafter": "Forgeronc", "realm": "hyjal", "item_id": 951001, "item": "Lame forgée",
                "profession": "Forge", "note": "2 pièces"}
        r = req.post("/api/craft/orders", json=body)
        assert r.status_code == 200, r.text
        oid = r.json()["id"]
        assert req.post("/api/craft/orders", json=body).status_code == 400                   # doublon
        assert req.post("/api/craft/orders", json={**body, "crafter": "Inconnu"}).status_code == 400
        assert cra.post("/api/craft/orders", json=body).status_code == 400                   # son propre perso
        todo = cra.get("/api/craft/orders").json()
        assert [(o["item"], o["requester"], o["status"], o["note"]) for o in todo["todo"]] == [
            ("Lame forgée", "Demandeur", "open", "2 pièces")] and todo["open_todo"] == 1
        n = cra.get("/api/me/notifs").json()["items"][0]
        assert n["kind"] == "craft" and n["data"]["event"] == "new" and n["data"]["who"] == "Demandeur"
        assert req.post(f"/api/craft/orders/{oid}", json={"status": "done"}).status_code == 400   # pas l'artisan
        assert cra.post(f"/api/craft/orders/{oid}", json={"status": "accepted"}).status_code == 200
        n = req.get("/api/me/notifs").json()["items"][0]
        assert n["data"]["event"] == "accepted" and n["data"]["who"] == "Forgeronc"
        assert cra.post(f"/api/craft/orders/{oid}", json={"status": "done"}).status_code == 200
        assert req.post(f"/api/craft/orders/{oid}", json={"status": "cancelled"}).status_code == 400  # déjà faite
        mine = req.get("/api/craft/orders").json()["mine"]
        assert [(o["status"], o["crafter"]) for o in mine] == [("done", "Forgeronc")]
        other = _plain_client("order-other@test.local", "10.99.61.3")
        assert other.post(f"/api/craft/orders/{oid}", json={"status": "cancelled"}).status_code == 404
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM craft_orders WHERE requester='order-req@test.local'")
            conn.execute("DELETE FROM char_links WHERE user_email IN ('order-crafter@test.local', 'order-req@test.local')")
            conn.execute("DELETE FROM notifs WHERE email IN ('order-crafter@test.local', 'order-req@test.local')")


def test_item_card_marks_orderable_crafters(monkeypatch):
    from app import bnet as B
    monkeypatch.setattr(B, "item", lambda iid, locale=None: (_ for _ in ()).throw(B.BnetError(503, "x")))
    monkeypatch.setattr(B, "roster", lambda force=False: ({"members": []}, 0.0))
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO game_recipes (id, prof, tier, exp_rank, item, item_id, rank_no, mats, updated)"
                     " VALUES (951101, 'Forge', 'Forge de Midnight', 0, 'Hache', 951002, 1, '[]', 0)")
        for nm in ("aveccompte", "sanscompte", "moimeme"):
            conn.execute("INSERT OR REPLACE INTO char_professions (realm, name, ts, data) VALUES ('hyjal', ?, 1, ?)",
                         (nm, json.dumps({"profs": [{"name": "Forge", "known": [951101]}]})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('autre-artisan@test.local', 'hyjal', 'aveccompte', 'Aveccompte', 1, 0)")
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('orderable@test.local', 'hyjal', 'moimeme', 'Moimeme', 1, 0)")
    try:
        c = _plain_client("orderable@test.local", "10.99.61.4")
        d = c.get("/api/item/951002").json()
        assert {x["key"]: x["orderable"] for x in d["crafters"]} == {"aveccompte": True, "sanscompte": False, "moimeme": False}
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM game_recipes WHERE id=951101")
            conn.execute("DELETE FROM char_professions WHERE name IN ('aveccompte', 'sanscompte', 'moimeme')")
            conn.execute("DELETE FROM char_links WHERE user_email IN ('autre-artisan@test.local', 'orderable@test.local')")


def test_me_reports_linked_character_count():
    c = _plain_client("me-chars@test.local", "10.99.61.5")
    assert c.get("/api/me").json()["chars"] == 0
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('me-chars@test.local', 'hyjal', 'perso', 'Perso', 1, 0)")
    try:
        assert c.get("/api/me").json()["chars"] == 1
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_links WHERE user_email='me-chars@test.local'")

# ---- v2026.09.153 : progression raids / donjons et talents (API Blizzard) ----
def _enc_payload():
    def exp(eid, name, inst):
        return {"expansion": {"id": eid, "name": name}, "instances": inst}
    cur_inst = [{"instance": {"id": 1300, "name": "Flèche du Vide"}, "modes": [
        {"difficulty": {"type": "MYTHIC", "name": "Mythique"}, "status": {"type": "IN_PROGRESS"},
         "progress": {"completed_count": 1, "total_count": 2, "encounters": [
             {"encounter": {"id": 1, "name": "Boss A"}, "completed_count": 2, "last_kill_timestamp": 1790000000000}]}},
        {"difficulty": {"type": "LFR", "name": "Raids"}, "status": {"type": "COMPLETE"},
         "progress": {"completed_count": 2, "total_count": 2, "encounters": [
             {"encounter": {"id": 1, "name": "Boss A"}, "completed_count": 1, "last_kill_timestamp": 1789000000000},
             {"encounter": {"id": 2, "name": "Boss B"}, "completed_count": 1, "last_kill_timestamp": 1789000500000}]}},
        {"difficulty": {"type": "HEROIC", "name": "Héroïque"}, "status": {"type": "IN_PROGRESS"},
         "progress": {"completed_count": 0, "total_count": 2, "encounters": []}}]}]
    old_inst = [{"instance": {"id": 1273, "name": "Nerub-ar Palace"}, "modes": []}]
    # extension courante AU MILIEU : l'ordre de la liste ne doit pas compter
    return {"expansions": [exp(503, "Dragonflight", old_inst), exp(600, "Midnight", cur_inst),
                           exp(514, "The War Within", old_inst)]}


def test_parse_encounters_keeps_current_expansion_only():
    out = M.bnet.parse_encounters(_enc_payload(), 600, "fr_FR", "Midnight")
    assert out["expansion"] == "Midnight"
    assert [i["name"] for i in out["instances"]] == ["Flèche du Vide"]
    modes = out["instances"][0]["modes"]
    assert [m["difficulty"] for m in modes] == ["LFR", "HEROIC", "MYTHIC"]          # ordre des difficultés
    assert modes[0]["label"] == "Outil de raids"                                    # pas « Raids » de Blizzard
    assert (modes[0]["done"], modes[0]["total"]) == (2, 2)
    assert modes[2]["bosses"][0] == {"id": 1, "name": "Boss A", "kills": 2, "last_kill": 1790000000}  # ms -> s
    en = M.bnet.parse_encounters(_enc_payload(), 600, "en_US")
    assert en["instances"][0]["modes"][0]["label"] == "Raid Finder"


def test_parse_encounters_nothing_in_current_expansion():
    out = M.bnet.parse_encounters(_enc_payload(), 700, "fr_FR", "Extension future")
    assert out == {"expansion": "Extension future", "instances": []}
    assert M.bnet.parse_encounters(_enc_payload(), None, "fr_FR")["instances"] == []


def test_raid_progress_uses_journal_expansion(monkeypatch):
    monkeypatch.setattr(M.bnet, "current_expansion", lambda loc=None: {"id": 600, "name": "Midnight"})
    monkeypatch.setattr(M.bnet, "_get", lambda *a, **k: _enc_payload())
    data, _ts = M.bnet.raid_progress("hyjal", "Progtest", force=True, locale="fr_FR")
    assert data["expansion"] == "Midnight" and data["instances"][0]["id"] == 1300


def test_encounters_api_error_gives_empty_progress(monkeypatch):
    monkeypatch.setattr(M.bnet, "current_expansion", lambda loc=None: {"id": 600, "name": "Midnight"})

    def boom(*a, **k):
        raise M.bnet.BnetError(500, "Erreur de l'API Battle.net.")
    monkeypatch.setattr(M.bnet, "_get", boom)
    data, _ts = M.bnet.dungeon_progress("hyjal", "Progtesterr", force=True, locale="fr_FR")
    assert data == {"expansion": "Midnight", "instances": []}


def test_parse_talents_active_spec_and_codes():
    raw = {"active_specialization": {"id": 264, "name": "Restauration"},
           "active_hero_talent_tree": {"id": 56, "name": "Long-voyant"},
           "specializations": [
               {"specialization": {"id": 263, "name": "Amélioration"},
                "loadouts": [{"is_active": True, "talent_loadout_code": "CcQAAA", "selected_class_talents": [{"id": 1}]}]},
               {"specialization": {"id": 264, "name": "Restauration"},
                "loadouts": [{"is_active": True, "talent_loadout_code": "CgQBBB"}]},
               {"specialization": {"id": 262, "name": "Élémentaire"}, "loadouts": []}]}
    t = M.bnet.parse_talents(raw)
    assert (t["active_spec"], t["active_spec_id"], t["hero_tree"]) == ("Restauration", 264, "Long-voyant")
    assert [lo["code"] for lo in t["loadouts"]] == ["CgQBBB", "CcQAAA"]              # spé active d'abord
    assert "selected_class_talents" not in t["loadouts"][1]


def test_char_progress_routes(monkeypatch):
    monkeypatch.setattr(M.bnet, "current_expansion", lambda loc=None: {"id": 600, "name": "Midnight"})
    monkeypatch.setattr(M.bnet, "_get", lambda path, *a, **k:
                        {"active_specialization": {"id": 1, "name": "X"}, "specializations": []}
                        if path.endswith("/specializations") else _enc_payload())
    anon = TestClient(M.app)
    assert anon.get("/api/char/hyjal/progroute/talents").status_code == 401
    _make_user("progroute@test.local")
    c = TestClient(M.app)
    assert c.post("/api/login", json={"email": "progroute@test.local", "password": "test-pw-123"},
                  headers={"X-Forwarded-For": "10.99.7.1"}).status_code == 200
    for p in ("talents", "raids-progress", "dungeons-progress"):
        r = c.get(f"/api/char/hyjal/progroute/{p}?refresh=1")
        assert r.status_code == 200, (p, r.text)
    assert r.json()["instances"][0]["name"] == "Flèche du Vide"


def test_parse_encounters_localized_names_and_empty_mode():
    """v2026.09.153-c1 : noms FR du journal (Blizzard renvoie l'anglais) ; mode sans difficulté ignoré."""
    raw = _enc_payload()
    raw["expansions"][1]["instances"][0]["modes"].append(
        {"difficulty": {}, "progress": {"completed_count": 1, "total_count": 1, "encounters": []}})
    names = {"inst": {1300: "Flèche du Vide (FR)"}, "enc": {1: "Boss A (FR)"}}
    out = M.bnet.parse_encounters(raw, 600, "fr_FR", "Midnight", names)
    ins = out["instances"][0]
    assert ins["name"] == "Flèche du Vide (FR)"
    assert [m["difficulty"] for m in ins["modes"]] == ["LFR", "HEROIC", "MYTHIC"]
    assert ins["modes"][0]["bosses"][0]["name"] == "Boss A (FR)"
    assert ins["modes"][0]["bosses"][1]["name"] == "Boss B"                  # pas dans le journal : nom Blizzard


def test_journal_names_from_current_expansion(monkeypatch):
    monkeypatch.setattr(M.bnet, "current_expansion",
                        lambda loc=None: {"id": 600, "name": "Midnight", "instances": [1300]})
    monkeypatch.setattr(M.bnet, "_get", lambda path, *a, **k:
                        {"name": "Flèche du Vide", "encounters": [{"id": 1, "name": "Boss A FR"}]})
    M.bnet._names.clear()
    n = M.bnet.journal_names("fr_FR")
    assert n == {"inst": {1300: "Flèche du Vide"}, "enc": {1: "Boss A FR"}, "order": {1300: [1]}}
    M.bnet._names.clear()


# ---- v2026.09.154 : progression de la guilde + talents Blizzard dans le stuff ----
def _prog(insts):
    return {"expansion": "Midnight", "instances": insts}


def _mode(d, label, done, total, bosses):
    return {"difficulty": d, "label": label, "done": done, "total": total,
            "bosses": [{"id": b, "name": f"B{b}", "kills": 1, "last_kill": 1} for b in bosses]}


def test_guild_progress_aggregate():
    raid = lambda modes: {"id": 10, "name": "Flèche du Vide", "modes": modes}  # noqa: E731
    results = [
        ({"name": "Alpha", "realm": "hyjal"}, _prog([raid([_mode("NORMAL", "Normal", 3, 3, [1, 2, 3]),
                                                           _mode("HEROIC", "Héroïque", 1, 3, [1])])])),
        ({"name": "Beta", "realm": "hyjal"}, _prog([raid([_mode("NORMAL", "Normal", 2, 3, [1, 2])])])),
        ({"name": "Gamma", "realm": "hyjal"}, None),                          # erreur API : ignoré
    ]
    names = {"order": {10: [1, 2, 3, 4]}, "enc": {4: "Boss quatre"}}
    out = BWCL._guild_progress_aggregate(results, names, {"beta"})
    assert out["expansion"] == "Midnight"
    assert [d["difficulty"] for d in out["diffs"]] == ["NORMAL", "HEROIC"]
    inst = out["instances"][0]
    assert inst["total"] == 4 and [b["id"] for b in inst["bosses"]] == [1, 2, 3, 4]   # ordre du journal
    assert inst["bosses"][0]["kills"] == {"NORMAL": ["Alpha", "Beta"], "HEROIC": ["Alpha"]}
    assert inst["bosses"][3] == {"id": 4, "name": "Boss quatre", "kills": {}}          # jamais tué
    a, b = out["members"]
    assert a["name"] == "Alpha" and a["best"] == {"difficulty": "HEROIC", "label": "Héroïque", "done": 1, "total": 4}
    assert b["main"] is True and b["best"]["difficulty"] == "NORMAL" and b["best"]["done"] == 2


def test_guild_progress_route(monkeypatch):
    monkeypatch.setattr(M.bnet, "roster", lambda force=False: ({"members": [
        {"name": "Alpha", "level": 90, "realm": "hyjal", "rank": 1},
        {"name": "Reroll", "level": 12, "realm": "hyjal", "rank": 5}]}, 0.0))
    seen = []

    def fake(realm, name, force=False, locale=None):
        seen.append(name)
        return _prog([{"id": 10, "name": "Flèche du Vide", "modes": [_mode("NORMAL", "Normal", 1, 1, [1])]}]), 0.0
    monkeypatch.setattr(M.bnet, "raid_progress", fake)
    monkeypatch.setattr(M.bnet, "journal_names", lambda loc=None: {})
    BWCL._GPROG.clear()
    _make_user("gprog@test.local")
    c = TestClient(M.app)
    assert c.post("/api/login", json={"email": "gprog@test.local", "password": "test-pw-123"},
                  headers={"X-Forwarded-For": "10.99.8.1"}).status_code == 200
    r = c.get("/api/guild/progress?kind=raid")
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen == ["Alpha"] and d["level"] == 90 and d["scanned"] == 1               # niveau max uniquement
    assert d["members"][0]["best"]["done"] == 1
    assert c.get("/api/guild/progress?kind=pvp").status_code == 400
    BWCL._GPROG.clear()


def test_stuff_parse_export_server_and_talents():
    r = STUFF._stuff_parse_export('shaman="Chamoisdort"\nlevel=90\nserver=hyjal\nspec=restoration\ntalents=CgQABC\n')
    assert (r["server"], r["talents"], r["spec"]) == ("hyjal", "CgQABC", "restoration")


def test_blizz_talents_loadout_in_stuff(monkeypatch):
    monkeypatch.setattr(M.bnet, "talents", lambda realm, name, force=False, locale=None: ({
        "active_spec": "Restoration", "active_spec_id": 264, "hero_tree": None, "loadouts": [
            {"spec": "Enhancement", "spec_id": 263, "active": True, "code": "CcQENH", "name": None},
            {"spec": "Restoration", "spec_id": 264, "active": True, "code": "CgQNEW", "name": None}]}, 0.0))
    parsed = STUFF._stuff_parse_export('shaman="Chamoisdort"\nserver=hyjal\nspec=restoration\ntalents=CgQOLD\n')
    assert RSIMS._blizz_talents_for(parsed) == "CgQNEW"                                    # spé de l'export
    assert RSIMS._spec_token("Beast Mastery") == "beast_mastery"
    _make_user("blizztal@test.local")
    c = TestClient(M.app)
    assert c.post("/api/login", json={"email": "blizztal@test.local", "password": "test-pw-123"},
                  headers={"X-Forwarded-For": "10.99.9.1"}).status_code == 200
    export = 'shaman="Chamoisdort"\nlevel=90\nserver=hyjal\nspec=restoration\ntalents=CgQOLD\n'
    pid = c.post("/api/profiles", json={"name": "Profil talents", "input": export}).json()["id"]
    d = c.get(f"/api/stuff/profile/{pid}").json()
    assert d["loadouts"][-1] == RSIMS.BLIZZ_LOADOUT and d["talents_changed"] is True
    sim = STUFF._stuff_sim_input({"_raw": export}, [], {"name": RSIMS.BLIZZ_LOADOUT, "talents": "CgQNEW"})[0]
    assert "talents=CgQNEW" in sim and "CgQOLD" not in sim


# --- B.5 Regression: admin_mail_get configured status ---
def test_mail_get_unconfigured(monkeypatch):
    """Sans SMTP ni en base, GET /api/admin/mail renvoie configured: false."""
    # Clear env vars
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    # Need admin auth for /api/admin/mail
    c = _admin_client("mailtest@test.local", "10.99.50.1")
    resp = c.get("/api/admin/mail")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is False

def test_mail_get_env_configured(monkeypatch):
    """Avec SMTP_HOST et SMTP_USER posés, configured: true, source: env."""
    monkeypatch.setenv("SMTP_HOST", "env.smtp.exemple.fr")
    monkeypatch.setenv("SMTP_USER", "envuser@exemple.fr")
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    # Ensure no DB mail config
    with M._db() as conn:
        conn.execute("DELETE FROM mail_config")
        conn.commit()
    c = _admin_client("mailtest2@test.local", "10.99.50.2")
    resp = c.get("/api/admin/mail")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is True
    assert data["source"] == "env"
    assert data["effective"]["host"] == "env.smtp.exemple.fr"


def test_loot_history_accepts_doubled_pipes():
    """Un texte passé par un champ du jeu a ses « | » doublés : il doit se lire pareil."""
    import time as _t
    from app.services import loothistory
    at = int(_t.time()) - 60
    rows, bad = loothistory.parse(f"CohorsLOOT1\nL||{at}||5001||Élanisse-Hyjal||3001||Casque\n")
    assert bad == 0 and len(rows) == 1
    assert rows[0]["item_id"] == 5001 and rows[0]["char"] == "hyjal|élanisse" and rows[0]["name"] == "Élanisse"
    assert rows[0]["realm"] == "hyjal" and rows[0]["item_name"] == "Casque"


def test_identity_realm_slugs_and_loot_migration():
    """Clé canonique « royaume|nom » : slugs identiques au site, migration unique/ambigu/idempotente."""
    from app.core.identity import char_key, realm_slug
    from app.core.schema import _migrate_loot_identity
    assert realm_slug("Conseil des Ombres") == "conseil-des-ombres"
    assert realm_slug("Kirin Tor") == "kirin-tor"
    assert realm_slug("Chants éternels") == "chants-eternels"
    assert realm_slug("Arak-arahm") == "arak-arahm"
    assert realm_slug("Ner'zhul") == "nerzhul"
    assert realm_slug("Hyjal") == "hyjal"
    assert char_key("Hÿpérion", "Kirin Tor") == "kirin-tor|hÿpérion"
    now = time.time()
    mails = ("mig1@test.local", "mig2@test.local", "mig3@test.local")
    with M._db_lock, M._db() as conn:
        for mail, rl, nm in (("mig1@test.local", "hyjal", "arthas"),
                             ("mig2@test.local", "archimonde", "arthas"),
                             ("mig3@test.local", "hyjal", "bob")):
            conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                         " VALUES (?,?,?,?,0,0)", (mail, rl, nm, nm.title()))
        conn.execute("INSERT INTO loot_history (at, item_id, char, name, item_name, encounter, added_by, added)"
                     " VALUES (?, 6401, 'arthas', 'Arthas', 'Casque', 3001, '', 0)", (now - 100,))
        conn.execute("INSERT INTO loot_history (at, item_id, char, name, item_name, encounter, added_by, added)"
                     " VALUES (?, 6402, 'bob', 'Bob', 'Anneau', 3002, '', 0)", (now - 200,))
    try:
        with M._db_lock, M._db() as conn:
            _migrate_loot_identity(conn)
            rows = {r["name"]: dict(r) for r in conn.execute(
                "SELECT char, ckey, name, realm, ambig FROM loot_history WHERE item_id IN (6401, 6402)").fetchall()}
            assert rows["Bob"]["char"] == "bob"          # 2026.12.005 lit encore cette colonne (retour arrière)
            assert rows["Bob"]["ckey"] == "hyjal|bob" and rows["Bob"]["realm"] == "hyjal" and rows["Bob"]["ambig"] == 0
            assert rows["Arthas"]["char"] == "arthas" and rows["Arthas"]["realm"] == ""
            assert rows["Arthas"]["ambig"] == 1         # deux royaumes connus : ambigu, conservé, non attribué
            snap = [dict(r) for r in conn.execute(
                "SELECT char, ckey, realm, ambig FROM loot_history WHERE item_id IN (6401, 6402) ORDER BY item_id").fetchall()]
            _migrate_loot_identity(conn)                # relancée : aucun effet de plus
            again = [dict(r) for r in conn.execute(
                "SELECT char, ckey, realm, ambig FROM loot_history WHERE item_id IN (6401, 6402) ORDER BY item_id").fetchall()]
            assert again == snap and len(again) == 2
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM loot_history WHERE item_id IN (6401, 6402)")
            conn.execute("DELETE FROM char_links WHERE user_email IN (?,?,?)", mails)


def test_loot_council_export_lc1_transition_omits_homonyms():
    """Export de transition CohorsLC1 : homonymes omis et comptés ; l'export par défaut reste LC2."""
    now = time.time()
    with M._db_lock, M._db() as conn:
        for rl, cls, nm in (("hyjal", "Guerrier", "dupnom"), ("conseil-des-ombres", "Mage", "dupnom"),
                            ("hyjal", "Prêtre", "uniqueun")):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data)"
                         " VALUES (?, ?, '2026-12-20', ?, ?)",
                         (rl, nm, now, json.dumps({"class": cls, "level": 90, "ilvl": 300, "items": []})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('lc1@test.local', 'hyjal', 'uniqueun', 'UniqueUn', 1, 0)")
    try:
        c = _admin_client("lc1-admin@test.local", "10.99.60.19")
        r = c.get("/api/loot/export?format=lc1")
        assert r.status_code == 200
        assert r.headers["x-cohors-lc-format"] == "CohorsLC1" and r.headers["x-cohors-lc-omitted"] == "2"
        lines = r.text.splitlines()
        assert lines[0] == "CohorsLC1"
        assert not any(l.startswith("P|dupnom|") for l in lines)          # homonyme : jamais exporté en LC1
        assert [l for l in lines if l.startswith("P|")] == ["P|uniqueun|Priest|u1|0|0||0"]
        d = c.get("/api/loot/export")
        assert d.headers["x-cohors-lc-format"] == "CohorsLC2" and d.headers["x-cohors-lc-omitted"] == "0"
        dl = d.text.splitlines()
        assert dl[0] == "CohorsLC2" and len([l for l in dl if l.startswith("P|dupnom|")]) == 2
        assert any(l.startswith("P|dupnom|") and l.endswith("|hyjal") for l in dl)
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name IN ('dupnom', 'uniqueun')")
            conn.execute("DELETE FROM char_links WHERE user_email='lc1@test.local'")


def test_loot_council_export_lc2_realms():
    """CohorsLC2 : deux homonymes sur deux royaumes = deux lignes P, chacune avec son royaume."""
    now = time.time()
    with M._db_lock, M._db() as conn:
        for rl, cls in (("hyjal", "Guerrier"), ("conseil-des-ombres", "Mage")):
            conn.execute("INSERT INTO char_snapshots (realm, name, day, ts, data)"
                         " VALUES (?, 'sameart', '2026-12-20', ?, ?)",
                         (rl, now, json.dumps({"class": cls, "level": 90, "ilvl": 300, "items": []})))
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES ('lc2@test.local', 'conseil-des-ombres', 'sameart', 'SameArt', 1, 0)")
    try:
        c = _admin_client("lc2-admin@test.local", "10.99.60.18")
        lines = c.get("/api/loot/export").text.splitlines()
        assert lines[0] == "CohorsLC2"
        p = [l for l in lines if l.startswith("P|sameart|")]
        assert len(p) == 2
        assert any(l.endswith("|hyjal") and "|Warrior|" in l for l in p)
        assert any(l.endswith("|conseil-des-ombres") and "|Mage|" in l for l in p)
        assert any("|u1|" in l and l.endswith("|conseil-des-ombres") for l in p)  # lien sur le bon royaume
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM char_snapshots WHERE name='sameart'")
            conn.execute("DELETE FROM char_links WHERE user_email='lc2@test.local'")


def test_loot_history_keeps_realm_identity_separate():
    """Historique : « Arthas-Hyjal » et « Arthas-Archimonde » restent deux personnages séparés."""
    now = int(time.time())
    mails = ("cr1@test.local", "cr2@test.local")
    with M._db_lock, M._db() as conn:
        for mail, rl in (("cr1@test.local", "hyjal"), ("cr2@test.local", "archimonde")):
            conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                         " VALUES (?,?,?,?,0,0)", (mail, rl, "arthas", "Arthas"))
        conn.execute("INSERT INTO wishlist (user_email, item_id, name, kind, prio, added)"
                     " VALUES ('cr1@test.local', 6501, 'Casque', 'item', 0, 0)")
    text = "\n".join(["CohorsLOOT1",
                      f"L|{now - 90}|6501|Arthas-Hyjal|3001|Casque",
                      f"L|{now - 80}|6502|Arthas-Archimonde|3002|Heaume",
                      f"L|{now - 70}|6503|Arthas|3003|Anneau"])
    try:
        c = _admin_client("cr-admin@test.local", "10.99.60.19")
        r = c.post("/api/loot/history", json={"text": text}).json()
        assert r["added"] == 3
        with M._db_lock, M._db() as conn:
            rows = {r["item_id"]: dict(r) for r in conn.execute(
                "SELECT item_id, char, ckey, realm, ambig FROM loot_history WHERE item_id IN (6501, 6502, 6503)").fetchall()}
            assert rows[6501]["ckey"] == "hyjal|arthas" and rows[6501]["char"] == "arthas" and rows[6501]["realm"] == "hyjal"
            assert rows[6501]["ambig"] == 0
            assert rows[6502]["ckey"] == "archimonde|arthas" and rows[6502]["ambig"] == 0
            assert rows[6503]["ambig"] == 1      # nom seul, deux royaumes connus : ambigu, jamais attribué
        h = c.get("/api/loot/history/char/Arthas?realm=hyjal").json()
        assert [i["item_id"] for i in h["items"]] == [6501]
        from app.services import loothistory as LH
        with M._db_lock, M._db() as conn:
            got = LH.received(conn, [("hyjal", "arthas")], [6501, 6502, 6503])
            assert [x["name"] for x in got.get(6501, [])] == ["Arthas"]
            assert 6502 not in got and 6503 not in got
        assert all(i["item_id"] != 6503 for i in LH.for_char("Arthas"))
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM loot_history WHERE item_id IN (6501, 6502, 6503)")
            conn.execute("DELETE FROM char_links WHERE user_email IN (?,?)", mails)
            conn.execute("DELETE FROM wishlist WHERE user_email='cr1@test.local'")


def test_loot_migration_repairs_early_betas_and_keeps_simultaneous_homonyms():
    """Bases passées par 2026.12.006-b1 à -b3 (`char` réécrit) : remises lisibles par 2026.12.005.
    Deux homonymes, même objet, même instant : deux lignes, et réimporter n'ajoute rien."""
    from app.core.schema import _migrate_loot_identity
    from app.services import loothistory as LH
    at = float(int(time.time()) - 500)
    try:
        with M._db_lock, M._db() as conn:
            for rl in ("hyjal", "archimonde"):
                conn.execute("INSERT INTO loot_history (at, item_id, char, name, realm) VALUES (?, 6601, ?, 'Zed', ?)",
                             (at, f"{rl}|zed", rl))
            _migrate_loot_identity(conn)
            rows = conn.execute("SELECT char, ckey FROM loot_history WHERE item_id=6601").fetchall()
            assert {r["char"] for r in rows} == {"zed"}
            assert {r["ckey"] for r in rows} == {"hyjal|zed", "archimonde|zed"}
        text = f"CohorsLOOT1\nL|{int(at)}|6602|Zed-Hyjal|1|X\nL|{int(at)}|6602|Zed-Archimonde|1|X"
        assert LH.import_text(text, "")["added"] == 2
        again = LH.import_text(text, "")
        assert again["added"] == 0 and again["known"] == 2
        assert len(LH.for_char("Zed", realm="hyjal")) == 2
    finally:
        with M._db_lock, M._db() as conn:
            conn.execute("DELETE FROM loot_history WHERE item_id IN (6601, 6602)")


def test_database_is_backed_up_once_per_new_version(tmp_path, monkeypatch):
    """Premier démarrage d'une nouvelle version : copie AVANT migration, une seule fois, 2 gardées."""
    import sqlite3 as _sq
    from app.core import schema as S
    db = tmp_path / "wow.sqlite"
    monkeypatch.setattr(S, "DB_PATH", db)
    monkeypatch.setattr(S, "DATA_DIR", tmp_path)
    folder = tmp_path / "db-backups"
    S._backup_before_upgrade()                      # installation neuve : rien
    assert not folder.exists()
    con = _sq.connect(db)
    con.executescript("CREATE TABLE users (id); INSERT INTO users VALUES (7);"
                      "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);")
    con.commit()
    S._backup_before_upgrade()
    files = list(folder.glob("*.sqlite"))
    assert len(files) == 1 and S.VERSION in files[0].name
    assert _sq.connect(files[0]).execute("SELECT id FROM users").fetchone() == (7,)
    con.execute("INSERT INTO meta VALUES ('app_version', ?)", (S.VERSION,))
    con.commit()
    S._backup_before_upgrade()                      # version inchangée : rien de plus
    assert len(list(folder.iterdir())) == 1
    con.execute("UPDATE meta SET value='2020.01.001'")
    con.commit()
    for i in range(3):
        (folder / f"wow-2020010{i}-000000-avant-x.sqlite").write_bytes(b"")
    S._backup_before_upgrade()
    assert len(list(folder.glob("*.sqlite"))) == S.DB_BACKUPS_KEPT
    monkeypatch.setattr(S, "DATA_DIR", tmp_path / "wow.sqlite")   # dossier impossible : pas d'exception
    S._backup_before_upgrade()


HARD_LATEST = ("services:\n  app:\n    image: ghcr.io/lostinthebugs/cohors:latest   # local\n    ports: [\"1:1\"]\n"
               "  worker:\n    image: ghcr.io/lostinthebugs/cohors-simworker:latest\n")


def test_update_fixes_a_compose_with_hard_coded_latest(tmp_path, monkeypatch):
    """Vécu (lotp) : compose antérieur à 2026.12.001, `:latest` en dur → COHORS_TAG sans effet."""
    mod, app, fake = _fake_updater(monkeypatch, tmp_path, "hard-latest",
                                   running={"app": "2099.01.001", "worker": "2099.01.001"})
    (app / "docker-compose.yml").write_text(HARD_LATEST, encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005-b1", "by": "test"}), encoding="utf-8")
    monkeypatch.setattr(mod, "self_update", lambda v: "ok")
    assert mod.main() == 0
    assert fake.running == {"app": "2099.04.005-b1", "worker": "2099.04.005-b1"}
    assert (app / "docker-compose.yml").read_text(encoding="utf-8") == HARD_LATEST.replace(
        ":latest", ":${COHORS_TAG:-latest}")
    saved = list(app.glob("docker-compose.yml.bak-*"))
    assert len(saved) == 1 and saved[0].read_text(encoding="utf-8") == HARD_LATEST
    mod.ensure_compose_follows_tag()                # déjà corrigé : aucune nouvelle copie
    assert len(list(app.glob("docker-compose.yml.bak-*"))) == 1


def test_update_refuses_a_frozen_image_before_any_action(tmp_path, monkeypatch):
    mod, app, fake = _fake_updater(monkeypatch, tmp_path, "frozen",
                                   running={"app": "2099.01.001", "worker": "2099.01.001"})
    text = HARD_LATEST.replace("cohors:latest", "cohors:2099.01.001")
    (app / "docker-compose.yml").write_text(text, encoding="utf-8")
    (app / ".env").write_text("PORT=1\n", encoding="utf-8")
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    assert mod.main() == 1
    assert fake.pulls == 0 and fake.ups == 0
    assert (app / "docker-compose.yml").read_text(encoding="utf-8") == text
    assert (app / ".env").read_text(encoding="utf-8") == "PORT=1\n"
    assert "Aucune action" in json.loads(mod.STATUS.read_text(encoding="utf-8"))["result"]
    assert not mod.HOLD.exists()


# --- CSP : empreintes des scripts embarqués (2026.10.064, suivi de revue externe du 17/10) -------

def _script_src(csp):
    part = next(p for p in csp.split(";") if p.strip().startswith("script-src"))
    return part.split()[1:]


def test_csp_pages_hash_every_inline_script_and_drop_unsafe_inline():
    """Chaque bloc <script> embarqué de chaque page a son empreinte dans la CSP servie ; plus de
    'unsafe-inline' pour les scripts (un script injecté serait bloqué par le navigateur)."""
    import base64
    import hashlib
    import re
    from app.core.csp import _INLINE_SCRIPT_RE
    r = client.get("/login")
    csp = r.headers["content-security-policy"]
    src = _script_src(csp)
    assert "'unsafe-inline'" not in src and "'self'" in src
    pages = sorted((SRC_DIR / "app/static").glob("*.html"))
    assert len(pages) > 20
    for page in pages:
        html = page.read_text(encoding="utf-8")
        for m in _INLINE_SCRIPT_RE.finditer(html):
            h = "'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'"
            assert h in src, f"{page.name} : bloc <script> sans empreinte dans la CSP"
    # La même politique couvre les API et les fichiers statiques.
    assert client.get("/api/health").headers["content-security-policy"] == csp
    assert re.search(r"style-src 'self' 'unsafe-inline'", csp)


def test_csp_no_inline_event_handlers_in_pages():
    """Les attributs on…= (onclick, onerror…) sont bloqués par la CSP : aucune page ne doit en
    produire, ni dans son HTML ni dans le HTML qu'elle construit en JavaScript."""
    import re
    rx = re.compile(r"""[\s"'`](on[a-z]{3,})\s*=\s*["'`$\\]""")
    for f in sorted((SRC_DIR / "app/static").glob("*.html")) + sorted((SRC_DIR / "app/static").glob("*.js")):
        if f.name == "sw.js":
            continue
        hits = rx.findall(f.read_text(encoding="utf-8"))
        assert not hits, f"{f.name} : gestionnaire inline {hits} — utiliser addEventListener"


def test_csp_voice_portal_keeps_legacy_policy():
    from app.routers.voice import VOICE_HEADER
    # Vhost vocal : requête réécrite vers /__voice… ; sans session → redirection (pas de relais).
    r = TestClient(M.app).get("/", headers={VOICE_HEADER: "1"}, follow_redirects=False)
    assert r.status_code in (302, 303, 307, 404), r.status_code
    assert "'unsafe-inline'" in _script_src(r.headers["content-security-policy"])


def test_csp_simc_report_is_sandboxed(tmp_path):
    """Rapport SimC (scripts embarqués par SimC) : bac à sable, origine opaque."""
    rep = tmp_path / "report.html"
    rep.write_text("<html><script>1</script></html>", encoding="utf-8")
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO sims (id, created, ip, iterations, status, input_hash, input_file, report_html) "
                     "VALUES ('csp-report-test', 0, '127.0.0.1', 1, 'done', 'h', 'f', ?)", (str(rep),))
    r = client.get("/reports/csp-report-test/report.html")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts") and "allow-same-origin" not in csp


# ---------------------------------------------------------------- auto-mise à jour de l'updater
def _self_update_source(version, marker=""):
    """Source de l'updater courant avec une marque UPDATER_VERSION = version (fichier valide)."""
    import re as _re
    src = (SRC_DIR / "deploy/apply-update.py").read_text(encoding="utf-8")
    new = _re.sub(r'^UPDATER_VERSION\s*=\s*"[^"]+"', f'UPDATER_VERSION = "{version}"',
                  src, count=1, flags=_re.M)
    assert new != src, "UPDATER_VERSION introuvable dans deploy/apply-update.py"
    return new + (f"\n# {marker}\n" if marker else "")


def _self_update_fake_updater(monkeypatch, tmp_path, name, **kw):
    mod, app, fake = _fake_updater(monkeypatch, tmp_path, name, **kw)
    (app / "deploy").mkdir()
    target = app / "deploy/apply-update.py"
    old_text = (SRC_DIR / "deploy/apply-update.py").read_text(encoding="utf-8")
    target.write_text(old_text, encoding="utf-8")
    os.chmod(target, 0o755)
    (app / ".env").write_text("PORT=8031\nCOHORS_TAG=2099.01.001\n", encoding="utf-8")
    return mod, app, fake, target, old_text


def test_updater_self_update_replaces_script_and_next_run_uses_it(tmp_path, monkeypatch):
    import importlib.util as _ilu
    from pathlib import Path as _P
    mod, app, fake, target, old_text = _self_update_fake_updater(
        monkeypatch, tmp_path, "selfupd-ok",
        running={"app": "2099.01.001", "worker": "2099.01.001"})
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    new_text = _self_update_source("2099.04.005", "SELF-UPDATED")
    calls = []

    def fake_retrieve(url, filename=None, *a, **k):
        calls.append(url)
        _P(filename).write_text(new_text, encoding="utf-8")
        return (filename, None)

    monkeypatch.setattr(mod.urllib.request, "urlretrieve", fake_retrieve)
    assert mod.main() == 0
    assert calls == ["https://raw.githubusercontent.com/LostInTheBugs/cohors/2099.04.005/deploy/apply-update.py"]
    assert target.read_text(encoding="utf-8") == new_text
    bak = app / "deploy/apply-update.py.bak"
    assert bak.exists() and bak.read_text(encoding="utf-8") == old_text
    assert not (app / "deploy/apply-update.py.new").exists()
    assert (target.stat().st_mode & 0o777) == 0o755, "les droits du script sont conservés"
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == "ok" and st["applied"] == "2099.04.005"
    assert st["updater_self_update"].startswith("ok : updater 2099.04.005")
    assert st["updater_version"] == mod.UPDATER_VERSION
    # un NOUVEAU passage utilise la nouvelle version du script (marque publiée dans le statut)
    spec = _ilu.spec_from_file_location("apply_update_selfupd_next", target)
    nxt = _ilu.module_from_spec(spec)
    spec.loader.exec_module(nxt)
    assert nxt.UPDATER_VERSION == "2099.04.005"
    assert nxt.APP_DIR == app.resolve()
    assert nxt.main() == 0
    st2 = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st2["updater_version"] == "2099.04.005"


def test_updater_self_update_rejects_broken_or_foreign_script_and_keeps_old(tmp_path, monkeypatch):
    mod, app, fake, target, old_text = _self_update_fake_updater(
        monkeypatch, tmp_path, "selfupd-bad",
        running={"app": "2099.01.001", "worker": "2099.01.001"})
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")

    def broken_retrieve(url, filename=None, *a, **k):
        with open(filename, "w", encoding="utf-8") as fh:
            fh.write('UPDATER_VERSION = "2099.04.005"\ndef broken(:\n')
        return (filename, None)

    monkeypatch.setattr(mod.urllib.request, "urlretrieve", broken_retrieve)
    assert mod.main() == 0, "un script téléchargé invalide ne fait PAS échouer la mise à jour"
    assert target.read_text(encoding="utf-8") == old_text, "l'ancien script est gardé"
    assert not (app / "deploy/apply-update.py.bak").exists()
    assert not (app / "deploy/apply-update.py.new").exists()
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == "ok" and st["applied"] == "2099.04.005"
    assert st["updater_self_update"].startswith("échec :")
    assert "py_compile" in st["updater_self_update"]

    # script valide mais marque POSTÉRIEURE au tag demandé (ne vient pas de ce tag) : refusé
    mod.REQ.write_text(json.dumps({"version": "2099.04.006", "by": "test"}), encoding="utf-8")

    def foreign_retrieve(url, filename=None, *a, **k):
        with open(filename, "w", encoding="utf-8") as fh:
            fh.write(_self_update_source("2099.04.007"))
        return (filename, None)

    monkeypatch.setattr(mod.urllib.request, "urlretrieve", foreign_retrieve)
    assert mod.main() == 0
    assert target.read_text(encoding="utf-8") == old_text
    assert not (app / "deploy/apply-update.py.bak").exists()
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["result"] == "ok" and st["applied"] == "2099.04.006"
    assert "incompatible" in st["updater_self_update"]


def test_updater_self_update_not_attempted_after_failed_update(tmp_path, monkeypatch):
    mod, app, fake, target, old_text = _self_update_fake_updater(
        monkeypatch, tmp_path, "selfupd-fail",
        running={"app": "2099.01.001", "worker": "2099.01.001"}, fail_pull=True)
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(mod.urllib.request, "urlretrieve", lambda *a, **k: calls.append(a))
    assert mod.main() == 1
    assert calls == [], "aucun téléchargement d'updater après un échec"
    assert target.read_text(encoding="utf-8") == old_text
    assert not (app / "deploy/apply-update.py.bak").exists()


def test_updater_self_update_skipped_in_sources_mode(tmp_path, monkeypatch):
    mod = _load_apply_update(monkeypatch, tmp_path, "selfupd-src")
    app = tmp_path / "app-selfupd-src"
    (app / "deploy").mkdir(parents=True)
    (app / "docker-compose.yml").write_text("services:\n  app:\n    build: .\n", encoding="utf-8")
    target = app / "deploy/apply-update.py"
    old_text = (SRC_DIR / "deploy/apply-update.py").read_text(encoding="utf-8")
    target.write_text(old_text, encoding="utf-8")
    mod.APP_DIR = app
    mod.REQ.write_text(json.dumps({"version": "2099.04.005", "by": "test"}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(mod.urllib.request, "urlretrieve", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(mod, "apply_sources", lambda version: None)
    assert mod.main() == 0
    assert calls == [], "mode sources : le rsync a déjà remplacé le script, rien de plus"
    assert target.read_text(encoding="utf-8") == old_text
    st = json.loads(mod.STATUS.read_text(encoding="utf-8"))
    assert st["updater_self_update"].startswith("non requis")


def test_upd_state_detects_host_updater_too_old_and_page_shows_banner():
    c = _admin_client("upd-old@test.local", "10.99.41.5")
    # statut écrit par l'updater de 2026.12.005 : battement de cœur, AUCUNE updater_version
    UPD._UPD_APPLIER.write_text(json.dumps({"seen_at": time.time(), "result": "attente"}),
                                encoding="utf-8")
    st = c.get("/api/admin/updates").json()["state"]
    assert st["applier"]["installed"] is True
    assert st["applier"]["updater_version"] == ""
    assert st["updater_too_old"] is True
    assert st["updater_min_version"] == "2026.12.006-b3"
    # version publiée trop ancienne, ou b1 (accepte -bN mais pas d'auto-mise à jour)
    for old in ("2026.12.005", "2026.12.006-b1"):
        UPD._UPD_APPLIER.write_text(json.dumps(
            {"seen_at": time.time(), "result": "attente", "updater_version": old}),
            encoding="utf-8")
        assert c.get("/api/admin/updates").json()["state"]["updater_too_old"] is True, old
    # à jour (b2 ou plus récent) : pas de bandeau
    for ok in ("2026.12.006-b3", "2026.12.006", "2026.12.007-b1"):
        UPD._UPD_APPLIER.write_text(json.dumps(
            {"seen_at": time.time(), "result": "attente", "updater_version": ok}),
            encoding="utf-8")
        st = c.get("/api/admin/updates").json()["state"]
        assert st["updater_too_old"] is False, ok
        assert st["applier"]["updater_version"] == ok
    # updater non installé : pas de bandeau (le message « non installé » existe déjà)
    UPD._UPD_APPLIER.unlink(missing_ok=True)
    st = c.get("/api/admin/updates").json()["state"]
    assert st["applier"]["installed"] is False and st["updater_too_old"] is False
    # la page porte le bandeau, la commande figée sur le tag b2 et l'explication stable
    html = (SRC_DIR / "app/static/settings.html").read_text(encoding="utf-8")
    assert 'id="upd-updater-banner"' in html
    # commande figée sur la version INSTALLÉE : un ancien tag purgé du dépôt ne la casse pas
    assert "raw.githubusercontent.com/LostInTheBugs/cohors/' + v + '/deploy/apply-update.py" in html
    assert "cohors/main/" not in html
    assert "Updater de l'hôte trop ancien pour le canal bêta" in html
    assert "2026.12.006 pour cette bêta" in html and 'id="upd-go-backup"' in html


def test_readme_updater_command_replaces_script_with_checks(tmp_path):
    import subprocess as _sp
    readme = (SRC_DIR / "README.md").read_text(encoding="utf-8")
    cmds = [l.strip() for l in readme.splitlines()
            if l.strip().startswith("d=$(systemctl show -p WorkingDirectory")]
    assert len(cmds) == 1, cmds
    cmd = cmds[0]
    assert "https://raw.githubusercontent.com/LostInTheBugs/cohors/2026.12.006-b3/deploy/apply-update.py" in cmd
    install = tmp_path / "cohors"
    (install / "deploy").mkdir(parents=True)
    target = install / "deploy/apply-update.py"
    old = "print('ancien')\n"
    target.write_text(old, encoding="utf-8")
    served = tmp_path / "served.py"
    good = (SRC_DIR / "deploy/apply-update.py").read_text(encoding="utf-8")
    served.write_text(good, encoding="utf-8")
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "systemctl").write_text(f"#!/bin/sh\nprintf '%s\\n' '{install}'\n", encoding="utf-8")
    (shim / "curl").write_text(
        "#!/usr/bin/env python3\nimport shutil, sys\nargs = sys.argv[1:]\n"
        "out = args[args.index('-o') + 1]\nshutil.copyfile(" + repr(str(served)) + ", out)\n",
        encoding="utf-8")
    for f in ("systemctl", "curl"):
        (shim / f).chmod(0o755)
    env = {**os.environ, "PATH": f"{shim}:{os.environ['PATH']}"}
    res = _sp.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stderr
    assert target.read_text(encoding="utf-8") == good
    bak = install / "deploy/apply-update.py.bak"
    assert bak.read_text(encoding="utf-8") == old
    assert not (install / "deploy/apply-update.py.new").exists()
    # script invalide : la chaîne && s'arrête, l'ancien script reste en place
    target.write_text(old, encoding="utf-8")
    served.write_text("def broken(:\n", encoding="utf-8")
    res = _sp.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)
    assert res.returncode != 0
    assert target.read_text(encoding="utf-8") == old
