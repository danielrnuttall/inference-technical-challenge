#!/usr/bin/env python3
"""
build_chunks.py - join the four knowledge-base JSON files into retrieval "cards".

One chunk (card) per record:
  * one per SONG       (song + artist + genre + occasion info joined into one text card)
  * one per ARTIST     (bio, genres, related artists, tracks in the KB)
  * one per GENRE      (description, parent genre, typical moods, tracks)
  * one per OCCASION   (the playlist rules, rendered as text)

Each chunk = {"id", "text", "metadata"} where metadata carries traceability keys
(doc_type, source_file, record_id, song_id, artist_id, occasion_id) plus the full
structured record (metadata.record) so downstream code can filter/rerank/cite
without re-reading the JSON files.

The same card-rendering logic is mirrored in JavaScript inside the n8n ingestion
workflow (n8n/code/build_cards.js). tests/test_parity.py-style check: run
    python3 scripts/build_chunks.py --check-js
to confirm both produce byte-identical text.

Usage:
    python3 scripts/build_chunks.py                       # writes chunks/chunks.jsonl + chunks/chunks.json
    python3 scripts/build_chunks.py --kb knowledge_base --out chunks
    python3 scripts/build_chunks.py --check-js            # parity check against the n8n Code node (needs node)
Only the Python standard library is used.
"""
import argparse, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {"artists": "artists.json", "songs": "songs.json", "genres": "genres.json", "occasions": "occasions.json"}
MAX_CARD_CHARS = 3000   # must stay below the chunkSize of the n8n text splitter so a card is never split


def load_kb(kb_dir):
    kb = {}
    for key, fname in FILES.items():
        with open(os.path.join(kb_dir, fname), encoding="utf-8") as f:
            doc = json.load(f)
        kb[key] = doc[key]
        kb[key + "_meta"] = doc["metadata"]
    return kb


def validate(kb):
    """Fail loudly if any cross-reference is broken (a bad id would break citations)."""
    artists = {a["id"] for a in kb["artists"]}
    genres = {g["id"] for g in kb["genres"]}
    occs = {o["id"] for o in kb["occasions"]}
    errs = []
    seen = set()
    for coll in ("artists", "songs", "genres", "occasions"):
        for r in kb[coll]:
            if r["id"] in seen:
                errs.append("duplicate id " + r["id"])
            seen.add(r["id"])
    for s in kb["songs"]:
        if s["artist_id"] not in artists: errs.append(f'{s["id"]}: unknown artist {s["artist_id"]}')
        for g in s["genre_ids"]:
            if g not in genres: errs.append(f'{s["id"]}: unknown genre {g}')
        for o in s["suitable_occasion_ids"]:
            if o not in occs: errs.append(f'{s["id"]}: unknown occasion {o}')
        for k in ("energy", "danceability", "tempo_feel"):
            if not (1 <= s[k] <= 10): errs.append(f'{s["id"]}: {k} out of range')
    for a in kb["artists"]:
        for r in a["related_artist_ids"]:
            if r not in artists: errs.append(f'{a["id"]}: unknown related artist {r}')
        for g in a["genre_ids"]:
            if g not in genres: errs.append(f'{a["id"]}: unknown genre {g}')
    for g in kb["genres"]:
        if g["parent_genre_id"] and g["parent_genre_id"] not in genres: errs.append(f'{g["id"]}: unknown parent')
    for o in kb["occasions"]:
        for g in o["preferred_genre_ids"] + o["excluded_genre_ids"]:
            if g not in genres: errs.append(f'{o["id"]}: unknown genre {g}')
    if errs:
        raise SystemExit("KB validation failed:\n  " + "\n  ".join(errs))


def _join(items):
    return ", ".join(items)


def build_cards(kb):
    A = {a["id"]: a for a in kb["artists"]}
    G = {g["id"]: g for g in kb["genres"]}
    O = {o["id"]: o for o in kb["occasions"]}

    def ancestors(gid):
        out, p = [], G[gid]["parent_genre_id"]
        while p:
            out.append(G[p]["name"]); p = G[p]["parent_genre_id"]
        return out

    chunks = []
    # ---- songs
    for s in kb["songs"]:
        a = A[s["artist_id"]]
        gnames = [G[g]["name"] for g in s["genre_ids"]]
        parents = []
        for g in s["genre_ids"]:
            for n in ancestors(g):
                if n not in parents and n not in gnames: parents.append(n)
        lines = []
        credit = s.get("credited_as") or a["name"]
        lines.append(f'SONG: {s["title"]} by {credit}')
        lines.append(f'Artist: {a["name"]} ({a["country"]}).')
        if s.get("album"):
            lines.append(f'Album: {s["album"]}' + (f' ({s["year"]}).' if s.get("year") else "."))
        elif s.get("year"):
            lines.append(f'Released: {s["year"]}.')
        if s.get("language"):
            lines.append(f'Language: {s["language"]}.')
        lines.append(f'Genres: {_join(gnames)}.' + (f' (Broader: {_join(parents)}.)' if parents else ""))
        lines.append(f'Moods: {_join(s["moods"])}.')
        lines.append(f'Curated ratings (1-10, subjective): energy {s["energy"]}, danceability {s["danceability"]}, tempo feel {s["tempo_feel"]}.')
        lines.append(f'Suitable for: {_join([O[o]["occasion"] for o in s["suitable_occasion_ids"]])}.')
        rel = [A[r]["name"] for r in a["related_artist_ids"]][:4]
        if rel:
            lines.append(f'Similar artists: {_join(rel)}.')
        ex = s.get("explicit")
        lines.append("Explicit lyrics: " + ("yes" if ex is True else "no" if ex is False else "unknown") + ".")
        lines.append(f'About the artist: {a["bio"]}')
        if s.get("notes"):
            lines.append(f'Note: {s["notes"]}')
        lines.append(f'[song_id={s["id"]} artist_id={a["id"]} source=songs.json]')
        record = dict(s, artist_name=a["name"], artist_country=a["country"])
        chunks.append({"id": s["id"], "text": "\n".join(lines), "metadata": {
            "doc_type": "song", "source_file": "songs.json", "record_id": s["id"], "song_id": s["id"],
            "artist_id": a["id"], "occasion_id": "", "title": s["title"], "artist_name": a["name"],
            "energy": s["energy"], "record": record}})
    # ---- artists
    by_artist = {}
    for s in kb["songs"]:
        by_artist.setdefault(s["artist_id"], []).append(s)
    for a in kb["artists"]:
        ay = a["active_years"]
        if ay.get("from") and ay.get("to"): span = f'{ay["from"]}-{ay["to"]}'
        elif ay.get("from"): span = f'{ay["from"]}-present'
        else: span = "unknown"
        lines = [f'ARTIST: {a["name"]} ({a["country"]}), active {span}.',
                 f'Genres: {_join([G[g]["name"] for g in a["genre_ids"]])}.',
                 f'Related artists: {_join([A[r]["name"] for r in a["related_artist_ids"]]) or "none listed"}.',
                 f'Bio: {a["bio"]}',
                 "Tracks in this knowledge base: " + (_join([f'{s["title"]} [{s["id"]}]' for s in by_artist.get(a["id"], [])]) or "none") + ".",
                 f'[artist_id={a["id"]} source=artists.json]']
        chunks.append({"id": a["id"], "text": "\n".join(lines), "metadata": {
            "doc_type": "artist", "source_file": "artists.json", "record_id": a["id"], "song_id": "",
            "artist_id": a["id"], "occasion_id": "", "title": "", "artist_name": a["name"], "energy": 0, "record": a}})
    # ---- genres
    for g in kb["genres"]:
        tr = [s for s in kb["songs"] if g["id"] in s["genre_ids"]]
        parent = G[g["parent_genre_id"]]["name"] if g["parent_genre_id"] else "none (top level)"
        lines = [f'GENRE: {g["name"]}. Parent genre: {parent}.',
                 f'Description: {g["description"]}',
                 f'Typical moods: {_join(g["typical_moods"])}. Typical energy range: {g["energy_range"]["min"]}-{g["energy_range"]["max"]} (curated).',
                 f'Example tracks in this knowledge base ({len(tr)} total): ' + (_join([f'{s["title"]} [{s["id"]}]' for s in tr[:6]]) or "none") + ".",
                 f'[genre_id={g["id"]} source=genres.json]']
        chunks.append({"id": g["id"], "text": "\n".join(lines), "metadata": {
            "doc_type": "genre", "source_file": "genres.json", "record_id": g["id"], "song_id": "",
            "artist_id": "", "occasion_id": "", "title": g["name"], "artist_name": "", "energy": 0, "record": g}})
    # ---- occasions (playlist rules)
    for o in kb["occasions"]:
        el = o["ideal_length"]
        lines = [f'OCCASION RULE: {o["occasion"]}.',
                 f'Also known as: {_join(o["aliases"])}.',
                 f'Description: {o["description"]}',
                 f'Target moods: {_join(o["target_moods"])}. Avoid moods: {_join(o["excluded_moods"]) or "none"}.',
                 f'Energy range {o["energy_range"]["min"]}-{o["energy_range"]["max"]}; target energy curve: {"-".join(str(x) for x in o["energy_curve"])}; minimum danceability {o["min_danceability"]}.',
                 f'Preferred genres: {_join([G[g]["name"] for g in o["preferred_genre_ids"]])}.',
                 f'Excluded genres: {_join([G[g]["name"] for g in o["excluded_genre_ids"]]) or "none"}.',
                 f'Ideal length: {el["min_tracks"]}-{el["max_tracks"]} tracks (about {el["approx_minutes_assuming_4min_tracks"][0]}-{el["approx_minutes_assuming_4min_tracks"][1]} minutes); max {o["max_tracks_per_artist"]} tracks per artist.',
                 "Sequencing rules: " + " ".join(o["sequencing_rules"]),
                 f'[occasion_id={o["id"]} source=occasions.json]']
        chunks.append({"id": o["id"], "text": "\n".join(lines), "metadata": {
            "doc_type": "occasion", "source_file": "occasions.json", "record_id": o["id"], "song_id": "",
            "artist_id": "", "occasion_id": o["id"], "title": o["occasion"], "artist_name": "", "energy": 0, "record": o}})
    for c in chunks:
        if len(c["text"]) > MAX_CARD_CHARS:
            raise SystemExit(f'card {c["id"]} is {len(c["text"])} chars (> {MAX_CARD_CHARS}); shorten it or raise chunkSize in n8n')
    return chunks


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kb", default=os.path.join(ROOT, "knowledge_base"))
    ap.add_argument("--out", default=os.path.join(ROOT, "chunks"))
    ap.add_argument("--check-js", action="store_true", help="compare output with n8n/code/build_cards.js (needs node)")
    args = ap.parse_args()
    kb = load_kb(args.kb)
    validate(kb)
    chunks = build_cards(kb)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "chunks.jsonl"), "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    with open(os.path.join(args.out, "chunks.json"), "w", encoding="utf-8") as f:
        json.dump(chunks, f, ensure_ascii=False, indent=1)
    kinds = {}
    for c in chunks: kinds[c["metadata"]["doc_type"]] = kinds.get(c["metadata"]["doc_type"], 0) + 1
    print(f"OK: {len(chunks)} chunks written to {args.out}  {kinds}")
    print(f'longest card: {max(len(c["text"]) for c in chunks)} chars')
    if args.check_js:
        js = os.path.join(ROOT, "n8n", "code", "build_cards.js")
        runner = os.path.join(ROOT, "scripts", "_run_build_cards.js")
        res = subprocess.run(["node", runner, js, args.kb], capture_output=True, text=True)
        if res.returncode: sys.exit(res.stderr)
        js_chunks = json.loads(res.stdout)
        bad = [p["id"] for p, q in zip(chunks, js_chunks) if p["text"] != q["text"]]
        if len(js_chunks) != len(chunks) or bad:
            sys.exit(f"PARITY FAIL: python={len(chunks)} js={len(js_chunks)} mismatches={bad[:5]}")
        print("PARITY OK: JS and Python cards are identical")


if __name__ == "__main__":
    main()
