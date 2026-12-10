# Knowledge-base verification report (10 Dec 2026)

## Method
* All 131 songs (132 candidates before one was dropped) were cross-checked against **MusicBrainz** (recording exists for the artist; track appears on the stated album; album year plausible) and, for flagged items, against Wikipedia.
* Result of the automated pass: recording found for 130/132 candidates; track-on-stated-album confirmed for 107/132. The remainder were inspected by hand (search limits, live/compilation noise, multiple releases).

## Corrections made because of the check
| Song | Change |
|---|---|
| Via con me (Paolo Conte) | album → *Paris milonga* (1981) |
| Electric Worry (Clutch) | album → *From Beale Street to Oblivion* (2007) |
| Zitti e buoni (Måneskin) | album → *Teatro d'ira – Vol. I* (2021) |
| Paint Me Silver (Pond) | album → *The Weather* (2017) |
| Great Heart (Johnny Clegg) | album → *Third World Child* (1987) |
| I Want You So Hard (Eagles of Death Metal) | album → *Death by Sexy* (2006) |
| Mama → *Ngawe Mama* (Bongeziwe Mabandla) | title/album/year → *Umlilo* (2012) |
| Pata Pata, Stimela, Tous les garçons et les filles, Down South | album and/or year omitted (several releases / ambiguous) |
| Il buono, il brutto, il cattivo | marked as film-soundtrack main theme (1966) |
| Hendrix tracks, Take Five | `credited_as` added (The Jimi Hendrix Experience / The Dave Brubeck Quartet) |
| Sonic Prayer | **dropped** — could not be verified |

## Not verifiable / subjective (flagged in the data and the guide)
* `energy`, `danceability`, `tempo_feel`, `moods`, `suitable_occasion_ids` — **curated subjective ratings** (metadata says so).
* `explicit` — best effort: `true` / `false` / `null` (unknown, ~45 songs). Family-friendly mode only allows `false`.
* Artist `bio` lines are short summaries from general knowledge; `active_years` and countries were not individually re-checked.
* ~20 songs had inconclusive MusicBrainz checks (rate limits/503s, many releases); the notable ones were verified manually, the rest were left as stated.
* Bongeziwe Mabandla – "Ngawe Mama": ratings are rough placeholders — adjust after listening.
* Song durations and BPM are intentionally absent.
