#!/usr/bin/env python3
"""Create a song in Planning Center Services from an export_song.mjs .pco.json file.

    set -a; . ./.env; set +a
    python3 scripts/planningcenter/push_song.py SONG.pco.json [--dry-run]

Creates the song only if no song with exactly that title exists (it never renames or deletes anything),
then fills its first arrangement (or a new "Default Arrangement") with the chord chart, key and sequence,
but only if that arrangement has no chord chart yet. Credentials: PLANNINGCENTER_PAT_CLIENT_ID and
PLANNINGCENTER_PAT_SECRET (a personal access token), from the environment.
"""
import base64, json, os, sys, time, urllib.error, urllib.parse, urllib.request

API = 'https://api.planningcenteronline.com/services/v2'
AUTH = 'Basic ' + base64.b64encode(
    f"{os.environ['PLANNINGCENTER_PAT_CLIENT_ID']}:{os.environ['PLANNINGCENTER_PAT_SECRET']}".encode()).decode()


def call(method, url, body=None):
    # Plain UTF-8: long runs of \uXXXX escapes (Cyrillic) can trip Planning Center's firewall (HTTP 403 page).
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={'Authorization': AUTH, 'Content-Type': 'application/json'})
    for _ in range(5):
        try:
            with urllib.request.urlopen(req) as r:
                return json.load(r) if r.status != 204 else None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get('Retry-After', 5)))
                continue
            raise SystemExit(f'{method} {url}: HTTP {e.code}: {e.read().decode()[:500]}')
    raise SystemExit(f'{method} {url}: rate limited')


def main():
    path = sys.argv[1]
    dry = '--dry-run' in sys.argv
    song = json.load(open(path, encoding='utf-8'))
    title = song['title']
    q = urllib.parse.quote(title)
    found = [s for s in call('GET', f'{API}/songs?where[title]={q}&per_page=100')['data']
             if s['attributes']['title'].strip() == title]
    if found:
        song_id = found[0]['id']
        print(f'{title}: already in Planning Center (song {song_id})')
    elif dry:
        print(f'{title}: would create the song, key {song["key"]}, sequence {song["sequence"]}')
        return
    else:
        song_id = call('POST', f'{API}/songs', {'data': {'type': 'Song', 'attributes': {'title': title}}})['data']['id']
        print(f'{title}: created song {song_id}')

    arrangements = call('GET', f'{API}/songs/{song_id}/arrangements')['data']
    attrs = {'chord_chart': song['chord_chart'], 'sequence': song['sequence']}
    if song.get('key'):
        attrs['chord_chart_key'] = song['key']
    if arrangements:
        arr = arrangements[0]
        if (arr['attributes'].get('chord_chart') or '').strip():
            print(f'  arrangement "{arr["attributes"]["name"]}" already has a chord chart: left alone')
            return
        if dry:
            print(f'  would fill arrangement "{arr["attributes"]["name"]}"')
            return
        call('PATCH', f'{API}/songs/{song_id}/arrangements/{arr["id"]}', {'data': {'type': 'Arrangement', 'attributes': attrs}})
        print(f'  filled arrangement "{arr["attributes"]["name"]}" ({arr["id"]})')
    elif not dry:
        attrs['name'] = 'Default Arrangement'
        arr = call('POST', f'{API}/songs/{song_id}/arrangements', {'data': {'type': 'Arrangement', 'attributes': attrs}})['data']
        print(f'  created arrangement {arr["id"]}')


if __name__ == '__main__':
    main()
