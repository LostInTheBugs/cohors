"""Cohors — loot council export: who wants which item, what it would bring them, for the in-game add-on.

The add-on cannot reach the site, so the officer pastes a text export before the raid (« CohorsLC2 »):

    CohorsLC2
    H|<généré (epoch)>|<seuil Héros/Mythe>|<guilde>
    U|<u1>|<nom affiché du compte (main)>
    P|<personnage>|<classe>|<u1 ou vide>|<pièces de tier>|<total>|<HEAD=315;NECK=320;…>|<objets reçus en 30 j>|<royaume slug>
    W|<item_id>|<u1>|<prio 0/1>|<gain BIS en % ou 0>|<iLvl minimal visé (piste Mythe/Héros/Champion)>

Lines are « | »-separated; names never contain « | » (stripped). One P line per active max-level
character (snapshot < 7 days), with the item level worn per slot so the add-on can compute the gain.
The last P field (v2026.10.048) is the raid loot received in the last 30 days (history imported from
the add-on) — an older add-on reads it as part of the slot list and ignores it.
CohorsLC2 (addon 1.17.0) adds the realm slug as the 9th P field: the character identity is
« royaume|nom », complete and canonical (app.core.identity). The add-on still reads CohorsLC1.

Transition: add-on 1.16.1 (still installed for many officers) only accepts an export whose first
line is « CohorsLC1 ». `council_export_lc1` produces that legacy text — the pre-1.17 format: P
lines without the realm field. Because an add-on 1.16.1 cannot tell two same-name characters on
two realms apart, any name present on more than one realm is NOT exported in LC1 (otherwise its
loot summary would attribute one character's wishlist to the other); the call returns the number
of characters left out so the page can say so.
"""
from __future__ import annotations

import json
import time

from app.core.db import _db, _db_lock
from app.core.identity import char_key, realm_slug
from app.core.util import CLASS_KEY_FR
from app.services.loothistory import counts as _loot_counts
from app.services.readiness import READY_MAX_AGE, READY_MIN_LEVEL, _tier, _track_ilvl, track_mins
from app.services.wishlist import _bis_by_user

LC_FORMAT = "CohorsLC2"
LC1_FORMAT = "CohorsLC1"


def _clean(s) -> str:
    return " ".join(str(s or "").replace("|", " ").replace(";", " ").replace("=", " ").split())[:60]


def _export_parts(guild: str = ""):
    """Tronc commun aux deux formats : (lignes d'en-tête H/U, personnages, lignes W)."""
    cutoff = time.time() - READY_MAX_AGE
    with _db_lock, _db() as conn:
        snaps = conn.execute(
            "SELECT realm, name, data FROM char_snapshots "
            "WHERE id IN (SELECT MAX(id) FROM char_snapshots GROUP BY realm, name) AND ts >= ?",
            (cutoff,)).fetchall()
        links = conn.execute("SELECT user_email, realm, name, display, is_main FROM char_links").fetchall()
        users = {r["email"]: (r["name"] or r["email"].split("@")[0]) for r in conn.execute(
            "SELECT email, name FROM users").fetchall()}
        wishes = conn.execute(
            "SELECT user_email, item_id, prio, track FROM wishlist WHERE item_id > 0 AND (kind IS NULL OR kind='item') "
            "ORDER BY item_id").fetchall()
        bis = _bis_by_user(conn)
        track = _track_ilvl(conn)
        tmins = track_mins(conn)
        got = _loot_counts(conn)
    # comptes : clé courte u1, u2… ; nom affiché = main déclaré, sinon nom du compte
    ukey: dict[str, str] = {}
    udisp: dict[str, str] = {}
    owner_of: dict[str, str] = {}
    for ln in sorted(links, key=lambda r: (not r["is_main"], r["name"] or "")):
        email = ln["user_email"]
        if email not in ukey:
            ukey[email] = f"u{len(ukey) + 1}"
        if ln["is_main"] or email not in udisp:
            udisp[email] = ln["display"] or (ln["name"] or "").title()
        owner_of[char_key(ln["name"], ln["realm"])] = email
    for w in wishes:                                   # comptes sans personnage lié mais avec une wishlist
        if w["user_email"] not in ukey:
            ukey[w["user_email"]] = f"u{len(ukey) + 1}"
            udisp[w["user_email"]] = users.get(w["user_email"], "")
    base = [f"H|{int(time.time())}|{track}|{_clean(guild)}"]
    for email, k in sorted(ukey.items(), key=lambda kv: int(kv[1][1:])):
        base.append(f"U|{k}|{_clean(udisp.get(email))}")
    players = []
    for sr in sorted(snaps, key=lambda r: r["name"]):
        try:
            d = json.loads(sr["data"]) or {}
        except (ValueError, TypeError):
            continue
        if (d.get("level") or 0) < READY_MIN_LEVEL:
            continue
        slots = []
        for it in d.get("items") or []:
            st, il = it.get("st"), it.get("ilvl")
            if st and il:
                slots.append(f"{st}={int(il)}")
        t = _tier(d, False) or {}
        realm = realm_slug(sr["realm"])
        email = owner_of.get(char_key(sr["name"], realm))
        name = _clean(sr["name"])
        cls = CLASS_KEY_FR.get(d.get("class") or "", "")
        uk = ukey.get(email, "") if email else ""
        got_n = got.get(char_key(sr["name"], realm), 0)
        players.append({
            "name": name, "realm": realm,
            "p2": "P|%s|%s|%s|%d|%d|%s|%d|%s" % (name, cls, uk, int(t.get("n") or 0),
                                                 int(t.get("of") or 0), ";".join(slots), got_n, realm),
            "p1": "P|%s|%s|%s|%d|%d|%s|%d" % (name, cls, uk, int(t.get("n") or 0),
                                             int(t.get("of") or 0), ";".join(slots), got_n),
        })
    wlines = []
    for w in wishes:
        b = (bis.get(w["user_email"]) or {}).get(int(w["item_id"]))
        wlines.append("W|%d|%s|%d|%s|%d" % (int(w["item_id"]), ukey[w["user_email"]], 1 if w["prio"] else 0,
                                            ("%.1f" % float(b.get("gain") or 0)) if b else "0",
                                            tmins.get(w["track"] or "myth", tmins["myth"])))
    return base, players, wlines


def council_export(guild: str = "") -> str:
    """Texte « CohorsLC2 » (voir le docstring du module)."""
    base, players, wlines = _export_parts(guild)
    lines = [LC_FORMAT] + base + [p["p2"] for p in players] + wlines
    return "\n".join(lines) + "\n"


def council_export_lc1(guild: str = "") -> tuple[str, int, list[str]]:
    """Export de transition « CohorsLC1 » pour les add-ons 1.16.1 restés en place.

    Renvoie (texte, nombre de personnages omis, noms omis). Un nom présent sur plusieurs royaumes
    n'est jamais exporté en LC1 : l'ancien add-on ne connaît pas les royaumes et confondrait les
    deux personnages (c'était le bug corrigé par CohorsLC2). Les lignes W restent : elles ne
    portent qu'un compte (u1, u2…), pas de nom de personnage.
    """
    base, players, wlines = _export_parts(guild)
    realms_by_name: dict[str, set[str]] = {}
    for p in players:
        realms_by_name.setdefault(p["name"].lower(), set()).add(p["realm"])
    dups = {n for n, rs in realms_by_name.items() if len(rs) > 1}
    kept = [p for p in players if p["name"].lower() not in dups]
    omitted = [p for p in players if p["name"].lower() in dups]
    lines = [LC1_FORMAT] + base + [p["p1"] for p in kept] + wlines
    return "\n".join(lines) + "\n", len(omitted), sorted({p["name"] for p in omitted})
