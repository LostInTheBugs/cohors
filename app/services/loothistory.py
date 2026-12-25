"""Cohors — raid loot history, noted in game by the add-on and imported by an officer.

The add-on cannot reach the site: at the end of the evening the officer clicks « Soirée » (Loot tab)
and pastes the text it writes (« CohorsLOOT1 ») on the Calendar page:

    CohorsLOOT1
    L|<epoch>|<item_id>|<personnage (Nom ou Nom-Royaume)>|<encounterID>|<nom de l'objet>

The add-on keeps its last 300 entries, so importing twice is harmless: a line already known (same
instant, same item, same character) is skipped. Characters are keyed by their COMPLETE identity:
realm slug + name, lower case, accents kept (« royaume|nom », voir app.core.identity). An old line
with a name but no realm is associated only when exactly one character of that name is known;
with several candidates it is kept and marked ambiguous (ambig=1), never attributed by guessing.
The complete key lives in `ckey`; `char` keeps the bare name read by versions up to 2026.12.005, so a
rollback to one of them still finds the whole history.
"""
from __future__ import annotations

import json
import time

from app.core.db import _db, _db_lock
from app.core.identity import char_key, name_key, realm_slug, split_who
from app.core.schema import free_loot_at

LH_FORMAT = "CohorsLOOT1"
LH_DAYS = 30                 # « a eu N objets ces 30 derniers jours »
LH_MAX_LINES = 2000
LH_MAX_AGE = 365 * 86400     # une ligne plus vieille d'un an est refusée (horloge ou texte faux)


def _clean(s, n=80) -> str:
    return " ".join(str(s or "").replace("|", " ").split())[:n]


def _known_realms(conn, name: str) -> list[str]:
    """Royaumes (slugs) des personnages connus portant ce nom (liens + snapshots)."""
    nm = name_key(name)
    out: set = set()
    for table in ("char_links", "char_snapshots"):
        for r in conn.execute(f"SELECT DISTINCT realm FROM {table} WHERE name=?", (nm,)).fetchall():
            rl = realm_slug(r["realm"])
            if rl:
                out.add(rl)
    return sorted(out)


def _resolve(conn, name: str, realm: str = "") -> tuple[str, int]:
    """→ (royaume slug, ambigu) : royaume fourni tel quel ; sinon résolution par les persos connus
    (un seul → associé ; plusieurs → ambigu, jamais deviné)."""
    rl = realm_slug(realm)
    if rl:
        return rl, 0
    known = _known_realms(conn, name)
    if len(known) == 1:
        return known[0], 0
    return "", (1 if len(known) > 1 else 0)


def parse(text: str):
    """→ (lignes valides, nombre de lignes illisibles) ; ValueError si ce n'est pas un export."""
    # un texte passé par un champ du jeu peut avoir ses « | » doublés
    lines = [ln.strip() for ln in str(text or "").replace("||", "|").splitlines() if ln.strip()]
    if not lines or lines[0] != LH_FORMAT:
        raise ValueError(f"en-tête « {LH_FORMAT} » introuvable — colle tout le texte de l'addon (onglet Loot → « Soirée »)")
    now = time.time()
    rows, bad = [], 0
    for ln in lines[1:LH_MAX_LINES + 1]:
        parts = ln.split("|")
        try:
            if parts[0] != "L" or len(parts) < 5:
                raise ValueError
            at, iid, who = float(parts[1]), int(parts[2]), parts[3]
            enc = int(parts[4] or 0)
        except (ValueError, IndexError):
            bad += 1
            continue
        nm_raw, realm_raw = split_who(who)
        nm = name_key(nm_raw)
        key = char_key(nm_raw, realm_raw)
        if iid <= 0 or not nm or at > now + 3600 or at < now - LH_MAX_AGE:
            bad += 1
            continue
        rows.append({"at": at, "item_id": iid, "char": key, "name": _clean(nm_raw, 40),
                     "realm": realm_slug(realm_raw),
                     "item_name": _clean(parts[5] if len(parts) > 5 else ""), "encounter": enc})
    return rows, bad


LH_POST_MAX = 30          # lignes au plus dans le message Discord


def import_text(text: str, by: str) -> dict:
    """Importe le texte de l'addon. Les objets NOUVEAUX qui étaient dans la wishlist du compte qui les
    a reçus valent une notification au joueur (« retire-le de ta wishlist ? »). Renvoie aussi les
    nouvelles lignes (`new`, avec `wish` / `prio`) pour le message Discord."""
    rows, bad = parse(text)
    new = []
    now = time.time()
    with _db_lock, _db() as conn:
        for r in rows:
            realm, ambig = (r["realm"], 0) if r["realm"] else _resolve(conn, r["name"], "")
            key = char_key(r["name"], realm) if realm else name_key(r["name"])
            bare = name_key(r["name"])
            if conn.execute("SELECT 1 FROM loot_history WHERE at >= ? AND at < ? AND item_id=? AND char=? AND ckey=?",
                            (r["at"], r["at"] + 0.06, r["item_id"], bare, key)).fetchone():
                continue
            conn.execute(
                "INSERT INTO loot_history (at, item_id, char, name, item_name, encounter, added_by, added, realm, ambig, ckey) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (free_loot_at(conn, r["at"], r["item_id"], bare), r["item_id"], bare, r["name"], r["item_name"],
                 r["encounter"], by, now, realm, ambig, key))
            new.append({**r, "char": key, "realm": realm, "ambig": ambig})
        owner = {char_key(x["name"], x["realm"]): x["user_email"] for x in conn.execute(
            "SELECT name, realm, user_email FROM char_links").fetchall()}
        wish = {(x["user_email"], int(x["item_id"])): bool(x["prio"]) for x in conn.execute(
            "SELECT user_email, item_id, prio FROM wishlist WHERE item_id > 0 AND (kind IS NULL OR kind='item')").fetchall()}
        for r in new:
            email = owner.get(r["char"])
            r["wish"] = email is not None and (email, r["item_id"]) in wish
            r["prio"] = bool(r["wish"] and wish[(email, r["item_id"])])
            if r["wish"]:
                conn.execute("INSERT INTO notifs (email, kind, data, created) VALUES (?,?,?,?)",
                             (email, "loot", json.dumps({"item": r["item_name"], "item_id": r["item_id"],
                                                         "who": r["name"], "at": r["at"]}, ensure_ascii=False), now))
    return {"ok": True, "added": len(new), "known": len(rows) - len(new), "bad": bad,
            "wished": sum(1 for r in new if r["wish"]), "new": new}


def loot_embed(new: list, guild: str = "la guilde", link: str = "", color: int = 0xDFA55A) -> dict:
    """Embed Discord du butin importé : une ligne par objet, ⭐ / 🎯 quand il était en wishlist."""
    rows = sorted(new, key=lambda r: (r["at"], r["name"].lower()))
    days = sorted({time.strftime("%d/%m", time.localtime(r["at"])) for r in rows})
    lines = []
    for r in rows[:LH_POST_MAX]:
        tag = " — ⭐ prio wishlist" if r.get("prio") else (" — 🎯 wishlist" if r.get("wish") else "")
        lines.append(f"**{r['name']}** · {r['item_name'] or ('objet ' + str(r['item_id']))}{tag}")
    if len(rows) > LH_POST_MAX:
        lines.append(f"_… et {len(rows) - LH_POST_MAX} autre(s)._")
    fields, cur = [], ""
    for ln in lines:                       # champs Discord : 1 024 caractères au plus
        if cur and len(cur) + 1 + len(ln) > 1024:
            fields.append(cur)
            cur = ""
        cur = (cur + "\n" + ln) if cur else ln[:1024]
    if cur:
        fields.append(cur)
    nwish = sum(1 for r in rows if r.get("wish"))
    desc = f"{len(rows)} objet(s) reçu(s)" + (f", dont {nwish} en wishlist 🎯" if nwish else "") + "."
    if link:
        desc += f"\n👉 [Calendrier et historique]({link})"
    return {"title": "🎁 Butin du raid" + (f" — {', '.join(days)}" if days else ""), "description": desc,
            "color": color,
            "fields": [{"name": "Qui a reçu quoi" if i == 0 else "\u200b", "value": v} for i, v in enumerate(fields[:5])],
            "footer": {"text": f"{guild} · noté par l'addon Cohors"}}


def counts(conn, days: int = LH_DAYS) -> dict:
    """{clé canonique « royaume|nom » : objets reçus sur la période} (lignes ambiguës exclues)."""
    since = time.time() - days * 86400
    return {r["ckey"]: int(r["n"]) for r in conn.execute(
        "SELECT ckey, COUNT(*) AS n FROM loot_history WHERE at >= ? AND ambig=0 GROUP BY ckey", (since,)).fetchall()}


def for_char(name: str, days: int = 90, limit: int = 50, realm: str = "") -> list:
    since = time.time() - days * 86400
    with _db_lock, _db() as conn:
        key = char_key(name, realm) if realm_slug(realm) else None
        if not key:
            rl, ambig = _resolve(conn, name, "")
            key = char_key(name, rl) if (rl and not ambig) else name_key(name)
        rows = conn.execute(
            "SELECT at, item_id, item_name FROM loot_history WHERE ckey=? AND at >= ? AND ambig=0 "
            "ORDER BY at DESC LIMIT ?", (key, since, limit)).fetchall()
    return [dict(r) for r in rows]


def received(conn, chars, item_ids, days: int = 90) -> dict:
    """{item_id : [{name, at}]} — objets reçus par ces persos (wishlist : « 🎁 reçu le … »).
    `chars` : liste de couples (royaume, nom) ou de dicts {realm, name} ou de noms seuls."""
    keys: set = set()
    for c in chars:
        if isinstance(c, dict):
            realm, name = c.get("realm") or "", c.get("name") or ""
        elif isinstance(c, (tuple, list)) and len(c) == 2:
            realm, name = c[0] or "", c[1] or ""
        else:
            realm, name = "", c
        if not name:
            continue
        if realm_slug(realm):
            keys.add(char_key(name, realm))
        else:
            rl, ambig = _resolve(conn, name, "")
            keys.add(char_key(name, rl) if (rl and not ambig) else name_key(name))
    ids = sorted({int(i) for i in item_ids if i and int(i) > 0})
    if not keys or not ids:
        return {}
    since = time.time() - days * 86400
    out: dict = {}
    klist = sorted(keys)
    q = ("SELECT at, item_id, name FROM loot_history WHERE at >= ? AND ambig=0 AND ckey IN (%s) "
         "AND item_id IN (%s) ORDER BY at DESC" % (",".join("?" * len(klist)), ",".join("?" * len(ids))))
    for r in conn.execute(q, (since, *klist, *ids)).fetchall():
        out.setdefault(int(r["item_id"]), []).append({"name": r["name"], "at": r["at"]})
    return out
