#!/usr/bin/env python3
"""Veille programmes : repère dans le fil d'actu qu'un candidat présente ou publie son programme,
et prévient seulement Dénys (sujet « gardien ») pour qu'on mette sa fiche à jour à la main.
Sans IA. Une alerte au plus par candidat tous les 7 jours."""
import json, os, re, unicodedata, urllib.request
from datetime import datetime, timedelta, timezone

ETAT = 'data/programmes-veille.json'
RX = re.compile(r"(present|devoil|publi|detaill|annonc|lanc|livr|expos|resum|decrypt|chiffr)\w* (de |d'|en detail )?(son|ses|le|un|les|leur) (nouveau |futur |grand )?(programme|projet presidentiel|propositions|mesures)|programme (presidentiel )?de [a-z' -]+|son programme")
NON = re.compile(r"(responsable|coordinateur|coordinatrice|directeur|directrice|charge|chargee|auteur) du programme|loi-programme")

def norm(x):
    x = unicodedata.normalize('NFD', (x or '').lower())
    return ''.join(c for c in x if unicodedata.category(c) != 'Mn').replace('’', "'")

def alerte(titre, corps):
    api, tok = os.environ.get('PUSH_API', '').rstrip('/'), os.environ.get('SEND_TOKEN', '')
    if not (api and tok): print('(pas d’envoi)', titre, corps); return
    msg = {'topic': 'gardien', 'title': titre, 'body': corps, 'url': './#flux', 'tag': 'programme', 'urgent': True}
    req = urllib.request.Request(api + '/send', data=json.dumps(msg).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok, 'User-Agent': 'NousVotons-Alertes/1.0'})
    try: urllib.request.urlopen(req, timeout=30)
    except Exception as e: print('alerte impossible', e)

def main():
    flux = json.load(open('data/flux.json', encoding='utf-8'))
    items = flux['items'] if isinstance(flux, dict) else flux
    if isinstance(items, dict): items = list(items.values())
    cands = json.load(open('data/candidats.json', encoding='utf-8'))
    noms = {c['id']: c['nom'] for c in cands.get('principaux', []) + [r for r in cands.get('reserve', []) if r.get('officiel')]}
    etat = json.load(open(ETAT, encoding='utf-8')) if os.path.exists(ETAT) else {}
    now = datetime.now(timezone.utc); lim = (now - timedelta(hours=24)).isoformat()
    vus = {}
    for it in items:
        t = it.get('t') or it.get('titre') or ''
        d = it.get('d') or it.get('date') or ''
        if d and d < lim[:len(d)]: continue
        if not RX.search(norm(t)) or NON.search(norm(t)): continue
        # Plusieurs candidats dans le titre : on garde celui dont le nom est le plus près du mot « programme »
        nt = norm(t); pos = nt.find('programme') if 'programme' in nt else nt.find('propos')
        cs = [c for c in it.get('qui', []) if c in noms and norm(noms[c].split()[-1]) in nt]
        if not cs: continue
        cid = min(cs, key=lambda c: abs(nt.find(norm(noms[c].split()[-1])) - pos))
        vus.setdefault(cid, []).append((t, it.get('s') or it.get('source') or ''))
    change = False
    for cid, arts in vus.items():
        der = etat.get(cid)
        if der and now - datetime.fromisoformat(der) < timedelta(days=7): continue
        sources = sorted({s for _, s in arts if s})
        alerte('Programme : ' + noms[cid], f'{len(arts)} article(s) ({", ".join(sources[:3])}) : « {arts[0][0][:110]} ». Fiche et onglet Programmes à mettre à jour.')
        etat[cid] = now.isoformat(); change = True; print('Alerte programme :', noms[cid])
    if change: json.dump(etat, open(ETAT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    else: print('Aucun nouveau programme repéré')

if __name__ == '__main__':
    main()
