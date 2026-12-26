"""Choisit l'extrait de chaque chapitre et cale ses sous-titres sur le texte du script.

Entrées : les mots horodatés par Whisper (NNN.json : dur, s0, w) et les scripts audio.
Sortie : donnees/extraits.json. À lancer une seule fois.
Usage : python extraits.py <dossier_whisper> <dossier_scripts>
"""
import difflib, json, re, sys, unicodedata
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
MINI, IDEAL, MAXI = 38, 52, 62


def norme(m):
    m = unicodedata.normalize("NFD", m.lower().replace("œ", "oe"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in m if not unicodedata.combining(c)))


def couper(texte, maxi=58):
    """Coupe une réplique en sous-titres : d'abord aux fins de phrase, puis aux virgules, puis au milieu."""
    def scinder(t, motif):
        return [x for x in re.split(motif, t) if x]
    out = []
    for ph in scinder(texte, r"(?<=[.!?…])\s+(?=[^\s])"):
        if len(ph) <= maxi:
            out.append(ph)
            continue
        cur = ""
        for bout in scinder(ph, r"(?<=[,;:])\s+"):
            if len(bout) > maxi and len(cur) < 22:  # un petit début de phrase ne reste pas seul
                bout, cur = f"{cur} {bout}".strip(), ""
            while len(bout) > maxi:
                k = bout.rfind(" ", 0, min(maxi, len(bout) // 2 + 12))
                if cur:
                    out.append(cur)
                    cur = ""
                out.append(bout[:k])
                bout = bout[k + 1:]
            if cur and len(cur) + len(bout) + 1 > maxi:
                out.append(cur)
                cur = bout
            else:
                cur = f"{cur} {bout}".strip()
        if cur:
            out.append(cur)
    # regrouper les tout petits morceaux (« Toum. Toum. »)
    res = []
    for x in out:
        if res and (len(res[-1]) + len(x) < 34 or not norme(x)):
            res[-1] += " " + x
        else:
            res.append(x)
    return res


def chapitre(n, w, scripts):
    brut = [l.strip() for l in (scripts / f"Chapitre_{n:02d}_script.txt").read_text("utf8").splitlines() if l.strip() and l[0] != "#"]
    rep, pause = [], False
    for l in brut:
        if "|" not in l:
            pause = pause or l.startswith("PAUSE")
            continue
        rep.append((l.split("|", 1)[1].strip(), pause))
        pause = False
    rep = rep[:25] if n == 100 else rep[-30:]
    blocs = []  # (texte, début de réplique, après une pause)
    for t, p in rep:
        for i, x in enumerate(couper(t)):
            blocs.append((x, i == 0, p and i == 0))
    mots = [(norme(m), i) for i, (t, _, _) in enumerate(blocs) for m in re.split(r"[\s'’-]+", t)]
    mots = [m for m in mots if m[0]]
    oui = []
    for a, b, x in w["w"]:
        if x.strip().lower() == "sous" and b >= w["dur"] - 1:  # hallucination connue de Whisper sur le silence final
            break
        parts = [norme(p) for p in re.split(r"[\s'’-]+", x)]
        parts = [p for p in parts if p]
        for k, p in enumerate(parts):
            oui.append((p, a + (b - a) * k / len(parts), b))
    sm = difflib.SequenceMatcher(None, [m[0] for m in mots], [o[0] for o in oui], autojunk=False)
    premier, dernier, vus, tot = {}, {}, {}, {}
    pos = {}
    for i, (_, b) in enumerate(mots):
        tot[b] = tot.get(b, 0) + 1
        pos.setdefault(b, i)
    for i, j, k in sm.get_matching_blocks():
        for d in range(k):
            b = mots[i + d][1]
            vus[b] = vus.get(b, 0) + 1
            if b not in premier:
                premier[b] = (oui[j + d][1], i + d - pos[b])
            dernier[b] = oui[j + d][2]
    # début de chaque bloc : premier mot reconnu, corrigé des mots manqués avant lui
    deb = {}
    for b in premier:
        t, manque = premier[b]
        deb[b] = max(t - manque * .28, dernier.get(b - 1, 0)) if manque else t
    if n != 100:  # la formule de fin, toujours la même : placée depuis la fin si Whisper l'a manquée
        for k, avance in ((1, 1.9), (2, 3.9)):
            if len(blocs) - k not in deb:
                deb[len(blocs) - k] = w["dur"] - avance
    bs = sorted(deb)
    if not bs:
        return None, 0
    for b in range(bs[0], bs[-1]):  # blocs non reconnus : interpolés entre leurs voisins
        if b not in deb:
            av = max(x for x in deb if x < b)
            ap = min(x for x in bs if x > b)
            deb[b] = deb[av] + (deb[ap] - deb[av]) * (b - av) / (ap - av)
    fin_audio = w["dur"]
    cand = []
    for b in sorted(deb):
        if b == bs[0] and n != 100:
            continue
        d = fin_audio - deb[b]
        if not blocs[b][1] and not blocs[b - 1][0].rstrip().endswith((".", "!", "?", "…", "»")):
            continue
        if n == 100 or MINI <= d <= MAXI:
            silence = deb[b] - dernier.get(b - 1, deb[b])
            cand.append((abs(d - IDEAL) - 14 * blocs[b][2] - 6 * blocs[b][1] - 6 * min(max(silence, 0), 1), b))
    if n == 100:
        # après le résumé du chapitre précédent, qui dévoilerait la fin de l'histoire
        b0 = next(b for b in bs if blocs[b][0].startswith("Voici le centième"))
        b1 = max((b for b in deb if 30 < deb[b] - deb[b0] < 62 and blocs[b][0][0].isupper()), key=lambda b: (blocs[b][1], b))
        debut, fin = max(deb[b0] - .15, 0), deb[b1] - .12
        choix = range(b0, b1)
    else:
        b0 = min(cand)[1]
        avant = dernier.get(b0 - 1, 0)
        debut, fin = max(deb[b0] - .18, min(avant + .03, deb[b0] - .03)), fin_audio
        choix = range(b0, len(blocs))
    lignes = []
    for b in choix:
        if b not in deb:
            continue
        lignes.append([round(deb[b] - .06, 2), 0, blocs[b][0]])
    for i, l in enumerate(lignes):
        l[1] = lignes[i + 1][0] if i + 1 < len(lignes) else round(fin, 2)
        l[1] = round(max(l[1], l[0] + .3), 2)
    q = sum(vus.get(b, 0) for b in choix) / max(1, sum(tot.get(b, 0) for b in choix))
    return dict(debut=round(debut, 2), fin=round(fin, 2), lignes=lignes), q


if __name__ == "__main__":
    src, scripts = Path(sys.argv[1]), Path(sys.argv[2])
    out = {}
    for f in sorted(src.glob("[0-9]*.json")):
        n = int(f.stem)
        e, q = chapitre(n, json.loads(f.read_text("utf8")), scripts)
        out[n] = e
        # durées de sous-titre anormales : à regarder
        v = [(round(b - a, 1), t) for a, b, t in e["lignes"] if b - a < .45 or b - a > 7.5 or len(t) / (b - a) > 27]
        print(f"{n:3d} {e['fin'] - e['debut']:5.1f}s accord {q:.0%}  {e['lignes'][0][2][:50]!r}", v[:4] or "")
    (ICI / "donnees/extraits.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("},", "},\n"), "utf8")
