# OpenLP, Planning Center and the site

Started 2026-12-20. Who is right about what:

- **OpenLP** (the church PC; a copy of its data folder is `~/MEGA/Documents/Programs/Easy Worship (2009)/data.zip`)
  is the master for lyrics, slide splits, verse order and typesetting.
- **Planning Center** (Services, credentials in `.env`) is the master for the Песни numbers: titles "N. ЗАГЛАВИЕ".
- **The site** (`songs/*.cho`) is the master for chords.

`scripts/openlp/olp_to_cho.py ID` prints an OpenLP song as a ChordPro draft (used for songs 240-251 and Рождество 15).

## Chords from the site into OpenLP

OpenLP 3 keeps chords inline in the verse text, ChordPro style (`[G]Мир като [D]река`). They show in the stage view
and the remote's chords view; "Display chords in the main view" is off, so the projector is unchanged.

- [x] `scripts/openlp/update_db.py` (2026-12-20): chords from Песни, Рождество and Песнарка into a copy of songs.sqlite,
      before the same letter as on the site, never changing a letter of OpenLP's text; title slides left without chords.
      Result in `outputs/2026-12-20_openlp-update/` (songs.sqlite, report.md, README.md with the hand-over steps):
      341 songs got chords; 629 verses did not (the site has no chords for that verse, or the text differs):
      listed in report.md. Verses matched "a little differently" or line by line are listed there to check.
- [x] Checks passed: integrity, every verse with chords taken out is the original, search fields, titles, verse
      order, themes and creation dates unchanged. OpenLP on the Mac opens it without errors (rendering not checked: no screen access).
- [ ] Hand-over on the church PC (README.md): close OpenLP, check the old songs.sqlite is unchanged since data.zip
      (sha256 c9200366...), keep it as songs.sqlite.2026-12-20.bak, copy the new one in, look at a few songs.
- [ ] Re-run after site chord changes from the church original (data.zip), not on the last build: songs that already
      have chords are left alone, including the ones filled by the last build. Done 2026-12-23 for the chords from the
      handwritten scans (56 songs got more chords; command in `outputs/2026-12-20_openlp-update/README.md`), and again
      with chords placed word by word where OpenLP's words differ a little (75 songs, +459 chords).
- [ ] Suggestion, not applied: the handwritten sheets often have ВЪВ/СЪС where OpenLP has В/С. OpenLP follows the
      standard rule (ВЪВ before В/Ф, СЪС before С/З) everywhere; the sheets' long forms elsewhere only fit the rhythm,
      so OpenLP's text is left as it is. List: `outputs/2026-12-23_scan-vs-openlp/vav-sas-suggestion.md`.

## Numbering

- [x] OpenLP: a "Песни" songbook entry with the number on 282 songs (in the 2026-12-20 update; the footer is off).
      208 ЩЕ ХВАЛИМ НАШИЯ ЦАР! and 228 ЛЮБОВТА НА БОГА ЧАКА were not in OpenLP: imported from the site with their number;
      ЙЕШУА (ID 483) given 250 by hand. Site, Planning Center and OpenLP now have the same Песни numbers 1-251.
- [x] OpenLP songs that were in twice: 456 retitled "БЕЗКРАЙНА Е ЛЮБОВТА_en" (the Bulgarian/English 16); 239 keeps
      ID 191 and 245 keeps ID 479, the copies 440 and 452 are removed (saved in `report-removed.json`).
- [x] OpenLP: the 8 Песнарка songs titled by name (313, 314, 315, 316, 513, 514, 594, 599) now have the number as
      title and the old one as alternate title (2026-12-20 update).
- [x] OpenLP Песнарка songbook (2026-12-20): 114 hymns have a "Песнарка" entry with their number (checked against the
      site's text; 318 given by hand). "135" was really hymn 130 (Радвам се аз): retitled "130" with entry 130. "671"
      (ID 316) was an exact copy of "674": removed. Hymn 671 (Ободри се душо) and hymn 135 (Чудна любов) are not in OpenLP.
- [ ] Maybe later: import the other 619 Песнарка hymns from the site (all have text, 144 chords; about 60 have
      sections of 10-17 lines that would need a slide split). Not for now (2026-12-20).
- [x] OpenLP Bulgarian/English songs (2026-12-20): all 35 titled `en_<Bulgarian title>` (e.g. `en_16-bezkrayna-e-lyubovta`,
      sorted after the numbered songs), each with its Песни number (101, 238, 88, 118 added) and an "Английски
      текст" entry with the same number (135-samoten-bqh, Bulgarian only, taken out of it); English lines in yellow
      (`{y}`) in the 9 that had them in white. The older copies 458 ИЗМИЙ СЪРЦЕТО МИ and 459 ВЛЕЗ В ПОРТИТЕ are removed
      (the en_173 and en_71 versions kept).
- [x] 241 ЗА ЛЮБОВТА ТИ, 246 НО САМО ЧРЕЗ ИСУС, 249 НАСИТИ МЕ: numbers taken back (never numbered in Planning Center,
      not remembered); kept unnumbered in OpenLP, ChordPro in `outputs/2026-12-20_unnumbered-songs/`. 241, 246, 249 are free.
- [x] 2026-12-23, numbers from the church list (next free: 266), on the site, in OpenLP and in Planning Center:
      241 ЕМАНУИЛ (OpenLP 173, was titled "224-emanuel"), 246 НЯМА НИКОЙ КАТО ТЕБ (161, was "214-niama-nikoi-kato-teb"),
      249 КАПИТАН Е НА ВОЙСКАТА (399), 252 ЧЕСТИТ РОЖДЕН ДЕН (455, the birthday one; not 424 ЧЕСТИТ РОЖДЕН ДЕН НА ТЕБ),
      253 ИСУСЕ, ЩЕ ТЕ ОБИЧАМ (454), 254 АЛЕЛУЯ (387), 255 БОГ НА АВРААМ (465), 256 ЗА ЛЮБОВТА ТИ (476),
      257 МОЙ ГОСПОД, СПАСИТЕЛ (434), 258 ПЪТ ПРАВИШ (410), 259 СЛАВА НА ТВОРЕЦА (419), 260 ТВОЯТ МОЩЕН ГЛАС (432),
      261 ТИ СИ КАНАРА (435), 262 ЯХВЕ, РАФА, ЕЛОХИМ (468), 263 ДОСТОЕН (489), 264 НИЩО ДРУГО (486),
      265 ПРЕБЪДВАЙ В МЕН (490). OpenLP 423 ТОЛКОВА ВЕЛИК СИ ТИ removed (the same song as 261). Only 263-265 have
      chords. НО САМО ЧРЕЗ ИСУС and НАСИТИ МЕ stay unnumbered. Planning Center: 13 created, 4 renamed
      (`outputs/2026-12-23_pco-new-numbers/`). He also removed 18 songs "not sung" in his own copy: list not seen yet.
- [ ] Planning Center has an empty-titled "250. " (song 30693164, from 2026-08-25) next to 250. ЙЕШУА.
- [x] 239 stays ВЪЗКАЧИ СЕ НА ПРЕСТОЛА (it is 239 in the paper files). Planning Center's "239. САМО ТИ ДОСТОЕН СИ"
      was renamed "251. САМО ТИ ДОСТОЕН СИ" (song 30693204, with the site's chord chart) and "239. ВЪЗКАЧИ СЕ НА
      ПРЕСТОЛА" was created (song 31375953, chart from the site, key F#m) on 2026-12-20.
- [x] Planning Center 208 "ИЗДИГНЕТЕ ПОРТИ" renamed "208. ЩЕ ХВАЛИМ НАШИЯ ЦАР!" (203 is ИЗДИГНЕТЕ ПОРТИ).
- [x] 214 is НЕБЕТО ЕХТИ. OpenLP has both songs titled "214-..." (IDs 160 НЕБЕТО ЕХТИ, 161 НЯМА НИКОЙ КАТО ТЕБ); only
      НЕБЕТО ЕХТИ has the Песни 214 entry. Planning Center "214. НЯМА НИКОЙ КАТО ТЕБ" (6501602) renamed "НЯМА НИКОЙ
      КАТО ТЕБ" (not on the site; a different song from 169 НЯМА ДРУГ КАТО ТЕБ).
- [x] Planning Center: the 32 Песнарка hymns among the numbered songs end in " (П)" (old "(п)" replaced).
- [x] Planning Center, 2026-12-20 (second pass, `outputs/2026-12-20_pco-missing/`): every site Песни number is now in
      Planning Center.
      - Renamed: "221/231/234 ..." got their dot; "237 ЩЕ ПЕЯ АЛЕЛУЯ" -> "238. ЩЕ ПЕЯ АЛИЛУЯ" (238 on the site and in
        OpenLP); "В ТОЗ ПРАЗНИЧЕН ДЕН" -> "107. ..."; 313, 314, 315 and 716 ("Слава, слаа") marked as hymns "N. ... (П)".
        All nine then got the site's chart.
      - Created the 26 site songs that were missing (4, 13, 19, 25, 38, 41, 42, 47, 60, 64, 73, 98, 115, 116, 147, 156,
        158, 160, 163, 165, 171, 180, 188, 193, 228, 237). 17 have chart and key (first chord); the 9 without chords
        (115, 116, 147, 158, 160, 163, 180, 188, 228) have only the section order, because Planning Center refuses a
        chart without a key.
- [ ] Planning Center leftovers (the rest kept as they are):
      - empty songs "236. ", "250. ", "204", "Р" (never in a plan): kept. "204" was made the same day as "204.БОГ Е ЦАР"
        (2012-05-20); "236. " and "250. " have an arrangement named "236. ПРИЕМИ ЦЯЛАТА СЛАВА" / "250. ЙЕШУА".
      - older unnumbered copies of 240/243/248 (never in a plan) and of 245 "Добрината", 250 "Йешуа" (in past plans); -- idk
      - [x] deleted on 2026-12-20 (records in `outputs/2026-12-20_pco-deleted/`): the older copies 68 (5994012),
        88 (3775712), 143 (3603776), 207 (3673984), and "ИСУСЕ, СПАСИТЕЛ - 21" (4354996), the unnumbered "ТИ СИ
        СПАСИТЕЛНА КАНАРА" (3533628), "95.ГОСПОДИ,ОБИЧАМ ТЕ" (3743148; the song is 128).
      - the album songs share 3-9 with Песни 3-9.

## Album songs "1. Живото Слово" ... "11. Песен на песните" (Гина Чипилска)

Kept in OpenLP only, as they are. Planning Center still has six of them under the numbers 4-9 (last used 2013).

## Songs without a number (2026-12-20)

ДОСТОЕН (Build My Life), ПРЕБЪДВАЙ В МЕН (Make Room) and НИЩО ДРУГО (Nothing Else), with the church's chords: ChordPro
in `outputs/2026-12-20_unnumbered-songs/`, exported with `scripts/openlp/export_song.mjs`.

- [x] Planning Center: created all three (songs 31375902, 31375905, 31375904) with chord chart, key and sequence, via
      `scripts/planningcenter/push_song.py`.
- [x] OpenLP: ДОСТОЕН and ПРЕБЪДВАЙ В МЕН are in the 2026-12-20 update (with chords). НИЩО ДРУГО was already there
      (ID 486): it got its chords in the same update, from `outputs/2026-12-20_unnumbered-songs/nishto-drugo.cho`.

## Bibles (2026-12-20)

- [x] BPB and 1940 fixed (`outputs/2026-12-20_openlp-bibles/`, `scripts/openlp/fix_bibles.py`): Римляни/Евреи/Яков
      book numbers, BPB duplicates and Psalm 116 numbering, 1940 Захария 4-14. Zip with ПРОЧЕТИ.txt for the church PC.
- [x] BPB (the BibleGateway web Bible) is replaced by an offline РИ ББД built from funbible's corrected text
      (`scripts/openlp/build_bible.py`); the zip and ПРОЧЕТИ.txt are updated.
- [x] funbible bg_1940/bg_bbd corrected (funbible commit a04cc51, not pushed) and biblia.propovedi.org's database
      updated (`outputs/2026-12-20_funbible-api/`). 

## Smaller

- [x] Christmas themes (2026-12-20): the nine Christmas backgrounds with random names (Atlas Smote, Brest Syria, Tour Mask…)
      are `zzzChristmas-…` (`scripts/openlp/rename_themes.py`, `update_db.py --rename-theme/--theme`); only Christmas
      songs use them, the ten other songs that had them are on landscapes.
- [x] The 35 songs that are in OpenLP twice (Bulgarian, and Bulgarian/English `en_`) stay as two songs (tidied, see above).
- [x] Planning Center chord charts (2026-12-20, `scripts/planningcenter/sync_pco.py`): 212 songs got the site's chart;
      where there was no key, the first chord was used (Planning Center needs one). Plan and result in
      `outputs/2026-12-20_pco-sync/`. Re-run after chord changes: it only fills empty charts.
