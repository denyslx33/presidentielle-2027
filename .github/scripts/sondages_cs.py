"""Robot sondages, sans Claude.
Surveille la liste de la Commission des sondages. Pour chaque nouvelle notice d'intentions de vote
à la présidentielle, il lit le PDF officiel, demande à l'IA gratuite de Cloudflare d'en extraire les
chiffres publiés, puis vérifie tout lui-même avant d'écrire quoi que ce soit.

Mode ESSAI (par défaut) : le résultat va dans data/cs-essai.json pour comparaison, rien n'est publié.
Mode PUBLIER (variable CS_PUBLIER=1) : le sondage validé est ajouté à data/ajouts.csv.
"""
import csv, io, json, os, re, sys, unicodedata, urllib.request, datetime as dt

BASE = "https://www.commission-des-sondages.fr"
UA = {"User-Agent": "Mozilla/5.0 (NousVotons robot sondages)"}
ETAT = "data/cs-etat.json"
ESSAI = "data/cs-essai.json"
AJOUTS = "data/ajouts.csv"
MV = "https://raw.githubusercontent.com/MieuxVoter/presidentielle2027/refs/heads/main/presidentielle2027.csv"
API = os.environ.get("PUSH_API", "").rstrip("/")
TOK = os.environ.get("SEND_TOKEN", "")
PUBLIER = os.environ.get("CS_PUBLIER") == "1"
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"]


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("’", "'").strip()


def get(url, data=None, headers=None):
    h = dict(UA, **(headers or {}))
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=120).read()


def notices():
    html = get(BASE + "/notices/").decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'href="([^"]*/medias/fichiers/add/(\d+))"[^>]*>(.*?)</a>', html, re.S):
        titre = re.sub(r"<[^>]+>|\s+", " ", m.group(3)).strip()
        # le site a changé ses liens (« /medias/… » au lieu de « /notices/medias/… ») : on accepte les deux
        out.append({"id": int(m.group(2)), "url": m.group(1) if m.group(1).startswith("http") else BASE + ("" if m.group(1).startswith("/") else "/") + m.group(1), "titre": titre})
    return out


def est_iv(titre):
    """Notice d'intentions de vote présidentielle (pas un duel isolé, un baromètre ou une popularité)."""
    t = norm(titre)
    # Elabe titre ses notices « Les Français et l'élection présidentielle » : on les tente aussi,
    # l'extraction ne garde que des hypothèses complètes dont le total fait 100
    return t.split(" ", 1)[-1].startswith("pres iv") or "intentions de vote" in t or ("election presidentielle" in t and "elabe" in t)


def ia(system, prompt, maxi=2500):
    r = get(API + "/ai", data=json.dumps({"system": system, "prompt": prompt, "max": maxi}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOK})
    return json.loads(r).get("texte", "")


def texte_pdf(data):
    import pdfplumber
    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for p in pdf.pages[:40]:
            pages.append(p.extract_text() or "")
    return pages


SYSTEM = """Tu extrais les résultats d'une notice officielle de sondage d'intentions de vote à l'élection présidentielle française de 2027.
Réponds UNIQUEMENT avec un objet JSON valide, sans aucun texte autour, au format :
{"institut": "...", "commanditaire": "...", "debut": "AAAA-MM-JJ", "fin": "AAAA-MM-JJ", "echantillon": 1234,
 "hypotheses": [{"tour": "1er Tour", "scores": {"Prénom Nom": 12.5, "...": 0.5}}, {"tour": "2nd Tour", "scores": {"A": 55, "B": 45}}]}
Règles strictes :
- Prends uniquement la colonne des résultats PUBLIÉS (souvent appelée « Publié », « Ensemble », « en % des suffrages exprimés » ou la dernière colonne redressée). Jamais les colonnes « Brut ».
- Les scores sont en % des suffrages exprimés. « <1 » ou « < 1 % » s'écrit 0.5.
- Une hypothèse = un tableau de premier tour avec sa propre liste de candidats. Les duels de second tour sont des hypothèses « 2nd Tour » à deux candidats.
- N'invente rien : si une valeur est illisible, n'inclus pas l'hypothèse. Ignore les rappels de 2022, les reconstitutions de vote, les sous-populations et les lignes « ne se prononcent pas ».
- echantillon = nombre de personnes inscrites interrogées (base des intentions de vote)."""


def candidats_connus(mv_rows):
    """Nom complet et parti tels qu'écrits dans le CSV Mieux Voter (référence de l'appli)."""
    ref = {}
    for r in mv_rows:
        n = r.get("complete_name") or r.get("candidat")
        if n:
            ref.setdefault(norm(n), (n, r.get("parti", "")))
    return ref


def associer(nom, ref):
    k = norm(nom)
    if k in ref:
        return ref[k]
    fam = k.split()[-1] if k.split() else k
    hits = [v for kk, v in ref.items() if kk.split()[-1:] == [fam]]
    return hits[0] if len(hits) == 1 else None


def institut_mv(nom, mv_rows):
    instituts = {r["nom_institut"] for r in mv_rows}
    k = norm(nom).replace("toluna", "").replace("-", " ").strip()
    for i in sorted(instituts, key=len, reverse=True):
        if norm(i) in k or k in norm(i) or norm(i).split()[0] == k.split()[0]:
            return i
    return nom.strip()


def valider(res, ref, mv_rows):
    """Renvoie (lignes_csv, problèmes). Aucune ligne si le moindre doute."""
    pb = []
    try:
        debut = dt.date.fromisoformat(res["debut"]); fin = dt.date.fromisoformat(res["fin"])
    except Exception:
        return [], ["dates illisibles"]
    if not (dt.date(2026, 1, 1) <= debut <= fin <= dt.date.today()) or (dt.date.today() - fin).days > 45:
        pb.append("dates hors période")
    ech = res.get("echantillon")
    if not isinstance(ech, (int, float)) or not 300 <= ech <= 20000:
        pb.append("échantillon douteux")
    inst = institut_mv(res.get("institut", ""), mv_rows)
    lignes, n1, n2 = [], 0, 0
    for h in res.get("hypotheses", []):
        sc = h.get("scores") or {}
        tour = "2nd Tour" if "2" in str(h.get("tour", "")) else "1er Tour"
        tot = sum(float(v) for v in sc.values() if isinstance(v, (int, float)))
        if tour == "1er Tour":
            if len(sc) < 5 or not 96 <= tot <= 104:
                pb.append(f"hypothèse 1er tour rejetée (total {tot:.1f}, {len(sc)} candidats)"); continue
            n1 += 1; hyp = f"H{n1}"
        else:
            if len(sc) != 2 or not 98 <= tot <= 102:
                pb.append(f"duel rejeté (total {tot:.1f})"); continue
            n2 += 1; hyp = f"H2_{n2}"
        rows = []
        for nom, v in sc.items():
            a = associer(nom, ref)
            if not a or not isinstance(v, (int, float)) or not 0 <= v <= 70:
                pb.append(f"candidat inconnu ou score anormal : {nom} {v}"); rows = None; break
            rows.append([res["debut"], res["fin"], inst, res.get("commanditaire", "").strip(), int(ech or 0), tour, hyp, a[0], a[1], v])
        if rows:
            lignes += rows
    if not lignes:
        pb.append("aucune hypothèse valide")
    return (lignes if not pb or n1 else []), pb


def deja_la(inst, fin, mv_rows):
    for r in mv_rows:
        if r["nom_institut"] == inst and r["fin_enquete"] == fin:
            return True
    try:
        for r in csv.DictReader(open(AJOUTS, encoding="utf-8")):
            if r["nom_institut"] == inst and r["fin_enquete"] == fin:
                return True
    except FileNotFoundError:
        pass
    return False


def alerte(titre, corps):
    if not (API and TOK):
        return
    msg = {"topic": "gardien", "title": titre, "body": corps, "url": "./#sondages", "tag": "robot-sondages", "urgent": True}
    try:
        get(API + "/send", data=json.dumps(msg).encode(), headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOK, "User-Agent": "NousVotons-Alertes/1.0"})
    except Exception as e:
        print("alerte non envoyée", e)


def traiter(n, mv_rows, ref):
    data = get(n["url"])
    pages = texte_pdf(data)
    utiles = [p for p in pages if re.search(r"intentions? de vote|premier tour|1er tour|second tour|2nd tour", p, re.I)]
    corps = ("\n\n---- page ----\n".join(utiles or pages))[:24000]
    brut = ia(SYSTEM, f"Titre de la notice : {n['titre']}\n\nTexte du PDF :\n{corps}")
    if isinstance(brut, dict):
        res = brut
    else:
        m = re.search(r"\{.*\}", str(brut), re.S)
        if not m:
            return {"notice": n, "statut": "illisible", "ia": str(brut)[:500]}
        try:
            res = json.loads(m.group(0))
        except Exception:
            return {"notice": n, "statut": "json invalide", "ia": str(brut)[:500]}
    lignes, pb = valider(res, ref, mv_rows)
    inst = institut_mv(res.get("institut", ""), mv_rows)
    if lignes and deja_la(inst, res.get("fin"), mv_rows):
        return {"notice": n, "statut": "déjà présent", "institut": inst, "fin": res.get("fin"), "problemes": pb, "extrait": res, "lignes": lignes}
    return {"notice": n, "statut": "valide" if lignes else "rejeté", "problemes": pb, "extrait": res, "lignes": lignes}


def main():
    mv_rows = list(csv.DictReader(io.StringIO(get(MV).decode("utf-8"))))
    ref = candidats_connus(mv_rows)
    # Ménage : un sondage ajouté par nous et que Mieux Voter a repris depuis est retiré de ajouts.csv,
    # pour ne jamais l'avoir en double dans l'appli (même institut, même date de fin)
    try:
        mv = {(r["fin_enquete"], r["nom_institut"].lower()) for r in mv_rows}
        lignes = open(AJOUTS, encoding="utf-8").read().splitlines()
        garde = [lignes[0]] + [l for l in lignes[1:] if l.strip() and (lambda c: (c[1], c[2].lower()) not in mv)(next(csv.reader([l])))]
        if len(garde) < len(lignes):
            open(AJOUTS, "w", encoding="utf-8").write("\n".join(garde) + "\n")
            print("ménage :", len(lignes) - len(garde), "lignes reprises par Mieux Voter")
    except Exception as e:
        print("ménage impossible", e)
    try:
        etat = json.load(open(ETAT, encoding="utf-8"))
    except FileNotFoundError:
        etat = {}
    toutes = notices()
    ns = [n for n in toutes if est_iv(n["titre"])]
    # Auto-contrôle : si la page ne donne plus aucune notice (le site a changé), on prévient le gardien
    # une fois par jour, pour qu'une panne silencieuse comme celle de décembre ne puisse plus durer.
    if len(toutes) < 5:
        jour = dt.date.today().isoformat()
        if etat.get("alerte_vide") != jour:
            alerte("Robot sondages à vérifier", f"La page des notices de la Commission ne donne que {len(toutes)} notice(s) : le site a peut-être changé. Les nouveaux sondages n'arrivent plus seuls.")
            etat["alerte_vide"] = jour
            json.dump(etat, open(ETAT, "w", encoding="utf-8"), indent=1)
        print("page des notices vide ou illisible :", len(toutes)); return
    vus = set(etat.get("vus", []))
    force = os.environ.get("CS_NOTICE")
    if not vus and not force:
        etat["vus"] = sorted(n["id"] for n in ns)
        json.dump(etat, open(ETAT, "w", encoding="utf-8"), indent=1)
        print("premier passage : notices existantes mémorisées", len(ns)); return
    def recente(n):
        """Notice publiée il y a moins de 10 jours (date lue dans le titre, ex. « 26 novembre »)."""
        m = re.search(r"(\d{1,2})(?:er)? (" + "|".join(MOIS) + r")", norm(n["titre"]))
        if not m:
            return True
        aujourd = dt.date.today()
        for an in (aujourd.year, aujourd.year - 1):
            try:
                d = dt.date(an, MOIS.index(m.group(2)) + 1, int(m.group(1)))
            except ValueError:
                return True
            if d <= aujourd + dt.timedelta(days=1):
                return (aujourd - d).days <= 10
        return True
    for n in ns:
        if n["id"] not in vus and not recente(n):
            vus.add(n["id"])
    a_faire = [n for n in ns if str(n["id"]) == force] if force else [n for n in ns if n["id"] not in vus]
    if not a_faire:
        etat["vus"] = sorted(vus)
        json.dump(etat, open(ETAT, "w", encoding="utf-8"), indent=1)
        print("rien de nouveau"); return
    if not (API and TOK):
        print("PUSH_API ou SEND_TOKEN manquant"); return
    try:
        essais = json.load(open(ESSAI, encoding="utf-8"))
    except FileNotFoundError:
        essais = []
    for n in a_faire[:3]:
        print("notice", n["id"], n["titre"])
        try:
            r = traiter(n, mv_rows, ref)
        except Exception as e:
            r = {"notice": n, "statut": "erreur", "erreur": str(e)[:300]}
            if "liaison AI" in str(e) or "HTTP Error 5" in str(e):
                print("IA indisponible, on réessaiera :", e); continue
        r["quand"] = dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ")
        print(json.dumps({k: v for k, v in r.items() if k != "lignes"}, ensure_ascii=False)[:1500])
        if r["statut"] == "valide" and PUBLIER:
            with open(AJOUTS, "a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                for l in r["lignes"]:
                    w.writerow(l + [n["url"]])
            top = sorted({(l[7], l[9]) for l in r["lignes"] if l[6] == "H1"}, key=lambda x: -x[1])[:3]
            j = r['lignes'][0][1].split("-")
            fr = lambda v: f"{v:g}".replace(".", ",")
            alerte("Sondage ajouté, à vérifier", f"{r['lignes'][0][2]} du {j[2]}/{j[1]}. En tête : " + ", ".join(f"{a} {fr(b)} %" for a, b in top) + ".")
        elif r["statut"] in ("rejeté", "illisible", "json invalide", "erreur"):
            alerte("Robot sondages : à vérifier", f"{n['titre']} : {r['statut']}. Mieux Voter prendra le relais.")
        essais.append(r)
        vus.add(n["id"])
    etat["vus"] = sorted(vus)
    json.dump(etat, open(ETAT, "w", encoding="utf-8"), indent=1)
    json.dump(essais[-30:], open(ESSAI, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
