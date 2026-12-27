#!/usr/bin/env python3
"""Programmes TV : lit le guide des programmes gratuit de xmltvfr.fr (chaînes de la TNT, 5 jours à l'avance)
et ajoute à l'agenda les émissions politiques liées à la présidentielle, avec leur heure, pour que l'alerte TV
parte 30 minutes avant. Sans IA : on garde une émission seulement si son titre ou son résumé parle de la
présidentielle ou d'un débat entre candidats, ou nomme un candidat de l'appli. Les rediffusions de nuit sont écartées.
TV_TEST=1 : affiche ce qui serait ajouté, sans rien écrire."""
import datetime as dt, gzip, io, json, os, re, unicodedata, urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

PARIS = ZoneInfo('Europe/Paris')
URLS = ['https://xmltvfr.fr/xmltv/xmltv_tnt.xml.gz', 'https://xmltvfr.fr/xmltv/xmltv_tnt.zip']
CHAINES = {  # morceau de l'identifiant xmltv -> nom affiché
    'bfmtv': 'BFMTV', 'lci': 'LCI', 'franceinfo': 'franceinfo', 'cnews': 'CNews', 'lcp': 'LCP', 'lachaineparlementaire': 'LCP', 'publicsenat': 'Public Sénat',
    'france2': 'France 2', 'france3': 'France 3', 'france5': 'France 5', 'tf1': 'TF1', 'm6': 'M6', 'tmc': 'TMC', 'c8': 'C8', 'arte': 'Arte',
}
SUJET = re.compile(r"presidentielle|election presidentielle|debat (des|entre les) candidats|face aux candidats|candidats? a l'elysee|course a l'elysee")
POLITIQUE = re.compile(r"debat|entretien|interview|invite|face a|grand oral|questions|politique|emission speciale|edition speciale|soiree electorale")
TEST = os.environ.get('TV_TEST') == '1'


def norm(x):
    x = unicodedata.normalize('NFD', (x or '').lower())
    return ''.join(c for c in x if unicodedata.category(c) != 'Mn').replace('’', "'")


def charger():
    for u in URLS:
        try:
            req = urllib.request.Request(u, headers={'User-Agent': 'NousVotons/1.0 (appli gratuite et neutre)'})
            raw = urllib.request.urlopen(req, timeout=90).read()
            if u.endswith('.gz'):
                return gzip.decompress(raw)
            import zipfile
            z = zipfile.ZipFile(io.BytesIO(raw)); return z.read(z.namelist()[0])
        except Exception as e:
            print('échec', u, e)
    return None


def chaine(cid):
    c = norm(cid).replace('.fr', '').replace('.', '').replace(' ', '')
    for k, v in CHAINES.items():
        if c == k or c.startswith(k + 'hd') or c == k + 'fr':
            return v
    return None


def main():
    data = charger()
    if not data:
        print('guide indisponible'); return
    cands = json.load(open('data/candidats.json', encoding='utf-8'))
    noms = {c['id']: c['nom'] for c in cands['principaux']}
    root = ET.fromstring(data)
    now = dt.datetime.now(PARIS)
    trouves = []
    if TEST:
        from collections import Counter
        ids = Counter(p.get('channel', '') for p in root.iter('programme'))
        print('CHAINES', {k: (v, chaine(k)) for k, v in ids.items()})
        for p in root.iter('programme'):
            if chaine(p.get('channel', '')) in ('BFMTV', 'LCI', 'franceinfo', 'France 2') and p.get('start', '')[:8] == (now + dt.timedelta(days=1)).strftime('%Y%m%d'):
                print('EX', p.get('channel'), p.get('start', '')[8:12], (p.findtext('title') or '')[:50], '|', (p.findtext('desc') or '')[:120].replace('\n', ' '))
    for p in root.iter('programme'):
        ch = chaine(p.get('channel', ''))
        if not ch:
            continue
        try:
            debut = dt.datetime.strptime(p.get('start', '')[:14], '%Y%m%d%H%M%S').replace(tzinfo=dt.timezone.utc)
            off = p.get('start', '')[15:]
            if off:
                sg = 1 if off[0] == '+' else -1
                debut = debut - sg * dt.timedelta(hours=int(off[1:3]), minutes=int(off[3:5]))
            debut = debut.astimezone(PARIS)
        except Exception:
            continue
        if debut < now or debut > now + dt.timedelta(days=5) or debut.hour < 7:
            continue
        titre = (p.findtext('title') or '').strip()
        sous = (p.findtext('sub-title') or '').strip()
        desc = (p.findtext('desc') or '').strip()
        t = norm(' '.join([titre, sous, desc]))
        qui = [c for c, n in noms.items() if norm(n) in t]
        # « 2027 » seul ne suffit pas (« Miss France 2027 ») : il faut aussi un mot de politique
        # humour, jeux, sport, fiction : jamais une émission de campagne, même si on y parle des candidats
        cats = norm(' '.join(c.text or '' for c in p.findall('category')))
        if re.search(r"divertissement|humour|jeu|sport|film|serie|telefilm|varietes|musique|jeunesse|dessin anime|telerealite", cats) \
           or re.search(r"humour|humoriste|sketch|imitat|parodi|satiri|canteloup|guignols|bebete|marionnette", t):
            continue
        tt = norm(titre + ' ' + sous)
        # que du politique : l'émission doit être classée information ou politique par la chaîne,
        # ou son titre lui-même doit parler de la présidentielle, de 2027 ou d'un candidat
        info = re.search(r"information|politique|debat|actualite|journal|reportage|interview|entretien|magazine d'info", cats)
        titre_pol = re.search(r"presidentielle|\b2027\b|elysee|debat|grand oral|face a|candidat", tt) or any(norm(noms[c]) in tt for c in qui)
        if not (info or titre_pol):
            continue
        actuel = bool(qui) or bool(re.search(r'\b2027\b', t))
        # le titre parle de la présidentielle, ou le résumé en parle ET la rattache à 2027 ou à un candidat actuel
        # (écarte les documentaires d'archive : « Balladur - Chirac »)
        # un candidat cité seulement dans le résumé ne suffit pas : il doit être dans le titre de l'émission
        qui_titre = any(norm(noms[c]) in tt for c in qui)
        if not ((SUJET.search(tt) and not re.search(r'(?<!\d)(19\d\d|20[01]\d)(?!\d)', tt)) or (SUJET.search(t) and actuel) or (qui_titre and POLITIQUE.search(t))):
            continue
        # séances de l'Assemblée et magazines parlementaires : ce n'est pas la campagne présidentielle
        if re.search(r"seance est ouverte|questions au gouvernement|seance publique|hemicycle|prix de la photographie", tt):
            continue
        if re.search(r"\brediffusion\b|\(r\)", t):
            continue
        # archive : un titre marqué d'une année passée (« Le grand entretien *2020 ») n'est pas une émission de campagne
        ans = [int(a) for a in re.findall(r"(?<!\d)(19\d\d|20[0-2]\d)(?!\d)", titre + ' ' + sous)]
        if any(a < now.year for a in ans):
            continue
        libelle = titre + (' : ' + sous if sous and norm(sous) not in norm(titre) else '')
        if sous and norm(sous).startswith(norm(titre)):
            libelle = sous
        if qui and not any(norm(noms[c]) in norm(libelle) for c in qui):
            libelle += ' (avec ' + ', '.join(noms[c] for c in qui) + ')'
        trouves.append({'date': debut.date().isoformat(), 'heure': f"{debut.hour}h{debut.minute:02d}".replace('h00', 'h'),
                        'type': 'debat' if 'debat' in norm(titre + ' ' + sous) else 'emission', 'titre': libelle[:160],
                        'lieu': None, 'chaine': ch, 'qui': qui, 'url': None, 'source': 'Programme TV', 'auto': True})
    # Une émission spéciale passe une ou deux fois ; un magazine qui revient chaque jour (« Objectif 2027 »)
    # ne dit rien de qui sera invité, on l'écarte pour ne pas envoyer d'alerte vide tous les jours.
    from collections import Counter
    rec = Counter((e['chaine'], norm(e['titre'].split(' : ')[0].split(' (avec')[0])) for e in trouves)
    trouves = [e for e in trouves if e['qui'] or rec[(e['chaine'], norm(e['titre'].split(' : ')[0].split(' (avec')[0]))] <= 2]
    print(len(trouves), 'émissions repérées')
    for e in trouves:
        print(' ', e['date'], e['heure'], e['chaine'], '|', e['titre'])
    if TEST or not trouves:
        return
    ag = json.load(open('data/agenda.json', encoding='utf-8'))
    evs = ag['evenements']
    ajout = 0
    for e in trouves:
        # déjà là : même jour et même chaîne, à la même heure ou sans heure (rendez-vous trouvé dans la presse)
        # même émission : même jour, même chaîne, et même titre (l'heure du programme bouge parfois de 2 minutes)
        meme = [x for x in evs if x.get('date') == e['date'] and (x.get('chaine') or '') == e['chaine']
                and (x.get('heure') in (None, e['heure']) or norm(x.get('titre', ''))[:40] == norm(e['titre'])[:40])]
        if meme:
            for x in meme:
                if not x.get('heure'):
                    x['heure'] = e['heure']; ajout += 1  # on donne l'heure à un rendez-vous déjà connu
            continue
        evs.append(e); ajout += 1
    if ajout:
        open('data/agenda.json', 'w', encoding='utf-8').write(json.dumps(ag, ensure_ascii=False, indent=1) + '\n')
    print(ajout, 'ajouts ou heures complétées')


if __name__ == '__main__':
    main()
