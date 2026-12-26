"""Vérifie que le robot peut se connecter à la chaîne YouTube. Lecture seule : rien n'est publié, aucun code n'est affiché."""
import json, os, sys, urllib.error, urllib.parse, urllib.request

NOMS = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")


def lire(url, corps=None, entetes=None):
    donnees = urllib.parse.urlencode(corps).encode() if corps else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=donnees, headers=entetes or {}), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as ex:
        try:
            err = json.loads(ex.read()).get("error", "")
        except ValueError:
            err = ""
        sys.exit(f"REFUS {ex.code} : {err.get('message', '') if isinstance(err, dict) else err}")


def main():
    v = {n: os.environ.get(n, "") for n in NOMS}
    for n in NOMS:
        print(f"{n} : {'présent' if v[n] else 'ABSENT'}{', avec des espaces en trop' if v[n] != v[n].strip() else ''}")
    if not all(v.values()):
        sys.exit("Il manque un secret.")
    j = lire("https://oauth2.googleapis.com/token", {"client_id": v[NOMS[0]], "client_secret": v[NOMS[1]],
                                                     "refresh_token": v[NOMS[2]], "grant_type": "refresh_token"})
    print("Autorisation accordée :", j.get("scope"))
    print("Expiration annoncée du code :", j.get("refresh_token_expires_in", "aucune"))
    chaines = lire("https://www.googleapis.com/youtube/v3/channels?part=snippet,status&mine=true",
                   entetes={"Authorization": "Bearer " + j["access_token"]}).get("items", [])
    if not chaines:
        sys.exit("Ce compte n'a pas de chaîne YouTube.")
    for c in chaines:
        s = c["status"]
        print("Chaîne :", c["snippet"]["title"], c["snippet"].get("customUrl"), "| visibilité :", s.get("privacyStatus"),
              "| vidéos de plus de 15 min :", s.get("longUploadsStatus"), "| pour enfants :", s.get("selfDeclaredMadeForKids", s.get("madeForKids")))


if __name__ == "__main__":
    main()
