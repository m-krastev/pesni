#!/usr/bin/env python3
"""Bring Planning Center's song titles and chord charts in line with the site.

    set -a; . ./.env; set +a
    python3 scripts/planningcenter/sync_pco.py CHARTS_DIR PLAN.md [--rename SONG_ID=TITLE ...] [--apply]

CHARTS_DIR has pesni/*.pco.json and pesnarka/*.pco.json (scripts/openlp/export_song.mjs). Without --apply only
PLAN.md is written. With --apply:

  - Песнарка hymns ("N. Title" where the site's Песнарка N has that title) get " (П)" at the end of the title
    (an old "(п)" is replaced), so they are not taken for the Песни song with the same number;
  - --rename sets the given titles;
  - every numbered song whose first arrangement has no chord chart gets the site song's chart and section
    sequence; its key is set only when Planning Center has none (a different key is listed in PLAN.md).

Nothing is deleted, and a chart that is already there is never replaced.
"""
import base64, difflib, glob, json, os, re, sys, time, urllib.error, urllib.request

API = 'https://api.planningcenteronline.com/services/v2'
AUTH = 'Basic ' + base64.b64encode(
    f"{os.environ['PLANNINGCENTER_PAT_CLIENT_ID']}:{os.environ['PLANNINGCENTER_PAT_SECRET']}".encode()).decode()
HYMN = ' (П)'


def call(method, url, body=None):
    # Plain UTF-8: long runs of \uXXXX escapes (Cyrillic) can trip Planning Center's firewall (HTTP 403 page).
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={'Authorization': AUTH, 'Content-Type': 'application/json'})
    for _ in range(8):
        try:
            with urllib.request.urlopen(req) as r:
                return json.load(r) if r.status != 204 else None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get('Retry-After', 5)))
                continue
            raise SystemExit(f'{method} {url}: HTTP {e.code}: {e.read().decode()[:300]}')
    raise SystemExit(f'{method} {url}: rate limited')


def key(text):
    return re.sub(r'[^0-9A-ZА-Я]', '', text.upper().replace('Ѝ', 'И'))


def ratio(a, b):
    return difflib.SequenceMatcher(None, key(a), key(b)).ratio()


def load_charts(d):
    out = {}
    for path in glob.glob(os.path.join(d, '*.pco.json')):
        out[int(os.path.basename(path).split('-')[0])] = json.load(open(path, encoding='utf-8'))
    return out


def main():
    args = sys.argv[1:]
    apply = '--apply' in args
    renames = {}
    while '--rename' in args:
        i = args.index('--rename')
        sid, title = args[i + 1].split('=', 1)
        renames[sid] = title
        del args[i:i + 2]
    charts_dir, plan_path = [x for x in args if x != '--apply']
    pesni, pesnarka = load_charts(os.path.join(charts_dir, 'pesni')), load_charts(os.path.join(charts_dir, 'pesnarka'))
    site_titles = json.load(open(os.path.join(charts_dir, 'titles.json'), encoding='utf-8'))

    songs, url = [], f'{API}/songs?per_page=100&order=title'
    while url:
        page = call('GET', url)
        songs += page['data']
        url = page['links'].get('next')

    plan = {'retitle': [], 'chart': [], 'kept': [], 'key': [], 'nosite': []}
    actions = []
    for s in songs:
        sid, title = s['id'], s['attributes']['title']
        m = re.match(r'\s*(\d+)\.\s*(.*?)\s*$', title)
        if sid in renames:
            actions.append(('title', sid, renames[sid]))
            plan['retitle'].append(f'{sid}: "{title}" -> "{renames[sid]}" (asked)')
            continue
        if not m:
            continue
        n, name = int(m.group(1)), m.group(2)
        bare = re.sub(r'\s*\((?:п|П)\)\s*$', '', name).strip()
        def score(book):
            # the site title, or the first line (Planning Center often uses it), or a shortened title
            best = 0.0
            for cand in (site_titles[book].get(str(n), ''), site_titles['first'][book].get(str(n), '')):
                if not cand:
                    continue
                best = max(best, ratio(bare, cand))
                if len(key(bare)) >= 6 and key(cand).startswith(key(bare)):
                    best = max(best, 0.9)
            return best
        r_pesni, r_hymn = score('pesni'), score('pesnarka')
        hymn = r_hymn >= 0.75 and r_hymn > r_pesni
        if hymn:
            new_title = f'{n}. {bare}{HYMN}'
            if new_title != title:
                actions.append(('title', sid, new_title))
                plan['retitle'].append(f'{sid}: "{title}" -> "{new_title}" (Песнарка {n}: {site_titles["pesnarka"][str(n)]})')
            chart = pesnarka.get(n)
        elif r_pesni >= 0.6:
            chart = pesni.get(n)
        else:
            plan['nosite'].append(f'{sid}: "{title}" (site Песни {n}: {site_titles["pesni"].get(str(n), "-")})')
            continue
        if not chart:
            continue
        arr = call('GET', f'{API}/songs/{sid}/arrangements')['data']
        if not arr:
            continue
        a = arr[0]
        have = (a['attributes'].get('chord_chart') or '').strip()
        if have:
            plan['kept'].append(f'{sid}: "{title}" already has a chart ({len(have)} characters): left alone')
            continue
        attrs = {'chord_chart': chart['chord_chart'], 'sequence': chart['sequence']}
        pco_key = a['attributes'].get('chord_chart_key')
        if chart.get('key') and not pco_key:
            attrs['chord_chart_key'] = chart['key']
        elif chart.get('key') and pco_key and chart['key'] != pco_key:
            plan['key'].append(f'{sid}: "{title}": Planning Center key {pco_key}, the chart is in {chart["key"]} (key left as it is)')
        elif pco_key and not chart.get('key'):
            plan['key'].append(f'{sid}: "{title}": Planning Center key {pco_key}, the site gives no key for the chart')
        elif not pco_key:
            # Planning Center needs a key with a chart: the song's first chord (Am7 -> Am, C/G -> C).
            first = re.search(r'\[([A-G][#b]?)(m(?!aj))?', chart['chord_chart'])
            if first:
                attrs['chord_chart_key'] = first.group(1) + (first.group(2) or '')
                plan['key'].append(f'{sid}: "{title}": no key anywhere; set to the first chord, {attrs["chord_chart_key"]}')
        actions.append(('chart', sid, a['id'], attrs))
        plan['chart'].append(f'{sid}: "{title}" <- {"Песнарка" if hymn else "Песни"} {n}')

    with open(plan_path, 'w', encoding='utf-8') as f:
        f.write(f'# Planning Center sync ({"applied" if apply else "plan only"})\n\n')
        for k, head in (('retitle', 'Titles'), ('chart', 'Chord charts added'), ('key', 'Keys to check'),
                        ('kept', 'Charts already there'), ('nosite', 'Numbered songs whose title is not the site song')):
            f.write(f'## {head} ({len(plan[k])})\n\n' + ''.join(f'- {x}\n' for x in plan[k]) + '\n')
    print({k: len(v) for k, v in plan.items()}, '->', plan_path)
    if not apply:
        return
    for act in actions:
        if act[0] == 'title':
            call('PATCH', f'{API}/songs/{act[1]}', {'data': {'type': 'Song', 'id': act[1], 'attributes': {'title': act[2]}}})
        else:
            _, sid, aid, attrs = act
            call('PATCH', f'{API}/songs/{sid}/arrangements/{aid}', {'data': {'type': 'Arrangement', 'attributes': attrs}})
    print(f'applied {len(actions)} changes')


if __name__ == '__main__':
    main()
