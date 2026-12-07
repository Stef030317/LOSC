#!/usr/bin/env python3
"""
Met à jour data.json (calendrier, scores, classement) du LOSC Lille.
Compétitions suivies : Ligue 1, Ligue des Champions, Coupe de France
(et Trophée des Champions / matchs amicaux s'ils apparaissent).

Sources, essayées dans cet ordre (on passe à la suivante si une source échoue) :
  1. Foot Direct  : page publique de l'équipe sur foot-direct.com. Reconstruit tout
                    le calendrier (matchs joués + à venir, dates, heures, scores) ;
                    la compétition de chaque match est lue sur sa page de match.
  2. TheSportsDB  : API gratuite (clé publique "123"). Complète uniquement les
                    scores manquants des matchs passés de Ligue 1.

Les classements de la Ligue 1 et de la Ligue des Champions (phase de ligue)
sont lus à chaque exécution sur foot-direct.com.

Remarque : le site de la FFF (epreuves.fff.fr) ne couvre ni la Ligue 1 (gérée par
la LFP) ni la Ligue des Champions (UEFA) ; il n'est donc pas utilisé ici.

Garde-fous : si une source est en panne ou renvoie trop peu de matchs,
le fichier n'est PAS modifié (la page garde les dernières données valides).

Usage local :  python scripts/update_data.py
"""
import html as htmllib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date as Date
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------- réglages
ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data.json"
TZ = ZoneInfo("Europe/Paris")
SAISON = int(os.environ.get("SAISON", "2026"))  # 2026 = saison 2026-2027

US = "LOSC"  # nom utilisé dans data.json et sur la page pour le club
MIN_MATCHS = 10  # en dessous, on considère que la lecture a échoué
MAX_PAGES_MATCH = 15  # pages de match lues au plus par exécution (le site limite les requêtes)

FOOTDIRECT_URL = os.environ.get("FOOTDIRECT_URL", "https://www.foot-direct.com/equipe/losc")
FOOTDIRECT_BASE = "https://www.foot-direct.com"
CLASSEMENT_URL = os.environ.get("CLASSEMENT_URL", "https://www.foot-direct.com/france/ligue-1/classement")
ENTETES = {
    "User-Agent": "Mozilla/5.0 (mise a jour automatique page supporter LOSC)",
    "Accept-Language": "fr-FR,fr;q=0.9",
}


# ---------------------------------------------------------------- utilitaires
def sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def nettoie(s: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def joli_nom(brut: str) -> str:
    nom = nettoie(brut)
    cle = sans_accents(nom).upper()
    if cle in {"LILLE", "LOSC", "LOSC LILLE", "LILLE OSC", "LILLE OLYMPIQUE SPORTING CLUB"}:
        return US
    if "PARIS SAINT" in cle or cle in {"PSG", "PARIS SG", "PARIS S-G"}:
        return "PSG"
    return nom


def cle_nom(nom: str) -> str:
    """Nom simplifié pour comparer deux écritures d'un même club (« OGC Nice » ~ « Nice »)."""
    mots = re.sub(r"[^A-Z0-9 ]", " ", sans_accents(nom).upper()).split()
    return " ".join(w for w in mots if w not in {"FC", "SC", "AS", "AJ", "OGC", "RC", "OL", "OM", "SCO", "SM", "AC", "SK", "CF"})


def joli_competition(comp: str, phase: str = "") -> str:
    c = sans_accents(htmllib.unescape(comp)).upper()
    p = htmllib.unescape(phase).strip()
    ps = sans_accents(p).upper()
    if "AMICA" in c or "FRIENDL" in c:
        return "Amical"
    if "LIGUE 1" in c:
        return "Ligue 1"
    if "CHAMPIONS" in c and "TROPHEE" not in c:
        j = re.search(r"JOURNEE\s+(\d+)", ps)
        if j:
            return f"Ligue des Champions · J{j.group(1)}"
        return f"Ligue des Champions · {p.lower()}" if p else "Ligue des Champions"
    if "COUPE DE FRANCE" in c:
        return f"Coupe de France · {p.lower()}" if p and "JOURNEE" not in ps else "Coupe de France"
    if "TROPHEE" in c:
        return "Trophée des Champions"
    if "SUPER" in c:
        return "Supercoupe d'Europe"
    return nettoie(comp) or "Autre"


def charger() -> dict:
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def enregistrer(data: dict) -> None:
    data["updated"] = datetime.now(TZ).isoformat(timespec="minutes")
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def telecharger(url: str, essais: int = 4) -> str:
    """Télécharge une page ; si le site répond 429 (« ralentissez »), on patiente puis on réessaie."""
    import requests

    for n in range(essais):
        r = requests.get(url, timeout=30, headers=ENTETES)
        if r.status_code != 429:
            r.raise_for_status()
            return r.text
        attente = 20 * (n + 1)
        print(f"foot-direct.com demande de ralentir : pause de {attente} s…")
        time.sleep(attente)
    r.raise_for_status()
    return r.text


# ---------------------------------------------------------------- source 1 : Foot Direct
def lire_matchs_footdirect(page: str) -> dict:
    """Renvoie {id_match: {...}} pour tous les matchs (joués et à venir) de la page équipe."""
    matchs = {}
    for m in re.finditer(r'data-status="(played|fixture)"\s+data-matchid="(\d+)"', page):
        statut, ident = m.group(1), m.group(2)
        bloc = page[m.end(): m.end() + 5000].split('data-status="', 1)[0]  # sans déborder
        noms = re.findall(r'match__team--(?:home|away).*?alt="([^"]+)"', bloc, re.S)
        jour = re.search(r'data-date="(\d{4})(\d{2})(\d{2})"', bloc)
        lien = re.search(r'href="(/live/[^"]+)"', bloc)
        if len(noms) < 2 or not jour:
            continue  # équipes pas encore connues, ou bloc incomplet
        buts = re.findall(r"match__score[^>]*>\s*(?:<strong>)?\s*(\d+)", bloc)
        heure = re.search(r"match__dateTime[^>]*>\s*(\d{1,2}):(\d{2})", bloc)
        info = {
            "date": f"{jour.group(1)}-{jour.group(2)}-{jour.group(3)}",
            "heure": f"{int(heure.group(1)):02d}:{heure.group(2)}" if heure else "",
            "dom": joli_nom(noms[0]),
            "ext": joli_nom(noms[1]),
            "score": f"{buts[0]}-{buts[1]}" if statut == "played" and len(buts) >= 2 else "",
            "lien": lien.group(1) if lien else "",
        }
        ancien = matchs.get(ident)
        # Une même rencontre peut apparaître deux fois (résumé + liste) : on garde la plus complète
        if ancien is None or (not ancien["heure"] and info["heure"]) or (not ancien["score"] and info["score"]):
            matchs[ident] = info
    return matchs


def competition_du_match(lien: str) -> str:
    page = nettoie(telecharger(FOOTDIRECT_BASE + lien))
    comp = re.search(r"Compétition\s+(.{2,60}?)\s+Saison\b", page)
    phase = re.search(r"Phase\s+(.{2,60}?)\s+(?:Affluence|Code|Zone|Equipe|Équipe)\b", page)
    if not comp:
        raise ValueError("compétition introuvable")
    return joli_competition(comp.group(1), phase.group(1) if phase else "")


def maj_footdirect(data: dict) -> str:
    matchs = lire_matchs_footdirect(telecharger(FOOTDIRECT_URL))
    matchs = {k: v for k, v in matchs.items() if US in (v["dom"], v["ext"])}
    if len(matchs) < MIN_MATCHS:
        raise RuntimeError(f"seulement {len(matchs)} matchs lus sur foot-direct.com : lecture jugée incomplète.")

    cache = data.setdefault("fd_comp", {})  # id du match -> compétition (évite de relire les pages)
    lus = 0
    # on lit d'abord les matchs les plus proches dans le temps
    aujourdhui = datetime.now(TZ).date()
    a_lire = sorted((k for k, v in matchs.items() if k not in cache and v["lien"]),
                    key=lambda k: abs((Date.fromisoformat(matchs[k]["date"]) - aujourdhui).days))
    for ident in a_lire[:MAX_PAGES_MATCH]:
        info = matchs[ident]
        try:
            time.sleep(3)  # politesse envers le site
            cache[ident] = competition_du_match(info["lien"])
            lus += 1
        except Exception as e:
            print(f"Compétition non lue pour {info['dom']}-{info['ext']} ({info['date']}) : {e}")
            break  # le site sature : on reprendra à la prochaine exécution
    restants = len(a_lire) - lus
    if restants > 0:
        print(f"{restants} compétition(s) restent à lire : elles le seront aux prochaines exécutions.")

    # Secours : un adversaire présent au classement de Ligue 1 = match de Ligue 1 (provisoire)
    equipes_l1 = {cle_nom(l[1]) for l in data.get("standings", []) if l[1] != US}

    def devine(adv: str) -> str:
        a = cle_nom(adv)
        return "Ligue 1" if a and any(e and (e in a or a in e) for e in equipes_l1) else ""

    nouveaux = []
    for ident, info in matchs.items():
        comp = cache.get(ident, "")
        if not comp:  # on réutilise l'ancienne valeur si le match existait déjà
            ancien = next((m for m in data.get("matches", [])
                           if m[2] == info["dom"] and m[3] == info["ext"]
                           and abs((Date.fromisoformat(m[0]) - Date.fromisoformat(info["date"])).days) <= 21), None)
            comp = ancien[5] if ancien and ancien[5] != "Autre" else ""
        if not comp:
            comp = devine(info["ext"] if info["dom"] == US else info["dom"]) or "Autre"
        heure = "" if info["score"] else info["heure"]
        nouveaux.append([info["date"], heure, info["dom"], info["ext"], info["score"], comp])
    nouveaux.sort(key=lambda m: (m[0], m[1]))

    # on ne garde dans le cache que les matchs encore présents
    data["fd_comp"] = {k: v for k, v in cache.items() if k in matchs}
    data["matches"] = nouveaux
    data["sources"] = "foot-direct.com, page de l'équipe du LOSC (mise à jour automatique)."
    joues = sum(1 for m in nouveaux if m[4])
    return f"{len(nouveaux)} matchs lus sur foot-direct.com ({joues} joués), {lus} compétition(s) lue(s)"


# ---------------------------------------------------------------- source 2 : TheSportsDB (complément)
TSDB_KEY = os.environ.get("THESPORTSDB_KEY", "").strip() or "123"
TSDB = f"https://www.thesportsdb.com/api/v1/json/{TSDB_KEY}"
NOMS_TSDB = {US: "Lille", "PSG": "Paris SG"}  # noms affichés -> noms TheSportsDB, quand ils diffèrent


def tsdb(chemin: str, **params):
    import requests

    time.sleep(2.1)  # formule gratuite : 30 requêtes par minute au maximum
    r = requests.get(f"{TSDB}/{chemin}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def maj_tsdb(data: dict) -> str:
    """Complète les scores manquants des matchs déjà joués, sans toucher au calendrier."""
    saison = f"{SAISON}-{SAISON + 1}"
    aujourdhui = datetime.now(TZ).strftime("%Y-%m-%d")
    trouves = 0
    for m in data.get("matches", []):
        date, dom, ext, score = m[0], m[2], m[3], m[4]
        if score or date >= aujourdhui:
            continue
        for d_nom, e_nom in {(NOMS_TSDB.get(dom, dom), NOMS_TSDB.get(ext, ext)), (dom, ext)}:
            evts = tsdb("searchevents.php", e=f"{d_nom} vs {e_nom}".replace(" ", "_"), s=saison).get("event") or []
            ev = next((e for e in evts
                       if e.get("dateEvent") == date
                       and e.get("strStatus") in {"FT", "AET", "PEN", "Match Finished"}
                       and e.get("intHomeScore") not in (None, "")
                       and e.get("intAwayScore") not in (None, "")), None)
            if ev:
                m[4] = f"{ev['intHomeScore']}-{ev['intAwayScore']}"
                m[1] = ""
                trouves += 1
                break
    data["sources"] = "TheSportsDB (complément automatique, foot-direct.com indisponible)."
    return f"{trouves} score(s) complété(s) via TheSportsDB"


# ---------------------------------------------------------------- classements (Ligue 1 et Ligue des Champions)
CLASSEMENT_UCL_URL = os.environ.get(
    "CLASSEMENT_UCL_URL", "https://www.foot-direct.com/europe/ligue-des-champions-uefa/classement")


def lire_classement(url: str) -> tuple:
    """Lit le premier tableau de classement d'une page foot-direct.com et sa légende des zones."""
    page = telecharger(url)
    debut = page.find("<tbody", page.find("<table"))
    fin = page.find("</tbody>", debut)
    if debut < 0 or fin < 0:
        raise RuntimeError("tableau du classement introuvable (la page a peut-être changé).")
    lignes = []
    for attrs, contenu in re.findall(r"<tr([^>]*)>(.*?)</tr>", page[debut:fin], re.S):
        cases = [nettoie(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", contenu, re.S)]
        # cases : évolution, rang, équipe, Pts, J, G, N, D, BP, BC, DIF
        if len(cases) < 11 or not cases[1].isdigit():
            continue
        classe = re.search(r'class="([^"]*)"', attrs)
        zone = classe.group(1).strip() if classe else ""
        try:
            chiffres = [int(x) for x in cases[3:11]]
        except ValueError:
            continue
        lignes.append([int(cases[1]), joli_nom(cases[2]), *chiffres, zone])
    if len(lignes) < 10:
        raise RuntimeError(f"seulement {len(lignes)} équipes lues dans le classement.")
    # Légende des zones : <li class="ranking--qualifying">UEFA Champions League</li>
    legende = page[fin: fin + 4000]
    zones = {c: nettoie(t) for c, t in re.findall(r'<li class="(ranking--[^"]+)"[^>]*>(.*?)</li>', legende, re.S)}
    return lignes, zones


def maj_classement(data: dict) -> str:
    """Classement complet de la Ligue 1 -> data["standings"]."""
    lignes, zones = lire_classement(CLASSEMENT_URL)
    data["standings"] = lignes
    data["standings_zones"] = zones
    data["standings_source"] = "foot-direct.com, classement général de la Ligue 1"
    for ligne in lignes:
        if ligne[1] == US:
            data["rank"] = ligne[0]
    return f"classement de Ligue 1 lu ({len(lignes)} équipes)"


def maj_classement_ucl(data: dict) -> str:
    """Classement de la phase de ligue de la Ligue des Champions -> data["standings_ucl"]."""
    lignes, zones = lire_classement(CLASSEMENT_UCL_URL)
    data["standings_ucl"] = lignes
    data["standings_ucl_zones"] = zones
    data["standings_ucl_source"] = "foot-direct.com, classement de la phase de ligue de la Ligue des Champions"
    return f"classement de Ligue des Champions lu ({len(lignes)} équipes)"


# ---------------------------------------------------------------- meilleurs buteurs du LOSC (Ligue 1 et Ligue des Champions)
BUTEURS = {
    "scorers_losc_l1": "https://www.foot-direct.com/france/ligue-1/classement-buteurs",
    "scorers_losc_ucl": "https://www.foot-direct.com/europe/ligue-des-champions-uefa/classement-buteurs",
}
TOP_BUTEURS = 5  # les 5 premiers buteurs du LOSC (ex æquo inclus)


def lire_buteurs(url: str) -> list:
    """Buteurs du LOSC présents dans le classement des buteurs d'une compétition :
    [rang au sein du LOSC, joueur, club, buts, buts sur penalty]."""
    page = telecharger(url)
    debut = page.find("<tbody", page.find("<table"))
    fin = page.find("</tbody>", debut)
    if debut < 0 or fin < 0:
        raise RuntimeError("tableau des buteurs introuvable (la page a peut-être changé).")
    joueurs = []
    for contenu in re.findall(r"<tr[^>]*>(.*?)</tr>", page[debut:fin], re.S):
        cases = re.findall(r"<td[^>]*>(.*?)</td>", contenu, re.S)
        if len(cases) < 4:
            continue
        club = re.search(r'alt="([^"]*)"', cases[1])
        club = htmllib.unescape(club.group(1)) if club else ""
        if joli_nom(club) != US:  # on ne garde que les joueurs du LOSC
            continue
        try:
            buts, penalties = int(nettoie(cases[2])), int(nettoie(cases[3]))
        except ValueError:
            continue
        joueurs.append([nettoie(cases[1]), club, buts, penalties])
    if not joueurs:
        raise RuntimeError("aucun joueur du LOSC dans le classement des buteurs.")
    joueurs.sort(key=lambda j: -j[2])
    lignes = []
    for i, (nom, club, buts, penalties) in enumerate(joueurs):
        rang = lignes[-1][0] if lignes and buts == lignes[-1][3] else i + 1
        if rang > TOP_BUTEURS:
            break
        lignes.append([rang, nom, club, buts, penalties])
    return lignes


def maj_buteurs(data: dict) -> str:
    lus = []
    for cle, url in BUTEURS.items():
        data[cle] = lire_buteurs(url)
        lus.append(str(len(data[cle])))
    for ancienne in ("scorers_l1", "scorers_ucl"):  # anciennes clés (tous clubs confondus)
        data.pop(ancienne, None)
    data["scorers_source"] = "classements des buteurs de foot-direct.com (40 premiers buteurs de chaque compétition)"
    return f"meilleurs buteurs du LOSC lus ({' + '.join(lus)} joueurs)"


# ---------------------------------------------------------------- programme
def main() -> int:
    data = charger()
    cles = ("matches", "rank", "standings", "standings_zones", "standings_ucl", "standings_ucl_zones",
            "scorers_losc_l1", "scorers_losc_ucl", "fd_comp")
    avant = json.dumps({k: data.get(k) for k in cles}, ensure_ascii=False)
    # les classements sont lus à chaque fois, indépendamment des matchs
    for nom, fonction in (("Ligue 1", maj_classement), ("Ligue des Champions", maj_classement_ucl),
                         ("des buteurs", maj_buteurs)):
        try:
            print(fonction(data))
        except Exception as e:
            print(f"⚠️  Classement {nom} non mis à jour (on garde l'ancien) : {e}")
    bilan = None
    for nom, fonction in (("Foot Direct", maj_footdirect), ("TheSportsDB", maj_tsdb)):
        try:
            bilan = fonction(data)
            print(f"Source utilisée : {nom}")
            break
        except Exception as e:
            print(f"⚠️  {nom} indisponible : {e}")
    if bilan is None:
        print("⚠️  Aucune source n'a fonctionné pour les matchs.")
    apres = json.dumps({k: data.get(k) for k in cles}, ensure_ascii=False)
    if avant == apres:
        print(f"Rien de nouveau ({bilan or 'aucune source pour les matchs'}).")
        return 0
    enregistrer(data)
    print(f"✅ data.json mis à jour : {bilan or 'classement seulement'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
