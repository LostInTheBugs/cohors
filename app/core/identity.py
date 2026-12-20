"""Cohors — identité canonique d'un personnage de guilde : « royaume-slug|nom ».

Un personnage est identifié par son ROYAUME et son NOM. Les deux sont normalisés ici, au même
endroit pour tous les composants (export loot, historique, wishlist, migration) :

- royaume : slug identique à celui de char_links / char_snapshots (celui de l'API Battle.net) :
  minuscules, accents ramenés à l'ASCII, apostrophes retirées, espaces → « - », seuls [a-z0-9-].
  « Conseil des Ombres » → « conseil-des-ombres », « Kirin Tor » → « kirin-tor »,
  « Chants éternels » → « chants-eternels ».
- nom : minuscules, accents CONSERVÉS (« Hÿpérion » et « Hypérïon » sont deux personnages).

La clé canonique est « royaume|nom ». Ancienne forme (sans royaume) : « nom » seul — lue et
résolue uniquement par migration / compatibilité, jamais devinée en cas d'ambiguïté.
"""
from __future__ import annotations

import re
import unicodedata

_FOLD_RE = re.compile(r"[^a-z0-9\s'-]")


def name_key(name) -> str:
    """Nom de personnage comparable : minuscules, accents conservés, sans espaces autour."""
    return str(name or "").strip().lower()


def realm_slug(realm) -> str:
    """Slug de royaume au format du site (et de l'API Battle.net)."""
    s = unicodedata.normalize("NFKD", str(realm or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace("'", "").replace("\u2019", "").replace("`", "")
    s = re.sub(r"\s+", "-", s.strip())
    s = _FOLD_RE.sub("", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s


def realm_token(realm) -> str:
    """Forme compacte d'un royaume pour comparer des formats différents (sans tirets)."""
    return realm_slug(realm).replace("-", "")


def char_key(name, realm="") -> str:
    """Clé canonique « royaume|nom » si le royaume est connu, sinon « nom » (ancien format)."""
    nm = name_key(name)
    rl = realm_slug(realm)
    return f"{rl}|{nm}" if rl else nm


def parse_key(key: str) -> tuple[str, str]:
    """« royaume|nom » → (royaume, nom) ; ancienne clé « nom » → ("", nom)."""
    k = str(key or "")
    if "|" in k:
        realm, name = k.split("|", 1)
        return realm, name
    return "", k


def split_who(who: str) -> tuple[str, str]:
    """« Nom-Royaume » (nom de personnage WoW : jamais de tiret dans le nom) → (nom, royaume)."""
    s = str(who or "")
    if "-" in s:
        name, realm = s.split("-", 1)
        return name, realm
    return s, ""
