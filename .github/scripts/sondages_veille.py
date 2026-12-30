#!/usr/bin/env python3
"""Veille sondages : repère dans la presse qu'un institut vient de publier des intentions de vote pour la
présidentielle, et prévient Dénys (sujet « gardien ») si ce sondage n'est pas encore dans l'appli.
Sources : le fil d'actu de l'appli (data/flux.json) et Google Actualités (flux RSS public, gratuit).
Sans IA. Un titre compte s'il parle de sondage, baromètre ou intentions de vote, de la présidentielle
ou d'un candidat, et nomme un institut. Le sondage est « déjà là » si l'institut a un sondage dans
Mieux Voter ou data/ajouts.csv terminé dans les 21 jours avant le titre. Une alerte au plus par institut tous les 4 jours.
VEILLE_TEST=1 : affiche sans rien envoyer ni écrire."""
import csv, datetime as dt, io, json, os, re, unicodedata, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

ETAT = 'data/sondages-veille.json'
MV = 'https://raw.githubusercontent.com/MieuxVoter/presidentielle2027/refs/heads/main/presidentielle2027.csv'
TEST = os.environ.get('VEILLE_TEST') == '1'
INSTITUTS = {  # motif dans un titre -> nom tel qu'il apparaît dans les données
    r'\bifop\b': 'IFOP', r'harris interactive|harris pour|institut harris': 'Harris Interactive', r'toluna': 'Harris Interactive', r'\bipsos\b': 'Ipsos BVA',
    r'\belabe\b': 'Elabe', r'\bodoxa\b': 'Odoxa', r'opinion ?way': 'OpinionWay', r'cluster ?17': 'Cluster17',
    r'\bverian\b': 'Verian', r'\bcsa\b': 'CSA', r'\bbva\b': 'Ipsos BVA', r'\byougov\b': 'YouGov', r'\bviavoice\b': 'Viavoice',
}
SONDAGE = re.compile(r"sondage|barometre|intentions? de vote|enquete electorale")
NON = re.compile(r"etats-unis|americain|kamala|senat americain|popularite|cote de confiance|cote d.adhesion|barometre politique|palmares|personnalites? politiques? preferees?|personnalites? preferee|sondage (sur|concernant) (la|le|les) (?!presidentielle)")


def norm(x):
    x = unicodedata.normalize('NFD', (x or '').lower())
    return ''.join(c for c in x if unicodedata.category(c) != 'Mn').replace('’', "'")


def get(u, t=40):
    return urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'NousVotons/1.0'}), timeout=t).read()


def titres():
    out = []
    flux = json.load(open('data/flux.json', encoding='utf-8'))
    for it in (flux['items'] if isinstance(flux, dict) else flux):
        out.append((it.get('t', ''), it.get('u', ''), it.get('s', ''), it.get('d', '')))
    for q in ('sondage présidentielle 2027 intentions de vote',
              'présidentielle 2027 (Harris OR Toluna OR Ifop OR Ipsos OR Elabe OR Odoxa OR OpinionWay OR Cluster17 OR Verian OR CSA)'):
      try:
        root = ET.fromstring(get(f'https://news.google.com/rss/search?q={urllib.parse.quote(q)}+when:3d&hl=fr&gl=FR&ceid=FR:fr'))
        for i in root.iter('item'):
            d = i.findtext('pubDate') or ''
            try: d = parsedate_to_datetime(d).astimezone(dt.timezone.utc).isoformat()
            except Exception: d = ''
            src = (i.find('source').text if i.find('source') is not None else 'Google Actualités')
            out.append((i.findtext('title') or '', i.findtext('link') or '', src, d))
      except Exception as e:
        print('Google Actualités indisponible', e)
    return out


def main():
    connus = {}
    try:
        rows = list(csv.DictReader(io.StringIO(get(MV, 60).decode('utf-8'))))
    except Exception as e:
        print('Mieux Voter indisponible', e); rows = []
    rows += list(csv.DictReader(open('data/ajouts.csv', encoding='utf-8')))
    for r in rows:
        n, f = r.get('nom_institut', ''), r.get('fin_enquete', '')
        if f > connus.get(n, ''): connus[n] = f
    for n in filter(None, os.environ.get('VEILLE_OUBLIE', '').split(',')):  # essai : faire comme si cet institut manquait
        connus.pop(n, None)
    cands = json.load(open('data/candidats.json', encoding='utf-8'))
    noms = [norm(c['nom'].split()[-1]) for c in cands['principaux']]
    etat = json.load(open(ETAT, encoding='utf-8')) if os.path.exists(ETAT) else {}
    now = dt.datetime.now(dt.timezone.utc)
    vus, medias = {}, {}
    for t, u, s, d in titres():
        if not d: continue
        try: quand = dt.datetime.fromisoformat(d.replace('Z', '+00:00'))
        except Exception: continue
        if quand.tzinfo is None: quand = quand.replace(tzinfo=dt.timezone.utc)
        if now - quand > dt.timedelta(hours=72): continue
        nt = norm(t)
        if not SONDAGE.search(nt) or NON.search(nt): continue
        if not ('presidentielle' in nt or '2027' in nt or any(n in nt for n in noms)): continue
        inst = next((v for k, v in INSTITUTS.items() if re.search(k, nt)), None)
        if not inst: continue
        # déjà dans l'appli : un sondage de cet institut terminé dans les 21 jours avant l'article
        if connus.get(inst, '') >= (quand - dt.timedelta(days=21)).date().isoformat(): continue
        vus.setdefault(inst, (t, u, s, quand))
        medias.setdefault(inst, set()).add(norm(s))
    # un vrai nouveau sondage est repris par plusieurs médias : un seul article isolé (souvent un vieux sondage
    # recyclé) ne suffit pas à alerter
    vus = {k: v for k, v in vus.items() if len(medias.get(k, ())) >= 2}
    for inst, (t, u, s, quand) in vus.items():
        print('NOUVEAU ?', inst, '|', s, '|', t[:120], '|', len(medias[inst]), 'médias')
        der = etat.get(inst)
        if der and now - dt.datetime.fromisoformat(der) < dt.timedelta(days=4): continue
        if TEST: continue
        corps = f'{inst}, repéré dans {s} : « {t[:120]} ». Il n\'est pas encore dans l\'appli : à ajouter depuis le rapport de l\'institut ou la notice.'
        api, tok = os.environ.get('PUSH_API', '').rstrip('/'), os.environ.get('SEND_TOKEN', '')
        if api and tok:
            msg = {'topic': 'gardien', 'title': 'Sondage à ajouter', 'body': corps, 'url': u or './#sondages', 'tag': 'sondage-veille'}
            req = urllib.request.Request(api + '/send', data=json.dumps(msg).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok, 'User-Agent': 'NousVotons-Alertes/1.0'})
            try: urllib.request.urlopen(req, timeout=30)
            except Exception as e: print('alerte impossible', e); continue
        etat[inst] = now.isoformat(timespec='seconds')
    if not TEST and vus:
        json.dump(etat, open(ETAT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if not vus: print('aucun sondage manquant')


if __name__ == '__main__':
    main()
