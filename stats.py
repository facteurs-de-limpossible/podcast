#!/usr/bin/env python3
"""Affiche les chiffres du podcast (YouTube et Deezer) pour le tableau de bord privé de Claude. Lecture seule, rien n'est enregistré.

Ce dépôt est public et ses journaux aussi : n'afficher ici que des chiffres déjà visibles par tout le monde.
Spotify et Apple Podcasts n'offrent pas d'accès automatique et gratuit.
"""
import datetime as dt
import json
import os
import re
import sys
from zoneinfo import ZoneInfo

from publier import GOOGLE, GOOGLE_JETON, REGLAGES, Refus, appel, lire, masquer


def youtube(etat):
    """Abonnés de la chaîne, vues de toutes les vidéos du robot, et détail par chapitre."""
    j = appel("POST", GOOGLE_JETON, {"client_id": os.environ["YOUTUBE_CLIENT_ID"], "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
                                     "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"], "grant_type": "refresh_token"})
    acces = {"Authorization": "Bearer " + j["access_token"]}
    chaine = appel("GET", GOOGLE + "/youtube/v3/channels?part=statistics&mine=true", entetes=acces)["items"][0]["statistics"]
    try:
        print("JOURS", json.dumps(par_jour(acces, "2026-12-26", dt.date.today().isoformat())))
    except Refus as ex:
        print("Analytics :", masquer(str(ex)))
    longues, courtes = etat["envois"]["youtube"], etat["envois"]["shorts"]
    ids = [x for x in (etat.get("bande_annonce_youtube"), *longues.values(), *courtes.values()) if x]
    vues, titres = {}, {}
    for i in range(0, len(ids), 50):  # YouTube accepte 50 vidéos par demande
        for v in appel("GET", GOOGLE + "/youtube/v3/videos?part=snippet,statistics&id=" + ",".join(ids[i:i + 50]), entetes=acces)["items"]:
            vues[v["id"]] = int(v["statistics"].get("viewCount", 0))
            titres[v["id"]] = v["snippet"]["title"]
    chapitres = [{"n": int(k), "titre": re.sub(r"^Chapitre \d+ : ", "", titres.get(longues.get(k), "")).split(" | ")[0], "video": longues.get(k),
                  "entier": vues.get(longues.get(k)), "extrait": vues.get(courtes.get(k))} for k in etat["sorties"]]
    return {"abonnes": int(chaine.get("subscriberCount", 0)), "vues": sum(vues.values())}, chapitres


def par_jour(acces, debut, fin):
    """Vues et abonnés gagnés chaque jour (YouTube Analytics, qui a deux à trois jours de retard)."""
    r = appel("GET", "https://youtubeanalytics.googleapis.com/v2/reports?ids=channel%3D%3DMINE&metrics=views,subscribersGained,subscribersLost"
              f"&dimensions=day&sort=day&startDate={debut}&endDate={fin}", entetes=acces)
    return {j: {"vues": v, "abonnes": g - p} for j, v, g, p in r.get("rows", [])}


def deezer():
    r = appel("GET", f"https://api.deezer.com/podcast/{REGLAGES['liens']['Deezer'].rstrip('/').split('/')[-1]}")
    if "fans" not in r:  # Deezer répond 200 même en cas d'erreur
        raise Refus("réponse sans nombre de fans")
    return {"fans": int(r["fans"])}


def main():
    """Une plateforme en panne n'empêche pas de lire l'autre."""
    etat, pannes = lire("donnees/etat.json"), []
    releve = {"jour": dt.datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()}
    chapitres = None
    try:
        chiffres, chapitres = youtube(etat)
        releve.update(chiffres)
    except (Refus, KeyError, IndexError, ValueError) as ex:
        pannes.append("YouTube")
        print("YouTube :", masquer(str(ex)))
    try:
        releve.update(deezer())
    except (Refus, KeyError, ValueError) as ex:
        pannes.append("Deezer")
        print("Deezer :", masquer(str(ex)))
    print("STATS " + json.dumps({"releve": releve, "chapitres": chapitres, "pannes": pannes}, ensure_ascii=False))
    return 1 if pannes else 0


if __name__ == "__main__":
    sys.exit(main())
