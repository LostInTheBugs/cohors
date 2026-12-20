"""Cohors — personal evening dashboard (« Ce soir / À faire »): next raid, my sign-up, characters to
prepare, stale SimC profile, wishlist items a guild crafter can make. One call, no external network
(char_snapshots only, like readiness)."""
from __future__ import annotations

import time

from app.services.readiness import mine_todo

SIM_STALE_DAYS = 7                  # profil SimC / dernière simulation plus vieux que 7 jours
SIM_STALE_AGE = SIM_STALE_DAYS * 86400.0
NOT_READY_MAX = 2                   # lignes de personnages à préparer (puis « +N autres »)
CRAFTABLE_MAX = 2                   # lignes d'objets fabricables par la guilde
RAID_GRACE = 7200.0                 # même tolérance que /api/raids : un raid commencé reste le prochain

# Toutes les clés i18n produites par l'endpoint (vérifiées FR + EN par tests/test_today.py).
TEXT_KEYS = ("link_char", "not_signed", "not_ready", "not_ready_ench", "not_ready_sock",
             "not_ready_more", "sim_stale", "sim_never", "craftable", "all_ready", "no_raid")
LABEL_KEYS = ("cta_signup", "cta_readiness", "cta_simulator", "cta_craft", "cta_link", "cta_raid")


def _act(kind: str, severity: str, text_key: str, params: dict, label_key: str | None,
         href: str | None) -> dict:
    return {"kind": kind, "severity": severity, "text_key": text_key, "params": params or {},
            "cta": ({"label_key": label_key, "href": href} if label_key else None)}


def _last_sim_ts(conn, email: str) -> float | None:
    """Date du profil SimC le plus récent du compte : profil enregistré (profiles.updated) ou dernière
    simulation réussie (sims.created). None si aucun."""
    p = conn.execute("SELECT MAX(updated) AS t FROM profiles WHERE user_email=?", (email,)).fetchone()["t"]
    s = conn.execute("SELECT MAX(created) AS t FROM sims WHERE user_email=? AND status='done'",
                     (email,)).fetchone()["t"]
    vals = [float(x) for x in (p, s) if x]
    return max(vals) if vals else None


def _craftable(conn, email: str, my_names: set[str]) -> list:
    """Objets de ma wishlist (kind='item') qu'un artisan de la guilde sait fabriquer (craft_recipes),
    hors personnages liés à mon compte ; 1 ligne par objet, au plus CRAFTABLE_MAX."""
    rows = conn.execute(
        "SELECT w.item_id AS item_id, w.name AS item, c.crafter AS crafter "
        "FROM wishlist w JOIN craft_recipes c ON c.item_id = w.item_id "
        "WHERE w.user_email=? AND w.kind='item' AND w.item_id > 0 "
        "ORDER BY w.prio DESC, w.added, lower(c.crafter)", (email,)).fetchall()
    picked, seen = [], set()
    for r in rows:
        if r["item_id"] in seen or (r["crafter"] or "").strip().lower() in my_names:
            continue
        seen.add(r["item_id"])
        picked.append(r)
        if len(picked) >= CRAFTABLE_MAX:
            break
    return picked


def build_today(conn, user: dict, now: float | None = None) -> dict:
    """Charge utile de GET /api/me/today. `conn` est une connexion SQLite ouverte (lecture seule)."""
    now = time.time() if now is None else now
    email = user["email"]
    name = ((user.get("name") or "").strip() or (email or "").split("@")[0])

    links = [dict(r) for r in conn.execute(
        "SELECT realm, name, display, is_main FROM char_links WHERE user_email=? "
        "ORDER BY is_main DESC, display COLLATE NOCASE", (email,)).fetchall()]

    raid = conn.execute(
        "SELECT id, title, starts FROM raids WHERE starts >= ? ORDER BY starts LIMIT 1",
        (now - RAID_GRACE,)).fetchone()
    my_status = "none"
    next_raid = None
    if raid is not None:
        srow = conn.execute("SELECT status FROM raid_signups WHERE raid_id=? AND user_email=?",
                            (raid["id"], email)).fetchone()
        st = ((srow["status"] if srow else "") or "").strip().lower()
        if st in ("yes", "no", "maybe"):
            my_status = st
        # pas de colonne « instance » dans raids : le champ reste null (voir rapport)
        next_raid = {"id": raid["id"], "title": raid["title"] or "", "starts": raid["starts"],
                     "instance": None, "my_status": my_status}

    if not links:
        return {"greeting_name": name, "next_raid": next_raid,
                "actions": [_act("link_char", "warn", "link_char", {}, "cta_link", "/mespersos")]}

    urgent: list[dict] = []
    warn: list[dict] = []
    info: list[dict] = []

    if next_raid is not None and my_status == "none":
        urgent.append(_act("not_signed", "urgent", "not_signed",
                           {"title": next_raid["title"]}, "cta_signup", "/calendar"))

    todo = mine_todo(conn, email, False)["chars"]
    for c in todo[:NOT_READY_MAX]:
        ench, sock = len(c["missing_enchants"]), c["empty_sockets"]
        key = "not_ready" if (ench and sock) else ("not_ready_ench" if ench else "not_ready_sock")
        warn.append(_act("not_ready", "warn", key, {"name": c["name"], "ench": ench, "sock": sock},
                         "cta_readiness", "/readiness"))
    extra = len(todo) - NOT_READY_MAX
    if extra > 0:
        warn.append(_act("not_ready_more", "warn", "not_ready_more", {"count": extra},
                         "cta_readiness", "/readiness"))

    last = _last_sim_ts(conn, email)
    if last is None:
        warn.append(_act("sim_stale", "warn", "sim_never", {}, "cta_simulator", "/"))
    elif now - last > SIM_STALE_AGE:
        warn.append(_act("sim_stale", "warn", "sim_stale", {"days": int((now - last) // 86400)},
                         "cta_simulator", "/"))

    my_names = {(l["name"] or "").strip().lower() for l in links}
    for r in _craftable(conn, email, my_names):
        info.append(_act("craftable", "info", "craftable",
                         {"item": r["item"], "crafter": r["crafter"] or ""}, "cta_craft", "/commandes"))

    actions = urgent + warn + info
    if not actions:
        key = "all_ready" if next_raid is not None else "no_raid"
        actions = [_act(key, "info", key, {}, None, None)]
    return {"greeting_name": name, "next_raid": next_raid, "actions": actions}
