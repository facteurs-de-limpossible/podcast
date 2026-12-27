"""Essai à blanc : faux Google et faux Meta en local, pour vérifier tout le parcours sans rien publier.

Usage : python tests/faux_reseau.py <dossier de travail contenant une copie complète du robot>
"""
import json, os, re, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

D = Path(sys.argv[1]).resolve()
JOURNAL, PANNES = [], set()


class H(BaseHTTPRequestHandler):
    apple = False  # le podcast est-il validé par Apple ?

    def log_message(self, *a):
        pass

    def rep(self, o, code=200, entetes=None):
        b = json.dumps(o).encode()
        self.send_response(code)
        for k, v in (entetes or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def tout(self):
        n = int(self.headers.get("Content-Length") or 0)
        lu, corps = 0, b""
        while lu < n:
            x = self.rfile.read(min(1 << 20, n - lu))
            lu += len(x)
            corps = (corps + x)[:4000]
        p = self.path
        JOURNAL.append((self.command, p, lu, corps, dict(self.headers)))
        moi = f"http://127.0.0.1:{self.server.server_port}"
        for motif in PANNES:
            if motif in p:
                return self.rep({"error": {"message": "panne simulée jeton-secret-meta"}}, 400)
        if p.startswith("/lookup"):
            return self.rep({"results": [{"collectionId": r["apple_id"]}] if H.apple else []})
        if p == "/token":
            return self.rep({"access_token": "acces"})
        if p.startswith("/upload/youtube/v3/videos"):
            return self.rep({}, 200, {"Location": moi + "/envoi-yt"})
        if p.startswith("/site/"):
            f = D / "_site" / p[6:]
            return self.rep({}, 200 if f.is_file() else 404)
        if p.startswith("/ig/me"):
            return self.rep({"user_id": "IGSEUL", "username": "essai"})
        if p.startswith("/me"):
            return self.rep({"id": "PAGE", "instagram_business_account": {"id": "IG"}})
        if "status_code" in p:
            H.k = getattr(H, "k", 0) + 1
            return self.rep({"status_code": "FINISHED" if H.k % 2 == 0 else "IN_PROGRESS"})
        self.rep({"id": f"id{len(JOURNAL)}", "video_id": "FB1", "success": True})

    do_GET = do_POST = do_PUT = do_HEAD = tout


s = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=s.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{s.server_port}"
r = json.loads((D / "reglages.json").read_text("utf8"))
r["site"] = U + "/site"
(D / "reglages.json").write_text(json.dumps(r), "utf8")
ENV = {**os.environ, "BASE_APPLE": U, "BASE_GOOGLE": U, "BASE_GOOGLE_JETON": U + "/token", "BASE_META": U, "BASE_INSTAGRAM": U + "/ig", "BASE_META_ENVOI": U + "/fb", "PAUSE": "0", "ESSAI": "1",
       "YOUTUBE_CLIENT_ID": "ci", "YOUTUBE_CLIENT_SECRET": "secret-yt", "YOUTUBE_REFRESH_TOKEN": "refresh", "META_JETON_PAGE": "jeton-secret-meta",
       "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}


def jour(date, attendu=0, accueil=0):
    JOURNAL.clear()
    sortie = ""
    for c in ("preparer", "diffuser"):
        x = subprocess.run([sys.executable, "publier.py", c], cwd=D, env={**ENV, "DATE_ESSAI": date + "T16:30:00"}, capture_output=True, text=True)
        sortie += x.stdout + x.stderr
        code = x.returncode
        if c == "preparer":
            assert code == 0, sortie
    assert code == attendu, sortie
    assert "secret" not in sortie, "un jeton apparaît dans le journal"
    assert sum(b"image_url" in j[3] for j in JOURNAL) == accueil, sortie
    e = json.loads((D / "donnees/etat.json").read_text("utf8"))
    print(date, "sortis", list(e["sorties"]), {k: list(v) for k, v in e["envois"].items()}, flush=True)
    return e, sortie


(D / "donnees/etat.json").unlink(missing_ok=True)
e, t = jour("2027-01-08")
assert e["bande_annonce_youtube"] and list(e["envois"]["youtube"]) == []
assert not e["sorties"] and "bande-annonce" in (D / "_site/feed.xml").read_text("utf8")
assert not e.get("a_ranger")
assert "pas encore validé" in t and not e.get("lancement")
PANNES.add("/lookup")
e, t = jour("2027-01-09")
assert "Apple ne répond pas" in t and not e["sorties"]
PANNES.clear()
H.apple = True
PANNES.update({"media_publish", "/playlistItems"})
e, t = jour("2027-01-11", 1, accueil=1)
assert list(e["sorties"]) == ["1", "2", "3"] and list(e["envois"]["youtube"]) == ["1", "2", "3"] and not e["envois"]["instagram"]
assert list(e["envois"]["facebook"]) == ["1"] and "***" in t
assert len(e["a_ranger"]) == 3  # liste de lecture en panne : les vidéos sont parties, le rangement attend
v = next(j for j in JOURNAL if j[1].startswith("/upload/youtube/v3/videos"))
f = json.loads(v[3])
assert f["status"]["selfDeclaredMadeForKids"] is True and f["status"]["containsSyntheticMedia"] is True
PANNES.clear()
e, _ = jour("2027-01-11", accueil=3)  # deuxième passage le même jour : rien de nouveau, seulement la reprise d'Instagram
assert len(e["sorties"]) == 3 and list(e["envois"]["instagram"]) == ["1"] and not e["a_ranger"]
assert sum(j[1].startswith("/upload/youtube/v3/videos") for j in JOURNAL) == 1  # un seul extrait, aucun chapitre renvoyé
e, _ = jour("2027-01-12")
assert len(e["sorties"]) == 3  # mardi : pas de chapitre
e, _ = jour("2027-01-13")
assert len(e["sorties"]) == 4 and list(e["envois"]["youtube"]) == ["1", "2", "3", "4"]
m = next(j for j in JOURNAL if j[1] == "/IG/media")
assert b"is_ai_generated=true" in m[3] and b"media_type=REELS" in m[3]
assert b"cover_url=" in m[3] and (D / "_site/extraits/003.jpg").stat().st_size > 50_000
assert not [j for j in JOURNAL if "jeton" in j[1]], "un jeton est passé dans une adresse"
flux = (D / "_site/feed.xml").read_text("utf8")
assert len(re.findall("<item>", flux)) == 5
# Instagram seul, sans Page Facebook
ENV["META_JETON_PAGE"], ENV["INSTAGRAM_JETON"] = "", "IG-jeton-secret-insta"
avant = len(e["envois"]["facebook"])
e, _ = jour("2027-01-14")
assert len(e["envois"]["facebook"]) == avant and len(e["envois"]["instagram"]) == 4
assert any(j[1] == "/ig/IGSEUL/media_publish" for j in JOURNAL) and not [j for j in JOURNAL if j[1].startswith(("/me", "/PAGE"))]
assert len(e["accueil"]) == 3 and not (D / "_site/accueil").exists()
assert e["lancement"] == "2027-01-11" and "podcasts.apple.com/fr/podcast/id" in (D / "_site/index.html").read_text("utf8")
print("ESSAI À BLANC RÉUSSI")
