"""Gardien : vérifie toutes les heures que les robots de l'appli tournent.
Il n'envoie une alerte (sujet « gardien », réservé au téléphone de Dénys) que si quelque chose casse,
et jamais plus d'une fois toutes les 12 heures pour le même problème."""
import json, os, subprocess, urllib.request, datetime as dt

API = os.environ.get("PUSH_API", "").rstrip("/")
TOK = os.environ.get("SEND_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "denyslx33/presidentielle-2027")
ETAT = "data/gardien-etat.json"
PARIS = dt.timezone(dt.timedelta(hours=1))
maintenant = dt.datetime.now(dt.timezone.utc)
heure = maintenant.astimezone(PARIS).hour

ROBOTS = {  # fichier du workflow : nom lisible
    "flux.yml": "Fil d'actu",
    "notifs.yml": "Alertes",
    "sondages-cs.yml": "Robot sondages",
    "actu-auto.yml": "L'essentiel automatique",
}


def gh(path):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout) if out.returncode == 0 else None


def post(chemin, corps):
    req = urllib.request.Request(API + chemin, data=json.dumps(corps).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + TOK, "User-Agent": "NousVotons-Gardien/1.0"})
    return json.loads(urllib.request.urlopen(req, timeout=90).read())


def age_h(iso):
    return (maintenant - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 3600


problemes = {}
if os.environ.get("GARDIEN_ESSAI"):
    r = post("/send", {"topic": "gardien", "title": "Gardien Nous votons", "body": "Alerte d'essai : si tu lis ça, le gardien est bien branché sur ton téléphone.", "url": "./", "tag": "gardien-essai", "urgent": True})
    print("essai :", r); raise SystemExit

# 1. Chaque robot : 3 échecs d'affilée, ou plus aucun passage depuis trop longtemps
for f, nom in ROBOTS.items():
    r = gh(f"repos/{REPO}/actions/workflows/{f}/runs?per_page=5")
    runs = [x for x in (r or {}).get("workflow_runs", []) if x.get("status") == "completed"]
    if r is None:
        problemes["api-" + f] = f"{nom} : impossible de lire l'état du robot."; continue
    if len(runs) >= 3 and all(x["conclusion"] == "failure" for x in runs[:3]):
        problemes["echec-" + f] = f"{nom} : les 3 derniers passages ont échoué."
    if f == "flux.yml" and runs and age_h(runs[0]["created_at"]) > 2:
        problemes["reveil"] = f"Le fil d'actu ne tourne plus depuis {age_h(runs[0]['created_at']):.0f} h. Le réveil Cloudflare ou le jeton GitHub a peut-être expiré."

# 2. Fil d'actu : plus aucun article nouveau en journée
try:
    flux = json.load(open("data/flux.json", encoding="utf-8"))
    dernier = max(i["d"] for i in flux.get("items", []))
    if 9 <= heure <= 22 and age_h(dernier) > 6:
        problemes["flux-vide"] = f"Aucun nouvel article dans le fil depuis {age_h(dernier):.0f} h."
    muets = [s for s, n in (flux.get("sources") or {}).items() if n == 0]
    if muets:
        problemes["sources"] = "Médias qui ne donnent plus rien : " + ", ".join(muets) + "."
except Exception as e:
    problemes["flux-lecture"] = f"Fil d'actu illisible : {e}"

# 3. L'IA Cloudflare répond-elle ?
if API and TOK:
    try:
        r = post("/ai", {"system": "Réponds uniquement OK.", "prompt": "Test", "max": 5})
        if not r.get("texte"):
            problemes["ia"] = "L'IA Cloudflare ne répond plus (réponse vide)."
    except Exception as e:
        problemes["ia"] = f"L'IA Cloudflare ne répond plus : {e}"

# Envoi, sans répéter la même alerte plus d'une fois toutes les 12 h
try:
    etat = json.load(open(ETAT, encoding="utf-8"))
except FileNotFoundError:
    etat = {}
a_dire = [(k, t) for k, t in problemes.items() if k not in etat or age_h(etat[k]) >= 12]
for k in list(etat):
    if k not in problemes:
        del etat[k]  # problème réglé
print("problèmes :", problemes or "aucun")
if a_dire and API and TOK:
    corps = " ".join(t for _, t in a_dire)[:300]
    try:
        post("/send", {"topic": "gardien", "title": "Gardien Nous votons", "body": corps, "url": "./", "tag": "gardien", "urgent": True})
        for k, _ in a_dire:
            etat[k] = maintenant.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception as e:
        print("alerte non envoyée :", e)
json.dump(etat, open(ETAT, "w", encoding="utf-8"), indent=1)
