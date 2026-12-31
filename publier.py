#!/usr/bin/env python3
"""Robot de publication des Facteurs de l'Impossible.

  python publier.py verifier    contrôle que tous les fichiers sont là
  python publier.py preparer    ajoute le chapitre du jour, construit le site, le flux et les vidéos
  python publier.py diffuser    envoie les vidéos sur YouTube, Instagram et Facebook

Bibliothèque standard de Python et ffmpeg, rien d'autre. Lancé chaque jour par GitHub Actions
(.github/workflows/publier.yml). Les jetons sont lus dans l'environnement, jamais affichés.
"""
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

ICI = Path(__file__).resolve().parent
SITE, VIDEOS = ICI / "_site", ICI / "_videos"
ETAT = ICI / "donnees/etat.json"
TITRE = "Les Facteurs de l'Impossible"
TITRE_FLUX = f"{TITRE} - Histoire pour enfants"  # nom dans les applis : les parents cherchent ces mots
DEBIT = 96000  # les MP3 sont tous à 96 kbit/s constants
MENTION = ("Une histoire imaginée en famille et écrite avec l'aide d'une intelligence artificielle. "
           "Les voix sont des voix de synthèse et les images sont générées par IA.")
PRESENTATION = ("Lino Pastille est le pire apprenti facteur de l'univers. Le jour où une lettre au timbre noir lui tombe du ciel, "
                "il embarque avec Colis, une boîte en carton qui râle, et Capucine, qui répare des trains volants à coups de clé. "
                "Leur mission : livrer une lettre dont personne ne connaît le destinataire. Une grande saga audio en 100 chapitres, "
                "drôle et pleine d'aventures, à écouter en famille à partir de 7 ans.")
MOTS = "#podcast #histoirepourenfants #podcastenfant #histoiredusoir #aventure"
# YouTube raccourcit les liens et ne les rend pas toujours cliquables : le nom à chercher suffit pour nous trouver
ECOUTER = f"À écouter aussi sans écran : cherchez « {TITRE} » dans votre appli de podcast."
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
PLATEFORMES = ("youtube", "shorts", "instagram", "facebook")

GOOGLE = os.environ.get("BASE_GOOGLE", "https://www.googleapis.com")
GOOGLE_JETON = os.environ.get("BASE_GOOGLE_JETON", "https://oauth2.googleapis.com/token")
META = os.environ.get("BASE_META", "https://graph.facebook.com/v27.0")
META_ENVOI = os.environ.get("BASE_META_ENVOI", "https://rupload.facebook.com/video-upload/v27.0")
INSTAGRAM = os.environ.get("BASE_INSTAGRAM", "https://graph.instagram.com/v27.0")
APPLE = os.environ.get("BASE_APPLE", "https://itunes.apple.com")
PAUSE = float(os.environ.get("PAUSE", "15"))


def lire(p, defaut=None):
    f = ICI / p
    return defaut if defaut is not None and not f.exists() else json.loads(f.read_text("utf8"))


REGLAGES = lire("reglages.json")
CHAPITRES = {c["n"]: c for c in lire("donnees/chapitres.json", [])}
ARCS = lire("donnees/arcs.json", [])
EXTRAITS = {int(k): v for k, v in lire("donnees/extraits.json", {}).items()}
ACCUEIL = lire("ressources/accueil/legendes.json", [])
BASE = REGLAGES["site"].rstrip("/")


def soutien():
    """Les liens de soutien, adressés aux parents, à la fin des descriptions."""
    x = "\n".join(f"{k} : {u}" for k, u in REGLAGES["soutien"].items() if u)
    return f"\n\nPour les parents qui veulent nous aider :\n{x}" if x else ""


def lire_etat():
    if ETAT.exists():
        return json.loads(ETAT.read_text("utf8"))
    return {"sorties": {}, "envois": {p: {} for p in PLATEFORMES}, "liste_youtube": ""}


def ecrire_etat(e):
    ETAT.parent.mkdir(exist_ok=True)
    tmp = ETAT.with_suffix(".tmp")
    tmp.write_text(json.dumps(e, ensure_ascii=False, indent=1), "utf8")
    tmp.replace(ETAT)


def arc_de(n):
    return next(a for a in ARCS if a["debut"] <= n <= a["fin"])


def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, a)], check=True)


def maintenant():
    m = os.environ.get("DATE_ESSAI")
    return dt.datetime.fromisoformat(m).replace(tzinfo=dt.timezone.utc) if m else dt.datetime.now(dt.timezone.utc)


# ---------------------------------------------------------------- calendrier

def date_debut(etat):
    """Le jour du lancement, ou "" s'il n'est pas encore connu.

    "date_debut" (reglages.json) : une date, ou "apple" pour démarrer dès que le podcast apparaît dans le catalogue public d'Apple."""
    if REGLAGES["date_debut"] != "apple":
        return REGLAGES["date_debut"]
    if not etat.get("lancement"):
        try:
            r = appel("GET", f"{APPLE}/lookup?id={REGLAGES['apple_id']}&country=fr")
        except (Refus, ValueError) as ex:
            print("Apple ne répond pas, nouvel essai au prochain passage :", ex)
            return ""
        fiche_apple = next((x for x in r.get("results", []) if x.get("collectionId") == REGLAGES["apple_id"]), None)
        if not fiche_apple:
            print("Apple n'a pas encore validé le podcast : seule la bande-annonce est en ligne.")
            return ""
        print("Apple a validé le podcast : c'est le jour du lancement !")
        etat["lancement"] = maintenant().date().isoformat()
        etat["lien_apple"] = f"https://podcasts.apple.com/fr/podcast/id{REGLAGES['apple_id']}"
    return etat["lancement"]


def ajouter_sorties(etat, t):
    """Trois chapitres le premier jour, puis un à chaque jour prévu (reglages.json, "rythme"). Un jour manqué est rattrapé le lendemain.

    "rythme" : une liste de jours, ["mercredi", "samedi"], ou un nombre de jours entre deux chapitres, 4."""
    jour = t.date()
    debut = date_debut(etat)
    if not debut or jour.isoformat() < debut:
        return []
    fait = len(etat["sorties"])
    if fait:
        dernier = dt.date.fromisoformat(max(etat["sorties"].values())[:10])
        rythme = REGLAGES["rythme"]
        if isinstance(rythme, int):
            prochain = dernier + dt.timedelta(days=rythme)
        else:
            prochain = next(j for j in (dernier + dt.timedelta(days=i) for i in range(1, 8)) if JOURS[j.weekday()] in rythme)
        if jour < prochain:
            return []
    combien = REGLAGES["chapitres_le_premier_jour"] if fait == 0 else 1
    nouveaux = [n for n in range(fait + 1, fait + combien + 1) if n in CHAPITRES]
    for i, n in enumerate(nouveaux):
        # une minute d'écart, pour que les applis gardent le bon ordre
        etat["sorties"][str(n)] = (t - dt.timedelta(minutes=len(nouveaux) - i)).isoformat(timespec="seconds")
    return nouveaux


def en_attente(etat, plateforme):
    faits = etat["envois"].setdefault(plateforme, {})
    reste = [int(n) for n in etat["sorties"] if n not in faits]
    return sorted(reste)[:REGLAGES["maximum_par_passage"][plateforme]]


def configurees():
    p = []
    if all(os.environ.get(k) for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")):
        p += ["youtube", "shorts"]
    if os.environ.get("INSTAGRAM_JETON") or os.environ.get("META_JETON_PAGE"):
        p += ["instagram"]
    if os.environ.get("META_JETON_PAGE"):
        p += ["facebook"]
    return p


# ---------------------------------------------------------------- audio et flux

def annonce():
    """La phrase enregistrée par la famille, mise au format exact des chapitres."""
    source = next((f for f in sorted((ICI / "ressources").glob("annonce.*"))), None)
    if not source:
        return b""
    sortie = VIDEOS / "annonce.mp3"
    if not sortie.exists():
        VIDEOS.mkdir(exist_ok=True)
        ffmpeg("-i", source, "-af", "silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-16:TP=-1.5,apad=pad_dur=0.6",
               "-map", "0:a", "-map_metadata", "-1", "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "96k",
               "-write_xing", "0", "-id3v2_version", "0", sortie)
    return sortie.read_bytes()


def fiche(etat, titre, texte, fichier, guid, date, image, **plus):
    taille = (SITE / fichier).stat().st_size
    p = f"{texte}{soutien()}\n\n{MENTION}"
    x = [f"<title>{escape(titre)}</title>",
         f"<description>{escape(p)}</description>",
         f'<enclosure url="{BASE}/{fichier}" length="{taille}" type="audio/mpeg"/>',
         f'<guid isPermaLink="false">{guid}</guid>',
         f"<pubDate>{format_datetime(date)}</pubDate>",
         f"<itunes:duration>{round(taille * 8 / DEBIT)}</itunes:duration>",
         "<itunes:explicit>false</itunes:explicit>",
         f'<itunes:image href="{BASE}/{image}"/>']
    x += [f"<itunes:{k}>{v}</itunes:{k}>" for k, v in plus.items()]
    return "<item>" + "".join(x) + "</item>"


def construire_site(etat, extraits_heberges):
    shutil.rmtree(SITE, ignore_errors=True)
    for d in ("audio", "images", "extraits"):
        (SITE / d).mkdir(parents=True)
    shutil.copy(ICI / "ressources/pochette.jpg", SITE / "pochette.jpg")
    if "accueil" in extraits_heberges:
        shutil.copytree(ICI / "ressources/accueil", SITE / "accueil", ignore=shutil.ignore_patterns("*.json"))
        extraits_heberges = [n for n in extraits_heberges if n != "accueil"]
    intro = annonce()
    fiches = []

    # bande-annonce : la fin du chapitre 1, pour que le podcast existe avant le lancement
    (SITE / "audio/bande-annonce.mp3").write_bytes(intro + (ICI / "ressources/bande-annonce.mp3").read_bytes())
    d0 = etat.setdefault("bande_annonce", maintenant().isoformat(timespec="seconds"))
    fiches.append((d0, fiche(etat, "Bientôt : la grande aventure commence", PRESENTATION, "audio/bande-annonce.mp3",
                             "facteurs-impossible-bande-annonce", dt.datetime.fromisoformat(d0), "pochette.jpg", episodeType="trailer")))
    for k, date in etat["sorties"].items():
        n = int(k)
        c, a = CHAPITRES[n], arc_de(n)
        f = f"audio/{n:03d}.mp3"
        with open(SITE / f, "wb") as s:
            s.write(intro)
            s.write((ICI / f).read_bytes())
        im = f"images/arc_{a['num']}.jpg"
        if not (SITE / im).exists():
            shutil.copy(ICI / "ressources" / f"arc_{a['num']}.jpg", SITE / im)
        fiches.append((date, fiche(etat, f"Chapitre {n} : {c['titre']}", c["accroche"], f, f"facteurs-impossible-{n:03d}",
                                   dt.datetime.fromisoformat(date), im, episodeType="full", episode=n, season=1)))
    for n in extraits_heberges:
        shutil.copy(VIDEOS / f"extrait_{n:03d}.mp4", SITE / f"extraits/{n:03d}.mp4")
        shutil.copy(vignette(n), SITE / f"extraits/{n:03d}.jpg")
    fiches.sort(key=lambda x: x[0], reverse=True)
    flux = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:podcast="https://podcastindex.org/namespace/1.0">
<channel>
<title>{escape(TITRE_FLUX)}</title>
<link>{BASE}/</link>
<atom:link href="{BASE}/feed.xml" rel="self" type="application/rss+xml"/>
<language>fr</language>
<description>{escape(PRESENTATION + chr(10) * 2 + MENTION)}</description>
<copyright>© {maintenant().year} {escape(REGLAGES['auteur'])}</copyright>
<itunes:author>{escape(REGLAGES['auteur'])}</itunes:author>
<itunes:owner><itunes:name>{escape(REGLAGES['auteur'])}</itunes:name><itunes:email>{escape(REGLAGES['email'])}</itunes:email></itunes:owner>
<itunes:image href="{BASE}/pochette.jpg"/>
<itunes:category text="Kids &amp; Family"><itunes:category text="Stories for Kids"/></itunes:category>
<itunes:category text="Fiction"/>
<itunes:explicit>false</itunes:explicit>
<itunes:type>serial</itunes:type>
<podcast:locked>yes</podcast:locked>
{chr(10).join(f for _, f in fiches)}
</channel>
</rss>
"""
    (SITE / "feed.xml").write_text(flux, "utf8")
    pages_html(etat)


STYLE = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;background:#15132f;color:#f3eefc;font:17px/1.55 Georgia,serif}main{max-width:720px;margin:auto;padding:28px 18px 60px}
h1{color:#ffd98a;font-size:34px;margin:.6em 0 .2em}h2{font-size:20px;color:#ffd98a;margin:0 0 4px}img{width:100%;border-radius:14px}
a{color:#ffd98a}article{border-top:1px solid #3a3566;padding:18px 0}audio{width:100%}nav a{display:inline-block;margin:0 16px 8px 0}small{color:#bdb6dd}
header{text-align:center}header img{width:min(54vw,250px)}header h1{font-size:28px}header p{margin:.2em 0 1em}
.liens a{display:block;margin:0 auto 12px;max-width:430px;box-sizing:border-box;padding:14px;border-radius:30px;border:2px solid #ffd98a;text-align:center;text-decoration:none;font-size:19px}
.liens a:first-child{background:#ffd98a;color:#15132f;font-weight:bold}</style>"""


def pages_html(etat):
    e = html.escape
    ordre = {"Spotify": 0, "Apple Podcasts": 1, "Deezer": 2, "YouTube": 3}
    liens = "".join(f'<a href="{e(u)}">{"Suivre sur" if k in ("Instagram", "Facebook") else "Écouter sur"} {e(k)}</a>'
                    for k, u in sorted(REGLAGES["liens"].items(), key=lambda x: ordre.get(x[0], 9)) if u)
    aide = "".join(f'<a href="{e(u)}">{e(k)}</a>' for k, u in REGLAGES["soutien"].items() if u)
    if aide:
        aide = f"<article><h2>Pour les parents</h2><p>Le podcast est gratuit. Si vous voulez nous aider à continuer :</p><nav>{aide}</nav></article>"
    eps = "".join(f'<article><h2>Chapitre {n} : {e(CHAPITRES[int(n)]["titre"])}</h2><p>{e(CHAPITRES[int(n)]["accroche"])}</p>'
                  f'<audio controls preload="none" src="audio/{int(n):03d}.mp3"></audio></article>' for n in etat["sorties"])
    if not eps:
        eps = '<article><h2>Bande-annonce</h2><audio controls preload="none" src="audio/bande-annonce.mp3"></audio></article>'
    (SITE / "index.html").write_text(
        f'{STYLE}<title>{e(TITRE)}</title><meta name="description" content="{e(PRESENTATION)}"><link rel="alternate" type="application/rss+xml" href="feed.xml">'
        f'<main><header><img src="pochette.jpg" alt="Pochette du podcast"><h1>{e(TITRE)}</h1><p>La grande aventure audio en famille, dès 7 ans</p></header>'
        f'<div class="liens">{liens}</div><p>{e(PRESENTATION)}</p>'
        f'{aide}{eps}<small>{e(MENTION)} <a href="confidentialite.html">Confidentialité</a> · <a href="feed.xml">Flux RSS</a></small></main></html>', "utf8")
    (SITE / "confidentialite.html").write_text(
        f'{STYLE}<title>Confidentialité</title><main><h1>Confidentialité</h1><p>Ce site ne demande aucune information, ne pose aucun cookie et ne mesure pas '
        f"l'audience. Il est hébergé par GitHub Pages, qui peut enregistrer l'adresse IP des visiteurs pour des raisons de sécurité.</p>"
        f"<p>L'application qui publie nos vidéos sur YouTube, Instagram et Facebook n'agit que sur nos propres comptes. Elle ne collecte et ne conserve aucune "
        f"donnée sur les personnes qui regardent ou écoutent.</p><p>Contact, ou demande de suppression : {e(REGLAGES['email'])}</p>"
        f'<p><a href="./">Retour</a></p></main></html>', "utf8")


# ---------------------------------------------------------------- vidéos

def h(t):
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def ass(chemin, L, H, styles, lignes):
    s = "".join(f"Style: {nom},Bree Serif,{taille},{coul},&H0,&H0036141B,&H90000000,0,0,0,0,100,100,0,0,1,{bord},0,{pos},{marge},{marge},{mv},1\n"
                for nom, taille, coul, bord, pos, marge, mv in styles)
    d = "".join(f"Dialogue: 0,{h(a)},{h(b)},{st},,0,0,0,,{t}\n" for a, b, st, t in lignes)
    chemin.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {L}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{s}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{d}""", "utf8")


def insecables(t):
    t = re.sub(r" ([!?:;»])", "\u00a0\\1", t.replace("« ", "«\u00a0"))
    return t.replace("{", "(").replace("}", ")")


X264 = ("-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-g", "48", "-r", "24", "-an", "-video_track_timescale", "12288")


def incruster(fichier_ass):
    # chemins relatifs : les deux-points et apostrophes d'un chemin absolu casseraient le filtre
    return f"ass={fichier_ass.relative_to(ICI).as_posix()}:fontsdir=ressources"


def video_longue(n):
    c = CHAPITRES[n]
    return video_large(f"chapitre_{n:03d}", arc_de(n)["num"], SITE / f"audio/{n:03d}.mp3", f"Chapitre {n}", c["titre"])


def video_large(nom, arc, son, surtitre, titre):
    """Le son entier en 16:9 : un passage avec le titre, puis le fond en boucle, sans tout ré-encoder."""
    sortie = VIDEOS / f"{nom}.mp4"
    fond = ICI / "fonds" / f"arc_{arc}_long.mp4"
    duree = son.stat().st_size * 8 / DEBIT
    t = VIDEOS / f"titre_{nom}.ass"
    ass(t, 1920, 1080, [("N", 58, "&H008AD9FF", 5, 2, 120, 560), ("T", 104, "&H00D6F3FF", 7, 8, 160, 540)],
        [(0.6, 7.5, "N", f"{{\\fad(600,900)}}{surtitre}"), (0.9, 7.5, "T", f"{{\\fad(600,900)}}{insecables(titre)}")])
    ffmpeg("-i", fond, "-vf", incruster(t), *X264, VIDEOS / "debut.mp4")
    ffmpeg("-i", fond, *X264, VIDEOS / "boucle.mp4")
    morceaux = ["debut"] + ["boucle"] * int(duree // 24)
    # l'invitation à s'abonner : 8 secondes au début, puis pendant les 15 dernières (pas d'écran de fin YouTube sur les vidéos pour enfants)
    k = len(morceaux) - 1
    debut_fin = duree - 15
    invitations = {1: (10, 18)} if k > 3 else {}
    for i in {int(debut_fin // 24), k}:
        invitations[i] = (max(debut_fin - i * 24, -1), 25)
    for i, (a0, b0) in invitations.items():
        if i == 0:
            continue  # vidéo trop courte : le titre occupe déjà cette partie
        x = VIDEOS / f"abonnement_{i}.ass"
        fondu = f"{{\\fad({500 if a0 >= 0 else 0},{500 if b0 <= 24 else 0})}}"
        ass(x, 1920, 1080, [("P", 50, "&H008AD9FF", 5, 2, 120, 262), ("A", 80, "&H00D6F3FF", 7, 8, 120, 828)],
            [(a0, b0, "P", fondu + "Pour ne pas rater la suite"), (a0, b0, "A", fondu + "Abonnez-vous à la chaîne, en famille\u00a0!")])
        ffmpeg("-i", fond, "-vf", incruster(x), *X264, VIDEOS / f"abonnement_{i}.mp4")
        morceaux[i] = f"abonnement_{i}"
    (VIDEOS / "liste.txt").write_text("".join(f"file '{m}.mp4'\n" for m in morceaux), "utf8")
    ffmpeg("-f", "concat", "-i", VIDEOS / "liste.txt", "-i", son, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-t", f"{duree:.2f}", "-movflags", "+faststart", sortie)
    # miniature : le même titre, au moment où il est bien affiché
    ffmpeg("-ss", "3", "-i", VIDEOS / "debut.mp4", "-frames:v", "1", "-vf", "scale=1280:720", "-q:v", "3", VIDEOS / f"miniature_{nom}.jpg")
    return sortie


def video_courte(n):
    """L'extrait vertical : la fin du chapitre, sous-titrée, qui s'arrête sur le suspense."""
    sortie = VIDEOS / f"extrait_{n:03d}.mp4"
    anime = ICI / f"clips/{n:03d}.mp4"  # un clip animé, monté à part, remplace l'extrait fabriqué ici
    if anime.exists():
        shutil.copy(anime, sortie)
        return sortie
    e, c, a = EXTRAITS[n], CHAPITRES[n], arc_de(n)
    d = e["fin"] - e["debut"]
    t = VIDEOS / f"extrait_{n:03d}.ass"
    ass(t, 1080, 1920, [("C", 38, "&H00FFE2E9", 3, 8, 60, 278), ("S", 72, "&H00D6F3FF", 6, 2, 100, 470), ("F", 46, "&H008AD9FF", 5, 2, 80, 372)],
        [(0, d, "C", insecables(f"Chapitre {n} · {c['titre']}"))]
        + [(x - e["debut"], y - e["debut"], "S", insecables(s)) for x, y, s in e["lignes"]]
        + [(d - 5, d, "F", "{\\fad(400,0)}Le chapitre entier est en podcast\\NAbonnez-vous pour la suite")])
    ffmpeg("-stream_loop", "-1", "-i", ICI / "fonds" / f"arc_{a['num']}_court.mp4", "-ss", e["debut"], "-i", ICI / f"audio/{n:03d}.mp3",
           "-map", "0:v", "-map", "1:a", "-vf", incruster(t), "-af", f"afade=t=in:d=0.08,afade=t=out:st={d - .3:.2f}:d=0.3",
           *(x for x in X264 if x != "-an"), "-flags", "+cgop", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-t", f"{d:.2f}",
           "-movflags", "+faststart", sortie)
    return sortie


# centre du cadrage vertical dans l'image carrée de chaque arc (mêmes cadrages que les fonds animés)
CADRAGE = {"1": .445, "2": .50, "bis": .79, "3": .50, "4": .61, "5": .50, "6": .52, "7": .47, "8": .50}


def vignette(n):
    """L'image de couverture de l'extrait sur Instagram.

    La grille du profil est en 3:4 : elle coupe 240 pixels en haut et en bas d'une image 9:16. Tout le texte reste donc entre 280 et 1640."""
    a, c = arc_de(n), CHAPITRES[n]
    t = VIDEOS / f"vignette_{n:03d}.ass"
    ass(t, 1080, 1920, [("T", 104, "&H00D6F3FF", 8, 2, 90, 300)],
        [(0, 9, "T", f"{{\\fs68\\c&H8AD9FF&}}Chapitre {n}\\N{{\\r}}{insecables(c['titre'])}")])
    voile = "max(clip((620-Y)/620,0,1)*0.8,clip((Y-980)/460,0,1)*0.86)"
    melange = ":".join(f"{k}='{k}(X,Y)*(1-{voile})+{v}*{voile}'" for k, v in (("r", 14), ("g", 16), ("b", 40)))
    sortie = VIDEOS / f"vignette_{n:03d}.jpg"
    image = ICI / f"clips/{n:03d}.jpg"  # une image du clip animé, sinon l'illustration de l'arc
    cadre = "scale=1080:1920"
    if not image.exists():
        image, cadre = ICI / f"ressources/arc_{a['num']}.jpg", f"scale=1920:1920,crop=1080:1920:{CADRAGE[a['num']]}*iw-540:0"
        if a["num"] in ("4", "7"):  # un visage tout en haut : on descend l'image pour laisser la place au logo
            cadre += ",pad=1080:2220:0:300,crop=1080:1920:0:0,format=gbrp,fillborders=top=300:mode=mirror,fillborders=top=70:mode=mirror"
    ffmpeg("-i", image, "-i", ICI / "ressources/logo.png", "-frames:v", "1", "-filter_complex",
           f"[0]{cadre},format=gbrp,geq={melange},{incruster(t)}[f];[1]scale=780:-1:flags=lanczos[l];[f][l]overlay=(W-w)/2:262:format=gbrp,format=yuvj420p", "-q:v", "2", sortie)
    return sortie


# ---------------------------------------------------------------- réseau

class Refus(Exception):
    pass


def appel(methode, url, corps=None, entetes=None, brut=False):
    """Un appel HTTP. Les erreurs sont résumées sans jamais montrer l'adresse complète, qui peut contenir un jeton."""
    entetes = dict(entetes or {})
    if isinstance(corps, dict):
        corps = urllib.parse.urlencode(corps).encode()
    r = urllib.request.Request(url, data=corps, method=methode, headers=entetes)
    lieu = urllib.parse.urlsplit(url)
    ou = f"{methode} {lieu.hostname}{lieu.path}"
    try:
        with urllib.request.urlopen(r, timeout=600) as rep:
            texte = rep.read()
            return (rep, texte) if brut else json.loads(texte or b"{}")
    except urllib.error.HTTPError as ex:
        try:
            err = json.loads(ex.read()).get("error", {})
            msg = err.get("message", "") if isinstance(err, dict) else str(err)
        except ValueError:
            msg = ""
        raise Refus(f"{ou} : {ex.code} {masquer(msg)}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as ex:
        raise Refus(f"{ou} : {masquer(str(getattr(ex, 'reason', ex)))}") from None


def masquer(t):
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN", "META_JETON_PAGE", "INSTAGRAM_JETON"):
        v = os.environ.get(k)
        if v:
            t = t.replace(v, "***")
    return t


class YouTube:
    def __init__(self, etat):
        self.etat = etat
        j = appel("POST", GOOGLE_JETON, {"client_id": os.environ["YOUTUBE_CLIENT_ID"], "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
                                         "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"], "grant_type": "refresh_token"})
        self.e = {"Authorization": "Bearer " + j["access_token"]}

    def json(self, methode, chemin, corps):
        return appel(methode, GOOGLE + chemin, json.dumps(corps).encode(), {**self.e, "Content-Type": "application/json"})

    def envoyer(self, fichier, titre, texte):
        fiche = {"snippet": {"title": titre[:100], "description": texte, "categoryId": "24", "defaultLanguage": "fr", "defaultAudioLanguage": "fr",
                             "tags": ["podcast enfant", "histoire pour enfants", "histoire du soir", "livre audio", "aventure", TITRE]},
                 "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": True, "containsSyntheticMedia": True}}
        taille = fichier.stat().st_size
        rep, _ = appel("POST", GOOGLE + "/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", json.dumps(fiche).encode(),
                       {**self.e, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
                        "X-Upload-Content-Length": str(taille)}, brut=True)
        with open(fichier, "rb") as f:
            return appel("PUT", rep.headers["Location"], f, {**self.e, "Content-Type": "video/mp4", "Content-Length": str(taille)})["id"]

    def long(self, n):
        c = CHAPITRES[n]
        v = self.envoyer(VIDEOS / f"chapitre_{n:03d}.mp4", f"Chapitre {n} : {c['titre']} | {TITRE}",
                         f"{c['accroche']}\n\n{PRESENTATION}\n\n{ECOUTER}\nTous les chapitres : {BASE}/{soutien()}\n\n{MENTION}\n\n{MOTS}")
        self.ranger(v, VIDEOS / f"miniature_chapitre_{n:03d}.jpg")
        return v

    def bande_annonce(self):
        v = self.envoyer(VIDEOS / "bande_annonce.mp4", f"Bande-annonce | {TITRE}",
                         f"{PRESENTATION}\n\n{ECOUTER}\nTous les chapitres : {BASE}/{soutien()}\n\n{MENTION}\n\n{MOTS}")
        self.ranger(v, VIDEOS / "miniature_bande_annonce.jpg")
        return v

    def ranger(self, v, miniature):
        """Miniature et liste de lecture : utiles, mais un refus ici ne doit pas faire renvoyer la vidéo."""
        try:
            appel("POST", GOOGLE + f"/upload/youtube/v3/thumbnails/set?videoId={v}", miniature.read_bytes(),
                  {**self.e, "Content-Type": "image/jpeg"})
        except Refus as ex:
            print("  miniature :", ex)
        self.etat.setdefault("a_ranger", []).append(v)
        self.completer_liste()

    def completer_liste(self):
        """Met dans la liste de lecture les vidéos qui n'y sont pas encore. Un refus est retenté au passage suivant."""
        try:
            if not self.etat.get("liste_youtube"):
                self.etat["liste_youtube"] = self.json("POST", "/youtube/v3/playlists?part=snippet,status", {
                    "snippet": {"title": TITRE, "description": f"{PRESENTATION}\n\n{MENTION}", "defaultLanguage": "fr"}, "status": {"privacyStatus": "public"}})["id"]
                time.sleep(PAUSE)  # une liste toute neuve refuse parfois la première vidéo
            liste = self.etat["liste_youtube"]
            while self.etat.get("a_ranger"):
                v = self.etat["a_ranger"][0]
                if not appel("GET", GOOGLE + f"/youtube/v3/playlistItems?part=id&playlistId={liste}&videoId={v}", entetes=self.e).get("items"):
                    self.json("POST", "/youtube/v3/playlistItems?part=snippet", {"snippet": {"playlistId": liste,
                              "resourceId": {"kind": "youtube#video", "videoId": v}}})
                self.etat["a_ranger"].pop(0)
                print("  liste de lecture :", v, "ajoutée")
        except Refus as ex:
            print("  liste de lecture, à reprendre au prochain passage :", ex)

    def court(self, n):
        c = CHAPITRES[n]
        entier = self.etat["envois"]["youtube"].get(str(n))
        lien = f"https://youtu.be/{entier}" if entier else BASE + "/"
        return self.envoyer(VIDEOS / f"extrait_{n:03d}.mp4", f"{c['titre']} | {TITRE}, chapitre {n}",
                            f"{c['accroche']}\n\nLe chapitre entier : {lien}\n\n{MENTION}\n\n#shorts {MOTS}")


class Meta:
    """Instagram et Facebook, avec le jeton de la Page."""
    racine = META

    def __init__(self):
        self.j = os.environ["META_JETON_PAGE"]
        self.e = {"Authorization": "Bearer " + self.j}
        p = appel("GET", META + "/me?fields=id,instagram_business_account", entetes=self.e)
        self.page = p["id"]
        self.insta = p.get("instagram_business_account", {}).get("id")

    @staticmethod
    def legende(n):
        c = CHAPITRES[n]
        return f"{c['accroche']}\n\nChapitre {n} : {c['titre']}\nLe chapitre entier est en podcast, lien sur notre profil.\n\n{MENTION}\n\n{MOTS}"

    def attendre(self, chemin, lire_etat_envoi):
        for _ in range(40):
            s = lire_etat_envoi(appel("GET", self.racine + chemin, entetes=self.e))
            if s == "ok":
                return
            if s != "attente":
                raise Refus(f"traitement refusé : {s}")
            time.sleep(PAUSE)
        raise Refus("le traitement de la vidéo n'est pas terminé après dix minutes")

    def instagram(self, n):
        if not self.insta:
            raise Refus("aucun compte Instagram professionnel n'est relié à la Page Facebook")
        return self.publier(f"{BASE}/extraits/{n:03d}.mp4", {"media_type": "REELS", "caption": self.legende(n), "share_to_feed": "true",
                                                                    "cover_url": f"{BASE}/extraits/{n:03d}.jpg"})

    def accueil(self, i, texte):
        """Une des images de bienvenue, pour que le profil ne soit pas vide."""
        if not self.insta:
            raise Refus("aucun compte Instagram professionnel n'est relié")
        return self.publier(f"{BASE}/accueil/{i}.jpg", {"caption": texte})

    def publier(self, adresse, champs):
        for essai in range(20):  # la mise en ligne du site prend parfois quelques minutes
            try:
                appel("HEAD", adresse)
                break
            except Refus:
                if essai == 19:
                    raise
                time.sleep(PAUSE)
        media = "video_url" if champs.get("media_type") else "image_url"
        c = appel("POST", f"{self.racine}/{self.insta}/media", {**champs, media: adresse, "is_ai_generated": "true"}, self.e)["id"]
        self.attendre(f"/{c}?fields=status_code", lambda r: {"FINISHED": "ok", "IN_PROGRESS": "attente"}.get(r.get("status_code"), str(r.get("status_code"))))
        return appel("POST", f"{self.racine}/{self.insta}/media_publish", {"creation_id": c}, self.e)["id"]

    def facebook(self, n):
        f = VIDEOS / f"extrait_{n:03d}.mp4"
        v = appel("POST", f"{META}/{self.page}/video_reels", {"upload_phase": "start"}, self.e)["video_id"]
        taille = str(f.stat().st_size)
        with open(f, "rb") as o:
            appel("POST", f"{META_ENVOI}/{v}", o, {"Authorization": "OAuth " + self.j, "offset": "0", "file_size": taille, "Content-Length": taille,
                                                   "Content-Type": "application/octet-stream"})
        appel("POST", f"{META}/{self.page}/video_reels", {"upload_phase": "finish", "video_id": v, "video_state": "PUBLISHED",
                                                          "description": self.legende(n)}, self.e)
        return v


class InstagramSeul(Meta):
    """Instagram relié directement, sans Page Facebook.

    Meta délivre deux sortes de jetons : « IG… » (graph.instagram.com, 60 jours) ou tout autre début
    (« Unified Login », graph.facebook.com), qui demande en plus le numéro du compte : "instagram_id" dans reglages.json."""

    def __init__(self):
        self.j = "".join(os.environ["INSTAGRAM_JETON"].split()).strip("\"'")  # un copier-coller ajoute parfois des espaces
        self.e = {"Authorization": "Bearer " + self.j}
        if not self.j.startswith("IG"):
            if len(self.j) < 60:  # jamais le jeton lui-même : le journal est public
                print(f"INSTAGRAM_JETON semble mal copié : {len(self.j)} caractères seulement")
            self.insta = REGLAGES.get("instagram_id")
            if not self.insta:
                raise Refus("reglages.json : il manque instagram_id, le numéro du compte Instagram")
        else:
            self.racine = INSTAGRAM
            self.insta = appel("GET", INSTAGRAM + "/me?fields=user_id,username", entetes=self.e).get("user_id")


# ---------------------------------------------------------------- commandes

def verifier(lance=True):
    """Avant le lancement, seule la bande-annonce est publiée : le coffre peut encore être fermé."""
    p = []
    if not list((ICI / "ressources").glob("annonce.*")):
        p.append("ressources/annonce.m4a manque : Apple exige que l'audio annonce les voix de synthèse")
    if "A-REMPLIR" in REGLAGES["email"]:
        p.append("reglages.json : l'adresse e-mail n'est pas remplie")
    p += [f"ressources/{f} manque" for f in ("pochette.jpg", "bande-annonce.mp3") if not (ICI / "ressources" / f).exists()]
    if lance and len(CHAPITRES) < 100:
        p.append("le coffre des chapitres est fermé : ajouter le secret CLE_COFFRE dans les réglages du dépôt")
        print("\n".join(p))
        return 1
    for a in ARCS if lance else ():
        p += [f"{f} manque" for f in (f"fonds/arc_{a['num']}_long.mp4", f"fonds/arc_{a['num']}_court.mp4", f"ressources/arc_{a['num']}.jpg") if not (ICI / f).exists()]
    for n in CHAPITRES if lance else ():
        if not (ICI / f"audio/{n:03d}.mp3").exists():
            p.append(f"audio/{n:03d}.mp3 manque")
        if n not in EXTRAITS:
            p.append(f"chapitre {n} : pas d'extrait")
    print("\n".join(p) or "Tout est en place.")
    return 1 if p else 0


def preparer():
    etat = lire_etat()
    debut = date_debut(etat)
    if verifier(bool(debut) and maintenant().date().isoformat() >= debut) and not os.environ.get("ESSAI"):
        return 1
    if etat.get("lien_apple") and not REGLAGES["liens"].get("Apple Podcasts"):
        REGLAGES["liens"]["Apple Podcasts"] = etat["lien_apple"]
    shutil.rmtree(VIDEOS, ignore_errors=True)
    VIDEOS.mkdir()
    nouveaux = ajouter_sorties(etat, maintenant())
    print("Nouveaux chapitres :", ", ".join(map(str, nouveaux)) or "aucun")
    actives = configurees()
    print("Plateformes vidéo reliées :", ", ".join(actives) or "aucune")
    courts = sorted({n for p in actives if p != "youtube" for n in en_attente(etat, p)})
    for n in courts:
        video_courte(n)
    construire_site(etat, en_attente(etat, "instagram") + (["accueil"] if len(etat.get("accueil", [])) < len(ACCUEIL) else []) if "instagram" in actives else [])
    if "youtube" in actives:
        if not etat.get("bande_annonce_youtube") and ARCS:
            # sans la phrase d'annonce, qui va changer : une vidéo YouTube ne se remplace pas ; les voix IA sont signalées par l'étiquette et la description
            video_large("bande_annonce", "1", ICI / "ressources/bande-annonce.mp3", "Bande-annonce", "La grande aventure commence")
        for n in en_attente(etat, "youtube"):
            video_longue(n)
    ecrire_etat(etat)
    return 0


def diffuser():
    etat = lire_etat()
    actives = configurees()
    rates = []
    clients = {}
    if "youtube" in actives and (VIDEOS / "bande_annonce.mp4").exists() and not etat.get("bande_annonce_youtube"):
        try:
            clients["google"] = YouTube(etat)
            etat["bande_annonce_youtube"] = clients["google"].bande_annonce()
            ecrire_etat(etat)
            print("youtube : bande-annonce publiée")
        except (Refus, KeyError, OSError) as ex:
            rates.append("bande-annonce")
            print(f"ÉCHEC youtube, bande-annonce : {masquer(str(ex))}")
    if "youtube" in actives and etat.get("a_ranger"):
        try:
            if "google" not in clients:
                clients["google"] = YouTube(etat)
            clients["google"].completer_liste()
            ecrire_etat(etat)
        except (Refus, KeyError) as ex:
            print("  liste de lecture :", masquer(str(ex)))
    for p in PLATEFORMES:
        if p not in actives:
            continue
        for n in en_attente(etat, p):
            try:
                if p in ("youtube", "shorts"):
                    if "google" not in clients:
                        clients["google"] = YouTube(etat)
                    ident = clients["google"].long(n) if p == "youtube" else clients["google"].court(n)
                else:
                    acces = InstagramSeul if p == "instagram" and os.environ.get("INSTAGRAM_JETON") else Meta
                    if acces not in clients:
                        clients[acces] = acces()
                    if p == "instagram":
                        for i in range(len(etat.get("accueil", [])), len(ACCUEIL)):
                            etat.setdefault("accueil", []).append(clients[acces].accueil(i + 1, ACCUEIL[i]))
                            ecrire_etat(etat)
                            print(f"instagram : image de bienvenue {i + 1} publiée")
                    ident = getattr(clients[acces], p)(n)
            except (Refus, KeyError, OSError) as ex:
                rates.append(p)
                print(f"ÉCHEC {p}, chapitre {n} : {masquer(str(ex))}")
                break  # on garde l'ordre des chapitres, nouvel essai demain
            etat["envois"][p][str(n)] = ident
            ecrire_etat(etat)
            print(f"{p} : chapitre {n} publié")
    if rates:
        print("À reprendre demain automatiquement :", ", ".join(rates))
    return 1 if rates else 0


if __name__ == "__main__":
    os.chdir(ICI)
    sys.exit({"verifier": verifier, "preparer": preparer, "diffuser": diffuser}[sys.argv[1]]())
