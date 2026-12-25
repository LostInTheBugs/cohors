"""Tests du tableau de bord « Ce soir / À faire » (GET /api/me/today) et des clés i18n associées."""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cohors-today-test-")
os.environ["COOKIE_SECURE"] = "0"

import app.main as M  # noqa: E402
from app.services import today as TODAY  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(M.app)
SRC_DIR = Path(__file__).resolve().parent.parent
EN_ITEMS = [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 1, "gems": 0, "ilvl": 315}]
OK_ITEMS = [{"slot": "Tête", "st": "HEAD", "ench": True, "sock": 1, "gems": 1, "ilvl": 315}]


def setup_module():
    M._init_db()


def _make_user(email: str, name: str = ""):
    from app.security import hash_password
    with M._db_lock, M._db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO users (email, name, pwd, is_admin, role, lang, active, created)"
            " VALUES (?,?,?,0,'member','',1,?)",
            (email, name or email.split("@")[0], hash_password("test-pw-123"), time.time()))


def _client(email: str, ip: str, name: str = ""):
    _make_user(email, name)
    c = TestClient(M.app)
    r = c.post("/api/login", json={"email": email, "password": "test-pw-123"},
               headers={"X-Forwarded-For": ip})
    assert r.status_code == 200, r.text
    return c


def _cleanup(email: str, chars=()):
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM char_links WHERE user_email=?", (email,))
        conn.execute("DELETE FROM wishlist WHERE user_email=?", (email,))
        conn.execute("DELETE FROM profiles WHERE user_email=?", (email,))
        conn.execute("DELETE FROM sims WHERE user_email=?", (email,))
        conn.execute("DELETE FROM raid_signups WHERE user_email=?", (email,))
        conn.execute("DELETE FROM raids WHERE title LIKE 'TEST-TODAY%'")
        for realm, nm in chars:
            conn.execute("DELETE FROM char_snapshots WHERE realm=? AND name=?", (realm, nm))
            conn.execute("DELETE FROM craft_recipes WHERE lower(crafter)=lower(?)", (nm,))


def _link(email: str, realm: str, nm: str, display: str, is_main: int = 0):
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO char_links (user_email, realm, name, display, is_main, created)"
                     " VALUES (?,?,?,?,?,0)", (email, realm, nm, display, is_main))


def _snap(realm: str, nm: str, items, ts=None, level=90):
    ts = time.time() if ts is None else ts
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT OR REPLACE INTO char_snapshots (realm, name, day, ts, data) VALUES (?,?,?,?,?)",
                     (realm, nm, time.strftime("%Y-%m-%d", time.localtime(ts)), ts,
                      json.dumps({"class": "Mage", "level": level, "ilvl": 312, "items": items})))


def _raid(title: str, starts: float) -> int:
    with M._db_lock, M._db() as conn:
        cur = conn.execute("INSERT INTO raids (title, starts, duration_min, note, created_by, created)"
                           " VALUES (?,?,180,'','test',?)", (title, starts, time.time()))
        return int(cur.lastrowid)


def _fresh_sim(email: str, ts: float | None = None):
    ts = time.time() if ts is None else ts
    with M._db_lock, M._db() as conn:
        conn.execute("INSERT INTO sims (id, created, ip, iterations, status, input_hash, input_file, user_email)"
                     " VALUES (?,?,'127.0.0.1',1000,'done','h','f',?)", (f"sim-{email}-{ts}", ts, email))


def _clean_tables():
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM raids WHERE title LIKE 'TEST-TODAY%'")
        conn.execute("DELETE FROM craft_recipes WHERE item_id BETWEEN 990001 AND 990099")
        conn.execute("DELETE FROM wishlist WHERE item_id BETWEEN 990001 AND 990099")


def test_today_requires_auth():
    assert client.get("/api/me/today").status_code == 401


def test_today_without_linked_char_returns_only_link_char():
    email = "today-link@test.local"
    try:
        _fresh_sim(email)
        c = _client(email, "10.99.70.1", name="Fred")
        d = c.get("/api/me/today").json()
        assert d["greeting_name"] == "Fred"
        assert d["next_raid"] is None
        assert len(d["actions"]) == 1
        a = d["actions"][0]
        assert (a["kind"], a["severity"], a["text_key"]) == ("link_char", "warn", "link_char")
        assert a["cta"] == {"label_key": "cta_link", "href": "/mespersos"}
        assert d["next_raid"] is None
    finally:
        _cleanup(email)


def test_today_contract_and_all_ready_when_everything_is_fine():
    email = "today-ok@test.local"
    nm = "todayokchar"
    try:
        _link(email, "hyjal", nm, "Todayokchar", 1)
        _snap("hyjal", nm, OK_ITEMS)
        _fresh_sim(email)
        rid = _raid("TEST-TODAY raid calme", time.time() + 3 * 86400)
        c = _client(email, "10.99.70.2")
        assert c.post(f"/api/raids/{rid}/signup", json={"status": "yes"}).status_code == 200
        d = c.get("/api/me/today").json()
        assert set(d.keys()) == {"greeting_name", "next_raid", "actions"}
        nr = d["next_raid"]
        assert set(nr.keys()) == {"id", "source", "title", "starts", "instance", "imported_at", "my_status"}
        assert nr["source"] == "site" and nr["id"] == rid and nr["title"] == "TEST-TODAY raid calme"
        assert nr["instance"] is None and nr["my_status"] == "yes"
        assert len(d["actions"]) == 1 and d["actions"][0]["kind"] == "all_ready"
        assert d["actions"][0]["text_key"] == "all_ready"
        assert d["actions"][0]["cta"] is None
    finally:
        _cleanup(email, [("hyjal", nm)])


def test_today_no_raid_and_nothing_to_do_says_no_raid():
    email = "today-noraid@test.local"
    nm = "todaynoraid"
    try:
        _link(email, "hyjal", nm, "Todaynoraid", 1)
        _snap("hyjal", nm, OK_ITEMS)
        _fresh_sim(email)
        c = _client(email, "10.99.70.3")
        d = c.get("/api/me/today").json()
        assert d["next_raid"] is None
        assert [(a["kind"], a["text_key"], a["severity"]) for a in d["actions"]] == [
            ("no_raid", "no_raid", "info")]
    finally:
        _cleanup(email, [("hyjal", nm)])


def test_today_action_priority_order_and_signup_status():
    email = "today-order@test.local"
    nm = "todayorder"
    try:
        _link(email, "hyjal", nm, "Todayorder", 1)
        _snap("hyjal", nm, EN_ITEMS)                      # not_ready (ench + sock)
        # aucun profil / sim → sim_never (warn)
        with M._db_lock, M._db() as conn:
            conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, mats, updated)"
                         " VALUES ('ArtisanA','hyjal','Couture','Objet Test',990001,'[]',0)")
            conn.execute("INSERT INTO wishlist (user_email, item_id, name, added, kind, prio)"
                         " VALUES (?,990001,'Objet Test',?, 'item', 0)", (email, time.time()))
        rid = _raid("TEST-TODAY raid prioritaire", time.time() + 3600)
        c = _client(email, "10.99.70.4")
        d = c.get("/api/me/today").json()
        assert d["next_raid"]["my_status"] == "none"
        kinds = [a["kind"] for a in d["actions"]]
        assert kinds == ["not_signed", "not_ready", "sim_stale", "craftable"], kinds
        sev = [a["severity"] for a in d["actions"]]
        assert sev == ["urgent", "warn", "warn", "info"]
        assert d["actions"][0]["text_key"] == "not_signed"
        assert d["actions"][0]["params"] == {"title": "TEST-TODAY raid prioritaire"}
        assert d["actions"][0]["cta"] == {"label_key": "cta_signup", "href": "/calendar"}
        assert d["actions"][1]["text_key"] == "not_ready"
        assert d["actions"][1]["params"] == {"name": "Todayorder", "ench": 1, "sock": 1}
        assert d["actions"][2]["text_key"] == "sim_never"
        assert d["actions"][3]["text_key"] == "craftable"
        assert d["actions"][3]["params"] == {"item": "Objet Test", "crafter": "ArtisanA"}
        assert d["actions"][3]["cta"] == {"label_key": "cta_craft", "href": "/commandes"}
        # réponse « yes » → l'action urgente disparaît, my_status passe à yes
        assert c.post(f"/api/raids/{rid}/signup", json={"status": "yes"}).status_code == 200
        d2 = c.get("/api/me/today").json()
        assert d2["next_raid"]["my_status"] == "yes"
        assert "not_signed" not in [a["kind"] for a in d2["actions"]]
        # « maybe » puis « no » : pas d'action not_signed non plus
        for st in ("maybe", "no"):
            c.post(f"/api/raids/{rid}/signup", json={"status": st})
            dd = c.get("/api/me/today").json()
            assert dd["next_raid"]["my_status"] == st
            assert "not_signed" not in [a["kind"] for a in dd["actions"]]
    finally:
        _cleanup(email, [("hyjal", nm)])
        _clean_tables()


def test_today_not_ready_limited_to_two_lines_plus_more():
    email = "today-many@test.local"
    chars = [("hyjal", f"todaymany{i}") for i in range(4)]
    try:
        for i, (realm, nm) in enumerate(chars):
            _link(email, realm, nm, f"Many{i}", 1 if i == 0 else 0)
            _snap(realm, nm, EN_ITEMS)
        _fresh_sim(email)
        c = _client(email, "10.99.70.5")
        d = c.get("/api/me/today").json()
        nr = [a for a in d["actions"] if a["kind"] == "not_ready"]
        more = [a for a in d["actions"] if a["kind"] == "not_ready_more"]
        assert len(nr) == TODAY.NOT_READY_MAX == 2
        assert len(more) == 1 and more[0]["params"] == {"count": 2}
        assert more[0]["text_key"] == "not_ready_more"
        assert more[0]["severity"] == "warn"
        assert d["actions"][-1]["kind"] == "not_ready_more"    # aucune action info ici
    finally:
        _cleanup(email, chars)


def test_today_not_ready_text_key_variants_ench_only_and_sock_only():
    email = "today-variant@test.local"
    nm1, nm2 = "todayvarone", "todayvartwo"
    try:
        _link(email, "hyjal", nm1, "Varone", 1)
        _link(email, "hyjal", nm2, "Vartwo", 0)
        _snap("hyjal", nm1, [{"slot": "Tête", "st": "HEAD", "ench": False, "sock": 0, "gems": 0, "ilvl": 315}])
        _snap("hyjal", nm2, [{"slot": "Tête", "st": "HEAD", "ench": True, "sock": 1, "gems": 0, "ilvl": 315}])
        _fresh_sim(email)
        c = _client(email, "10.99.70.6")
        d = c.get("/api/me/today").json()
        by_name = {a["params"].get("name"): a for a in d["actions"] if a["kind"] == "not_ready"}
        assert by_name["Varone"]["text_key"] == "not_ready_ench"
        assert by_name["Varone"]["params"] == {"name": "Varone", "ench": 1, "sock": 0}
        assert by_name["Vartwo"]["text_key"] == "not_ready_sock"
        assert by_name["Vartwo"]["params"] == {"name": "Vartwo", "ench": 0, "sock": 1}
    finally:
        _cleanup(email, [("hyjal", nm1), ("hyjal", nm2)])


def test_today_sim_stale_after_seven_days():
    email = "today-sim@test.local"
    nm = "todaysimchar"
    try:
        _link(email, "hyjal", nm, "Todaysimchar", 1)
        _snap("hyjal", nm, OK_ITEMS)
        c = _client(email, "10.99.70.7")
        _fresh_sim(email, time.time() - (TODAY.SIM_STALE_DAYS + 2) * 86400)
        d = c.get("/api/me/today").json()
        sim = [a for a in d["actions"] if a["kind"] == "sim_stale"]
        assert len(sim) == 1 and sim[0]["text_key"] == "sim_stale"
        assert sim[0]["params"] == {"days": TODAY.SIM_STALE_DAYS + 2}
        assert sim[0]["cta"] == {"label_key": "cta_simulator", "href": "/"}
        # un profil enregistré récent suffit à retirer l'action
        with M._db_lock, M._db() as conn:
            conn.execute("INSERT INTO profiles (user_email, user_name, name, input, shared, created, updated)"
                         " VALUES (?, 'x', 'p', 'x', 0, ?, ?)", (email, time.time(), time.time()))
        d2 = c.get("/api/me/today").json()
        assert not [a for a in d2["actions"] if a["kind"] == "sim_stale"]
    finally:
        _cleanup(email, [("hyjal", nm)])


def test_today_craftable_skips_my_own_characters_and_caps_at_two():
    email = "today-craft@test.local"
    nm = "todaycraftchar"
    try:
        _link(email, "hyjal", nm, "Todaycraftchar", 1)
        _snap("hyjal", nm, OK_ITEMS)
        _fresh_sim(email)
        with M._db_lock, M._db() as conn:
            conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, mats, updated)"
                         " VALUES (?, 'hyjal', 'Couture', 'Mon propre objet', 990010, '[]', 0)", (nm,))
            conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, mats, updated)"
                         " VALUES ('ArtisanB','hyjal','Couture','Objet B',990011,'[]',0)")
            conn.execute("INSERT INTO craft_recipes (crafter, realm, profession, item, item_id, mats, updated)"
                         " VALUES ('ArtisanC','hyjal','Forge','Objet C',990012,'[]',0)")
            for iid, label in ((990010, "Mon propre objet"), (990011, "Objet B"), (990012, "Objet C")):
                conn.execute("INSERT INTO wishlist (user_email, item_id, name, added, kind, prio)"
                             " VALUES (?,?,?,?, 'item', 0)", (email, iid, label, time.time()))
        c = _client(email, "10.99.70.8")
        d = c.get("/api/me/today").json()
        cr = [a for a in d["actions"] if a["kind"] == "craftable"]
        assert len(cr) == TODAY.CRAFTABLE_MAX == 2
        assert all(a["params"]["item"] != "Mon propre objet" for a in cr)
        assert {a["params"]["item"] for a in cr} == {"Objet B", "Objet C"}
    finally:
        _cleanup(email, [("hyjal", nm)])
        _clean_tables()


def _game_calendar(events, meta=None):
    with M._db_lock, M._db() as conn:
        conn.execute("DELETE FROM gcal_import")
        conn.execute("DELETE FROM gcal_meta WHERE event_key LIKE 'id:77%'")
        if events is not None:
            conn.execute("INSERT INTO gcal_import (id, ts, player, data) VALUES (1,?,?,?)",
                         (time.time(), "test", json.dumps({"events": events})))
        for key, data in (meta or {}).items():
            conn.execute("INSERT INTO gcal_meta (event_key, data) VALUES (?,?)", (key, json.dumps(data)))


def test_today_reads_the_in_game_calendar():
    """Vécu (lotp, 25/12/2026) : raids tenus dans le calendrier du jeu seulement → « Aucun raid prévu »."""
    email, other, nm = "today-game@test.local", "today-game2@test.local", "todaygamechar"
    soon = time.time() + 3 * 86400

    def ev(inv, **kw):
        return {"id": 7701, "title": "Raid", "type": 0, "ts": soon, "inv": inv, **kw}
    try:
        _link(email, "chants-eternels", nm, "Todaygamechar", 1)
        _fresh_sim(email)
        c = _client(email, "10.99.70.31")

        def today():
            return c.get("/api/me/today").json()
        # invité, sans réponse : action urgente, sans bouton d'inscription (id nul)
        _game_calendar([{"id": 7700, "title": "Sortie", "type": 4, "ts": soon - 86400, "inv": []},
                        ev([{"n": "Todaygamechar", "s": 0}])])
        d = today()
        assert d["next_raid"]["source"] == "game" and d["next_raid"]["id"] is None
        assert d["next_raid"]["title"] == "Raid" and d["next_raid"]["my_status"] == "none"
        assert d["actions"][0]["kind"] == "not_signed_game" and d["actions"][0]["cta"]["href"] == "/calendar"
        # réponses du jeu, nom avec royaume (accents, espaces retirés par le client)
        for s, want in ((1, "yes"), (3, "yes"), (2, "no"), (8, "maybe")):
            _game_calendar([ev([{"n": "Todaygamechar-Chantséternels", "s": s}])])
            assert today()["next_raid"]["my_status"] == want
        assert today()["actions"][0]["kind"] == "all_ready"
        # un homonyme d'un autre royaume n'est pas moi
        _game_calendar([ev([{"n": "Todaygamechar-Hyjal", "s": 1}])])
        d = today()
        assert d["next_raid"]["my_status"] == "not_invited"
        assert all(a["kind"] != "not_signed_game" for a in d["actions"])
        # réponse forcée par un officier
        _game_calendar([ev([{"n": "Todaygamechar", "s": 0}])], {"id:7701": {"ovr": {"Todaygamechar": "ok"}}})
        assert today()["next_raid"]["my_status"] == "yes"
        # nom sans royaume porté aussi par un autre compte : jamais attribué au hasard
        _link(other, "hyjal", nm, "Todaygamechar", 1)
        _game_calendar([ev([{"n": "Todaygamechar", "s": 1}])])
        assert today()["next_raid"]["my_status"] == "not_invited"
        _cleanup(other)
        # même soirée sur le site : le raid du site prime ; soirée du jeu plus proche : c'est elle
        rid = _raid("TEST-TODAY meme soir", soon + 600)
        assert today()["next_raid"]["id"] == rid
        _cleanup("nobody@test.local")
        _raid("TEST-TODAY plus tard", soon + 5 * 86400)
        assert today()["next_raid"]["source"] == "game"
        # raid passé, import illisible : aucun raid, aucune erreur
        _cleanup("nobody@test.local")
        _game_calendar([ev([], ts=time.time() - 4 * 3600)])
        assert today()["next_raid"] is None
        with M._db_lock, M._db() as conn:
            conn.execute("UPDATE gcal_import SET data='{'")
        assert today()["next_raid"] is None
    finally:
        _game_calendar(None)
        _cleanup(email)
        _cleanup(other)


def test_today_in_game_raid_without_linked_character():
    email = "today-game3@test.local"
    try:
        _game_calendar([{"id": 7701, "title": "Raid", "type": 0, "ts": time.time() + 86400, "inv": []}])
        d = _client(email, "10.99.70.32").get("/api/me/today").json()
        assert d["next_raid"]["my_status"] == "unknown" and d["actions"][0]["kind"] == "link_char"
    finally:
        _game_calendar(None)
        _cleanup(email)


def _parse_today_table(src: str) -> dict:
    m = re.search(r"const TODAY = \{(.*?)\n  \};", src, re.S)
    assert m, "table TODAY introuvable dans i18n.js"
    out = {}
    for line in m.group(1).splitlines():
        line = line.strip().rstrip(",")
        if not line.startswith('"'):
            continue
        km = re.match(r'^"([^"]+)":\s*\{\s*"fr":\s*"([^"]*)",\s*"en":\s*"([^"]*)"\s*\}$', line)
        assert km, f"ligne TODAY non conforme : {line}"
        out[km.group(1)] = (km.group(2), km.group(3))
    return out


def test_today_i18n_keys_exist_in_french_and_english():
    src = (SRC_DIR / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
    table = _parse_today_table(src)
    # chaque clé produite par l'API existe en FR et EN
    for key in TODAY.TEXT_KEYS + TODAY.LABEL_KEYS:
        assert key in table, f"clé absente de i18n.js : {key}"
        fr, en = table[key]
        assert fr.strip() and en.strip(), f"traduction vide pour {key}"
        assert fr != en, f"FR et EN identiques pour {key}"
    # et toute la table est complète (clés d'affichage comprises)
    for key, (fr, en) in table.items():
        assert fr.strip() and en.strip(), key
    # paramètres : chaque {param} utilisé figure dans le texte FR et EN
    assert "{title}" in table["not_signed"][0] and "{title}" in table["not_signed"][1]
    assert "{name}" in table["not_ready"][0] and "{count}" in table["not_ready_more"][1]
    # les deux libellés statiques de la carte sont dans DICT
    for label in ("🌙 Ce soir / À faire", "Prochain raid"):
        assert f'"{label}":' in src
