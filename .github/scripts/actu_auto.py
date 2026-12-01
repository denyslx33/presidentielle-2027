"""« L'essentiel » écrit sans Claude.
Regroupe les titres du fil d'actu qui parlent du même fait (au moins 2 médias différents),
et publie le TITRE EXACT du média le plus fiable du groupe, avec son nom. Aucune phrase n'est écrite par une IA :
rien ne peut être inventé. Garde-fous : au moins 3 médias différents sur le même fait, pas de direct, vidéo,
tribune ou édito, pas de sondage ni de pourcentage, et le candidat doit être nommé dans le titre retenu.

Mode ESSAI (par défaut) : écrit dans data/actu-essai.json, l'appli ne change pas.
Mode PUBLIER (ACTU_PUBLIER=1) : ajoute en tête de data/actu.json."""
import json, os, re, unicodedata, urllib.request, datetime as dt

API = os.environ.get("PUSH_API", "").rstrip("/")
TOK = os.environ.get("SEND_TOKEN", "")
PUBLIER = os.environ.get("ACTU_PUBLIER") == "1"
TEST = os.environ.get("ACTU_TEST") == "1"
SORTIE = "data/actu.json" if PUBLIER else "data/actu-essai.json"
PARIS = dt.timezone(dt.timedelta(hours=1))
PRIO = ["AFP", "Le Monde", "franceinfo", "Le Figaro", "Libération", "Ouest-France", "Le Parisien", "20 Minutes",
        "Public Sénat", "LCP", "France 24", "RFI", "Les Échos", "L'Opinion", "La Croix", "BFMTV", "TF1 Info", "Europe 1", "RTL"]
VIDES = set("""le la les un une des du de d l au aux et ou en dans sur pour par avec sans sous ce cette ces son sa ses leur leurs
qui que quoi dont est sont a ont pas plus ne se s il elle ils elles on nous vous je tu y apres avant contre entre vers chez
presidentielle 2027 direct video info exclusif candidat candidate election campagne selon face veut dit fait""".split())


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("’", "'")


def mots(t):
    return {w for w in re.findall(r"[a-z0-9]+", norm(t)) if len(w) > 3 and w not in VIDES}


def ia(system, prompt):
    req = urllib.request.Request(API + "/ai", data=json.dumps({"system": system, "prompt": prompt, "max": 300}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOK, "User-Agent": "NousVotons-Actu/1.0"})
    r = json.loads(urllib.request.urlopen(req, timeout=90).read()).get("texte", "")
    if isinstance(r, dict):
        return r.get("texte") or ""
    m = re.search(r"\{.*\}", r, re.S)
    if m:
        try:
            return json.loads(m.group(0)).get("texte", "")
        except Exception:
            pass
    return r.strip()


SYSTEM = """Tu rédiges une seule phrase d'actualité, en français, pour une application neutre sur l'élection présidentielle 2027.
On te donne plusieurs titres de presse qui racontent le même fait. Écris UNE phrase factuelle et neutre qui résume ce fait commun.
Règles strictes :
- N'ajoute aucune information absente des titres. Aucun avis, aucun adjectif de jugement.
- Aucun chiffre ni pourcentage de sondage.
- Pas de tiret comme séparateur. Les citations entre « » seulement si elles figurent dans les titres.
- Entre 80 et 200 caractères, terminée par un point. Commence par le nom de la personne concernée.
- La phrase doit dire précisément qui fait quoi : reprends les éléments concrets des titres (personnes, lieux, objets, citations courtes).
Exemples du ton attendu :
Titres : « Présidentielle 2027 : Gabriel Attal accuse Édouard Philippe de "torpiller" la primaire » / « Attal s'en prend à Philippe sur la primaire »
Réponse : {"texte": "Gabriel Attal accuse Édouard Philippe de « torpiller » la primaire de la droite et du centre."}
Titres : « Marine Le Pen lance le mouvement jeunes de sa campagne » / « Le Pen face aux jeunes du RN : "ne jamais se présenter comme des victimes" »
Réponse : {"texte": "Marine Le Pen lance le mouvement de jeunesse de sa campagne et appelle ses membres à ne « jamais se présenter comme des victimes »."}
Réponds uniquement avec un JSON : {"texte": "..."}"""


def groupes(items):
    """Regroupe les titres d'un même fait : candidat commun et au moins 3 mots importants en commun."""
    gs = []
    for it in items:
        m = mots(it["t"])
        for g in gs:
            if set(it.get("qui", [])) & g["qui"] and len(m & g["mots"]) >= 3:
                g["items"].append(it); g["mots"] |= m; g["qui"] |= set(it.get("qui", [])); break
        else:
            gs.append({"items": [it], "mots": set(m), "qui": set(it.get("qui", []))})
    return gs


def phrase_ok(p, titres):
    if not 50 <= len(p) <= 230 or not p.endswith("."):
        return "longueur"
    if re.search(r"[—–]| - ", p):
        return "tiret"
    if "%" in p or re.search(r"\bpour ?cent\b", norm(p)):
        return "pourcentage"
    source = norm(" ".join(titres))
    for w in re.findall(r"(?<![.!?] )(?<!^)\b([A-ZÀ-Ý][\w'’-]{2,})", p):
        if norm(w).split("'")[-1] not in source:
            return "nom absent des titres : " + w
    for n in re.findall(r"\d+", p):
        if n not in source:
            return "nombre absent des titres : " + n
    return None


EXCLU = re.compile(r"\b(direct|en direct|live|vid[eé]o|replay|podcast|tribune|[eé]dito|chronique|opinion|billet|humeur|quiz|sondage|barom[eè]tre)\b", re.I)


def titre_ok(it):
    t, u = it["t"], it["u"].lower()
    if EXCLU.search(t) or any(x in u for x in ("/direct", "direct-", "/video", "video-", "/live", "/podcast", "/opinion", "/tribune", "/idees/", "/debats/", "/editorial")):
        return False
    # format tribune ou interview : « Nom, fonction : « … » »
    if re.match(r"^[^:«»]{3,80}, [^:«»]{3,60} ?: ?«", t):
        return False
    if "%" in t or re.search(r"\bpour ?cent\b", norm(t)):
        return False
    return 25 <= len(t) <= 200


def noms():
    c = json.load(open("data/candidats.json", encoding="utf-8"))
    out = {}
    for x in c.get("principaux", []) + c.get("reserve", []):
        n = norm(x["nom"]).split()
        out[x["id"]] = " ".join(n[-2:]) if n[-2:-1] in (["le"], ["de"]) else n[-1]
    return out


NOMS = {}


def main():
    NOMS.update(noms())
    flux = json.load(open("data/flux.json", encoding="utf-8")).get("items", [])
    actu = json.load(open("data/actu.json", encoding="utf-8"))
    try:
        sortie = json.load(open(SORTIE, encoding="utf-8")) if not PUBLIER else actu
    except FileNotFoundError:
        sortie = {"maj": "", "items": []}
    maintenant = dt.datetime.now(dt.timezone.utc)
    recents = [i for i in flux if i.get("qui") and (maintenant - dt.datetime.fromisoformat(i["d"].replace("Z", "+00:00"))).total_seconds() < (48 if TEST else 18) * 3600]
    deja_urls = {i["url"] for i in actu["items"] + sortie["items"]}
    deja_mots = [mots(i["texte"]) for i in (actu["items"] + sortie["items"])[:40]]
    nouveaux = []
    for g in sorted(groupes(recents), key=lambda g: -len({i["s"] for i in g["items"]})):
        sources = {i["s"] for i in g["items"]}
        if not TEST and (any(i["u"] in deja_urls for i in g["items"]) or any(len(g["mots"] & m) >= 4 for m in deja_mots)):
            continue
        if len(sources) < 3:
            continue
        bons = [i for i in g["items"] if titre_ok(i)]
        # le titre doit nommer un candidat du groupe
        cands = []
        for i in bons:
            q = [c for c in i.get("qui", []) if NOMS.get(c) and NOMS[c] in norm(i["t"])]
            # confirmé : au moins 2 AUTRES médias racontent le même fait que ce titre précis
            autres = {j["s"] for j in g["items"] if j["s"] != i["s"] and len(mots(j["t"]) & mots(i["t"])) >= 3}
            if q and len(autres) >= 2:
                cands.append((i, q))
        if not cands:
            print("NON pas de titre utilisable |", " / ".join(i["t"][:70] for i in g["items"][:3])); continue
        ref, qui = sorted(cands, key=lambda x: (PRIO.index(x[0]["s"]) if x[0]["s"] in PRIO else 99, x[0]["d"]))[0]
        p = re.sub(r"\s+", " ", ref["t"]).strip()
        print("OK  |", p, "|", ref["s"], "|", len(sources), "médias")
        jour = dt.datetime.fromisoformat(ref["d"].replace("Z", "+00:00")).astimezone(PARIS).date().isoformat()
        nouveaux.append({"date": jour, "qui": qui, "texte": p, "source": ref["s"], "url": ref["u"], "auto": True, "titre": True})
        deja_mots.append(mots(p))
        if len(nouveaux) >= 5:
            break
    if not nouveaux or TEST:
        print("rien de nouveau" if not nouveaux else "test : rien écrit"); return
    sortie["items"] = (nouveaux + sortie["items"])[:60]
    sortie["maj"] = maintenant.astimezone(PARIS).date().isoformat()
    json.dump(sortie, open(SORTIE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(len(nouveaux), "ajout(s) dans", SORTIE)


if __name__ == "__main__":
    main()
