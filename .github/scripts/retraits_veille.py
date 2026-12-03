#!/usr/bin/env python3
"""Veille retraits : repère dans le fil d'actu qu'un candidat de l'appli se retire de la course,
et prévient seulement Dénys (sujet « gardien »). Ne touche à aucune fiche : Dénys valide.
Sans IA. Il faut au moins 3 médias différents, en 48 h, avec une formule claire de retrait.
Les formules au conditionnel ou en question sont ignorées. Une alerte au plus par candidat tous les 7 jours."""
import json, os, re, unicodedata, urllib.request
from datetime import datetime, timedelta, timezone

ETAT = 'data/retraits-veille.json'
RX = re.compile(r"(retire|retirer|retrait de) (sa|de sa) candidature|renonce (a|a sa|a la|a se) (candidature|presidentielle|course|presenter|etre candidat)"
                r"|jette l'eponge|abandonne (la course|sa candidature|la presidentielle)|se retire de la (course|presidentielle)"
                r"|ne sera (finalement )?pas candidat|met fin a sa candidature|se desiste|suspend sa campagne|arrete sa campagne")
NON = re.compile(r"\?|pourrait|envisage|menace|songe|refuse de|appelle|demande|exhorte|pousse|presse|si |rumeur|dement|ne renonce pas|ne se retire pas|pas question")


def norm(x):
    x = unicodedata.normalize('NFD', (x or '').lower())
    return ''.join(c for c in x if unicodedata.category(c) != 'Mn').replace('’', "'")


def alerte(titre, corps):
    api, tok = os.environ.get('PUSH_API', '').rstrip('/'), os.environ.get('SEND_TOKEN', '')
    if not (api and tok): print('(pas d’envoi)', titre, corps); return
    msg = {'topic': 'gardien', 'title': titre, 'body': corps, 'url': './#flux', 'tag': 'retrait', 'urgent': True}
    req = urllib.request.Request(api + '/send', data=json.dumps(msg).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok, 'User-Agent': 'NousVotons-Alertes/1.0'})
    try: urllib.request.urlopen(req, timeout=30)
    except Exception as e: print('alerte impossible', e)


def main():
    flux = json.load(open('data/flux.json', encoding='utf-8'))
    items = flux['items'] if isinstance(flux, dict) else flux
    cands = json.load(open('data/candidats.json', encoding='utf-8'))
    noms = {c['id']: c['nom'] for c in cands.get('principaux', []) + [r for r in cands.get('reserve', []) if r.get('officiel')]}
    etat = json.load(open(ETAT, encoding='utf-8')) if os.path.exists(ETAT) else {}
    now = datetime.now(timezone.utc); lim = (now - timedelta(hours=48)).isoformat()
    sources = {}
    for it in items:
        t, d = it.get('t') or '', it.get('d') or ''
        if d and d < lim[:len(d)]: continue
        nt = norm(t)
        if not RX.search(nt) or NON.search(nt): continue
        # Le candidat qui se retire est celui nommé JUSTE AVANT la formule de retrait
        # (« Bouamrane retire sa candidature et soutient Glucksmann » : c'est Bouamrane).
        pos = RX.search(nt).start()
        avant = [(nt.rfind(norm(n.split()[-1]), 0, pos), c) for c, n in noms.items() if norm(n.split()[-1]) in nt[:pos]]
        if not avant: continue
        c = max(avant)[1]
        sources.setdefault(c, {}).setdefault(it.get('s', '?'), t)
    change = False
    for c, par in sources.items():
        print(noms[c], ':', len(par), 'médias')
        if len(par) < 3: continue
        dernier = etat.get(c)
        if dernier and now - datetime.fromisoformat(dernier) < timedelta(days=7): continue
        exemple = next(iter(par.items()))
        alerte('Retrait possible : ' + noms[c], f'{len(par)} médias l\'annoncent, dont {exemple[0]} : « {exemple[1][:110]} ». Rien n\'est changé dans l\'appli pour l\'instant, à valider.')
        etat[c] = now.isoformat(timespec='seconds'); change = True
    if change:
        json.dump(etat, open(ETAT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
