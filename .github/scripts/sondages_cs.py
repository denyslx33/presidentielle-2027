"""Robot sondages : surveille la liste de la Commission des sondages et repère les nouvelles
notices d'intentions de vote à la présidentielle (« Pres IV »). Étape 1 : lecture de la liste et du PDF."""
import json, re, sys, urllib.request, io

BASE = "https://www.commission-des-sondages.fr"
UA = {"User-Agent": "Mozilla/5.0 (NousVotons robot sondages)"}

def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()

def notices():
    html = get(BASE + "/notices/").decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'href="([^"]*/notices/medias/fichiers/add/(\d+))"[^>]*>(.*?)</a>', html, re.S):
        titre = re.sub(r"<[^>]+>|\s+", " ", m.group(3)).strip()
        out.append({"id": int(m.group(2)), "url": m.group(1) if m.group(1).startswith("http") else BASE + m.group(1), "titre": titre})
    return out, html

if __name__ == "__main__":
    ns, html = notices()
    print("liens trouvés :", len(ns))
    if not ns:
        print(html[:3000])
    for n in ns[:12]:
        print(n)
    iv = [n for n in ns if re.search(r"\bIV\b|intention", n["titre"], re.I)]
    print("notices IV :", len(iv))
    if "--pdf" in sys.argv and iv:
        import pdfplumber
        n = iv[0]
        data = get(n["url"])
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            print("pages :", len(pdf.pages))
            for i, p in enumerate(pdf.pages[:12]):
                t = p.extract_text() or ""
                if re.search(r"intentions? de vote|1er tour|premier tour", t, re.I):
                    print("---- page", i + 1); print(t[:2500])
