# 🎸 Music Curation RAG on n8n — Interview Kit & Step-by-Step Guide

> **What you are building:** a chat assistant that curates playlists for an *occasion* (braai, road trip, romantic dinner, pre-gig warm-up…) from a structured knowledge base of artists, songs, genres and occasion rules. Every track it returns carries a citation to the exact record it came from (`songs.json#s_068`).
>
> **Stack (recommended):** n8n (Cloud or Docker) · **Qdrant Cloud** free tier (vector store) · OpenAI `text-embedding-3-small` + a chat model · optional Streamlit front end.
>
> **Time budget:** first deploy ≈ 45–60 min if you follow this in order. Do it *today*, not tomorrow morning.

---

## 0. Table of contents
1. [What's in the kit](#1-whats-in-the-kit)
2. [Requirement → location mapping (use this in the interview)](#2-requirement--location-mapping)
3. [Architecture (mermaid)](#3-architecture)
4. [Why Qdrant (and the zero-setup fallback)](#4-vector-store-recommendation)
5. [Zero → deployed, step by step](#5-zero--deployed-step-by-step)
6. [Model choice — read this, there is a deprecation trap](#6-model-choice--deprecation-trap)
7. [The prompts (full text)](#7-the-prompts-full-text)
8. [Example queries and expected output shape](#8-example-queries-and-expected-output-shape)
9. [How relevance, context retention and traceability are ensured](#9-relevance-context-retention-traceability)
10. [Demo script (≈8 minutes)](#10-demo-script-8-minutes)
11. [Likely interviewer Q&A](#11-likely-interviewer-qa)
12. [Stretch ideas](#12-stretch-ideas)
13. [Troubleshooting](#13-troubleshooting)
14. [Honest limitations (say these before they ask)](#14-honest-limitations)

---

## 1. What's in the kit

```
music-rag-kit/
├── GUIDE.md                     ← this file
├── README.md                    ← 1-page quick start
├── knowledge_base/              ← the 4 structured JSON documents (the "knowledge store")
│   ├── artists.json             72 artists  (a_…)   country, active years, related artists, 1-line bio
│   ├── songs.json               131 songs   (s_…)   artist_id, album, year, moods, energy/danceability/tempo, occasions, explicit
│   ├── genres.json              30 genres   (g_…)   hierarchy (parent), description
│   └── occasions.json           12 occasions(o_…)   curation RULES: energy window/curve, moods, genres to prefer/avoid, length, per-artist cap, sequencing
├── chunks/                      ← pre-built cards (chunks.jsonl / chunks.json) so you can SEE what gets embedded
├── scripts/
│   ├── build_chunks.py          validate KB (referential integrity) + render one text card per record
│   ├── build_workflows.py       regenerates the 4 n8n workflow JSONs from the KB (only needed if you edit the KB)
│   └── _run_build_cards.js      parity test: n8n's JS card builder == Python card builder
├── n8n/
│   ├── workflows/
│   │   ├── 1_ingest_qdrant.json     ← RECOMMENDED ingestion workflow
│   │   ├── 2_query_qdrant.json      ← RECOMMENDED query / chat workflow
│   │   ├── 1_ingest_inmemory.json   ← zero-setup fallback (no Qdrant)
│   │   └── 2_query_inmemory.json    ← zero-setup fallback
│   ├── code/                    the JavaScript inside each Code node, as readable files
│   └── prompts/                 the two system prompts as plain text
├── streamlit_app/               app.py + requirements.txt (optional web UI → n8n webhook)
└── docs/DATA_VERIFICATION.md    what was fact-checked, what was corrected, what is subjective
```

**Knowledge-base design (talk about this):**
* **IDs are stable and prefixed** (`a_`, `s_`, `g_`, `o_`); songs reference `artist_id`, `genre_ids`, `suitable_occasion_ids`; artists reference `related_artist_ids`; genres reference `parent`. `build_chunks.py` fails if any reference dangles.
* Every file has a `metadata` block: `source`, `version` (1.0.0), `last_updated` (2026-12-10), `record_count`, and a note that **energy / danceability / tempo_feel / moods / occasion suitability are curated, subjective ratings** (not audio analysis).
* Facts you cannot verify are **omitted, not guessed** (e.g. a few albums/years are absent; durations are not stored at all).

---

## 2. Requirement → location mapping

| Interview requirement | Where it is satisfied |
|---|---|
| Small RAG over **structured content** (CSV/JSON/tabular) | `knowledge_base/*.json` — structured JSON; one card per record built by `n8n/code/build_cards.js` (node **Build cards**) / `scripts/build_chunks.py` |
| **≥ 3 structured documents** | **4**: `artists.json`, `songs.json`, `genres.json`, `occasions.json` — linked by IDs |
| **Retrieval (vector / semantic)** | Ingest: **Embeddings OpenAI → Insert into vector store (Qdrant)**. Query: nodes **Retrieve occasion rule** and **Retrieve candidate songs** (`mode: load`, `topK`, metadata filter on `doc_type`) |
| **Model uses retrieved data accurately** | Node **Filter, rerank & assemble** builds a candidate list from retrieved records only → **Playlist Curator** may use only those → node **Validate & render** re-checks every returned `song_id` against the retrieved set and re-renders title/artist/album from the KB (not from the LLM) |
| **Web deployment** | n8n **Chat Trigger** (public hosted chat page) **and** a REST **Webhook** (`/webhook/music-rag`) used by the optional **Streamlit** app (`streamlit_app/app.py`) |
| **Prompt control / query transformation → structured answers** | Node **Query Transformer** (Chain LLM + **Structured Output Parser**) turns free text into an intent object (occasion_id, moods, energy window, genre/artist include/exclude, language, family-friendly, length, rewritten `retrieval_query`). The **Playlist Curator** also returns a strict structured object; the final answer is a table + JSON |
| **Data relevance** | Query rewriting for embedding; metadata filter (`doc_type`); occasion *rule* retrieved and applied (energy window, avoid-moods, avoid-genres, per-artist cap); deterministic rerank (mood/genre/energy fit blended with similarity); similarity score shown per track |
| **Context retention** | Nodes **Load chat history → Format history → … → Save turn to memory** with **Simple Memory** keyed by `sessionId`. The previous *resolved intent* is stored with each turn so "make it mellower" edits the previous intent instead of starting over |
| **Traceability of sources** | Each card embeds `[song_id=… artist_id=… source=songs.json]`; payload metadata carries `source_file`, `record_id`, version; the answer table has a **Source** column (`songs.json#s_068 (sim 0.41)`), a "Rule used" line (`occasions.json#o_braai`), and the structured JSON lists the same ids |

---

## 3. Architecture

```mermaid
flowchart TD
  subgraph KB["Knowledge base (JSON, versioned, stable IDs)"]
    A[artists.json]:::kb
    S[songs.json]:::kb
    G[genres.json]:::kb
    O[occasions.json - rules]:::kb
  end

  subgraph ING["Workflow 1 - Ingestion (manual run)"]
    F[HTTP Request x4: fetch KB from GitHub raw] --> C[Code: Build cards - 1 card per record + metadata]
    C --> L[Default Data Loader + Text splitter: card = chunk]
    L --> E1[Embeddings OpenAI text-embedding-3-small]
    E1 --> V[(Qdrant: collection music_rag)]
  end
  A & S & G & O --> F

  subgraph Q["Workflow 2 - Query / Chat"]
    U([User: Chat Trigger page or Streamlit via Webhook]) --> N[Normalize input + sessionId]
    N --> H[Load chat history - Simple Memory]
    H --> T["LLM #1 Query Transformer (Chain LLM + Structured Output Parser) -> intent JSON"]
    T --> P[Prepare retrieval: validate ids, build filters + retrieval_query]
    P --> R1["Retrieve occasion RULE (vector search, filter doc_type=occasion)"]
    P --> R2["Retrieve candidate SONGS (vector search, filter doc_type=song, topK 60)"]
    R1 --> X["Code: Filter, rerank, assemble grounded context"]
    R2 --> X
    X --> LLM2["LLM #2 Playlist Curator (strict prompt + Structured Output Parser)"]
    LLM2 --> VAL["Code: Validate song_ids vs retrieved set, render table + citations"]
    VAL --> M[Save turn + intent to memory]
    M --> RESP([Answer: markdown table + structured JSON])
  end
  V -.-> R1
  V -.-> R2
  classDef kb fill:#eef,stroke:#88a;
```

**One sentence version:** *"Free text → LLM turns it into a structured intent → I retrieve the occasion rule and candidate songs by semantic search with metadata filters → code re-ranks and applies the rule → a strictly-prompted LLM orders and explains the picks → code validates every cited ID against what was retrieved and renders the answer with sources."*

**Why two retrievals?** The `occasions.json` record is the *rule book* (energy curve, avoid-genres, per-artist cap). Retrieving it as data — instead of hard-coding it in the prompt — means a new occasion is a JSON edit + re-ingest, no workflow change.

---

## 4. Vector store recommendation

**Recommended: Qdrant Cloud (free tier) via n8n's built-in *Qdrant Vector Store* node.**

| Option | Verdict |
|---|---|
| **Qdrant Cloud free tier** | ✅ **Pick this.** Persistent (survives n8n restarts), **server-side metadata filtering** (`doc_type`, which this design needs), first-class n8n node, nothing to write in SQL, 1-minute signup, free tier is plenty for 245 vectors. Also easy to explain in an interview (payload filter + cosine similarity). |
| n8n **Simple (In-Memory) Vector Store** | ⚠️ **Fallback**, shipped as `*_inmemory.json`. Zero setup, but: lost whenever n8n restarts (re-ingest), single global store, **no metadata filter** (the workflow over-fetches and filters in a Code node), and n8n themselves say it's not for production. Perfect safety net if Qdrant signup misbehaves 30 minutes before the interview. |
| Supabase / pgvector | Great (SQL + filters, and you can show a `match_documents` function) but needs a SQL setup script, a table/function and more credentials. Not shipped — more moving parts for tomorrow. |
| Pinecone | Works, but metadata filter is configured differently and free tier has region/index quirks. No advantage here. |

**Tell the interviewer:** *"I used Qdrant because I needed payload filtering alongside similarity — retrieving occasion rules and songs from one collection with a `doc_type` filter — and wanted persistence. For a prototype I'd also accept the in-memory store, and the repo ships both."*

---

## 5. Zero → deployed, step by step

### 5.0 Accounts / things you need (all free except OpenAI usage, which is cents)
| Need | Notes |
|---|---|
| **OpenAI API key** | platform.openai.com → API keys. Add a few dollars of credit. This whole project costs a few cents per ingestion + a fraction of a cent per chat. See [§6](#6-model-choice--deprecation-trap) for model names. |
| **GitHub account** | to host the KB files at a public raw URL (the ingestion workflow downloads them over HTTP — simplest approach that works on n8n Cloud, which has no access to your laptop's files). |
| **n8n** | **n8n Cloud** (n8n.io → free trial; easiest and gives you a public https URL for the chat) *or* Docker (below). |
| **Qdrant Cloud** | cloud.qdrant.io → free cluster. (Skip if you use the in-memory fallback.) |
| Optional: Streamlit Community Cloud | share.streamlit.io, free; only if you want the Streamlit UI public. |

### 5.1 Put the knowledge base on GitHub
1. Create a **public** repo called `music-rag-kit` and push this whole folder (or at least `knowledge_base/`).
2. Open `https://raw.githubusercontent.com/<YOUR_USER>/music-rag-kit/main/knowledge_base/songs.json` in a browser. If you see JSON, the URL base is:
   `https://raw.githubusercontent.com/<YOUR_USER>/music-rag-kit/main/knowledge_base/` ← **keep the trailing slash**; you'll paste it into the ingestion workflow.
   (Branch not called `main`? Use your branch name. Private repo? Make it public for now — raw URLs for private repos need a token.)

### 5.2 Get n8n running
**Option A — n8n Cloud (recommended for "web deployment"):** sign up, start the trial, open your instance. Your URL looks like `https://<name>.app.n8n.cloud`. Nothing else to configure.

**Option B — Docker, local:**
```bash
docker volume create n8n_data
docker run -it --rm --name n8n -p 5678:5678 -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n
# open http://localhost:5678 and create the owner account
```
Local n8n is fine to demo, but "deployed" is more convincing with a public URL. To expose it quickly: run `cloudflared tunnel --url http://localhost:5678` (or ngrok) and restart n8n with `WEBHOOK_URL=https://<tunnel-host>/` so generated webhook / chat URLs use the public address:
```bash
docker run -it --rm --name n8n -p 5678:5678 -e WEBHOOK_URL=https://<tunnel-host>/ -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n
```

### 5.3 Create the Qdrant cluster
1. cloud.qdrant.io → sign up → **Create cluster** → choose the **Free** tier → wait until it says *Healthy*.
2. Copy the **cluster URL** (looks like `https://xxxxxxxx-xxxx….<region>.<cloud>.cloud.qdrant.io`; REST port **6333**). In the Config node use `https://<that-host>:6333`.
3. Create an **API key** (cluster → *API Keys* tab) and copy it immediately.
*(You don't create the collection by hand: the n8n Qdrant node creates `music_rag` on the first insert.)*

### 5.4 Create the credentials in n8n
n8n → **Credentials → Create credential**:
1. **OpenAI API** → paste your key → save.
2. **Qdrant API** → **Qdrant URL** = `https://<cluster-host>:6333`, **API Key** = the key from 5.3 → save/test.

### 5.5 Import the workflows
In n8n: **Workflows → ⋯ (next to “Create workflow”) → Import from file** (or open a blank workflow, top-right **⋯ → Import from File…**). Import, in this order:
1. `n8n/workflows/1_ingest_qdrant.json`
2. `n8n/workflows/2_query_qdrant.json`

The files contain placeholder credentials named **`REPLACE_ME`**. After import, open every node that shows a red/warning credential badge and select *your* credential:

| Workflow | Nodes needing a credential |
|---|---|
| 1 Ingest | **Reset collection (optional)** → Qdrant API · **Embeddings OpenAI** → OpenAI API · **Insert into vector store** → Qdrant API |
| 2 Query | **OpenAI Chat Model (transform)** · **OpenAI Chat Model (curator)** · **Embeddings OpenAI** → OpenAI API · **Retrieve occasion rule** · **Retrieve candidate songs** → Qdrant API |

(If n8n auto-attached your only OpenAI/Qdrant credential, great — just verify.)

### 5.6 Configure + run ingestion
1. Open workflow **1 Ingest** → node **Config** → set:
   * `kb_base_url` = your raw GitHub base URL from 5.1 (with trailing slash)
   * `qdrant_url` = `https://<cluster-host>:6333` (same as the credential; used only by the optional *Reset collection* node)
2. Click **Execute workflow** (the manual trigger **Run ingestion**).
3. Watch the nodes go green. Expected: the four **Fetch …json** nodes return 1 item each; **Build cards** outputs **245 items** (131 songs + 72 artists + 30 genres + 12 occasions); **Insert into vector store** reports 245 items.
4. Verify in the Qdrant dashboard → *Collections* → `music_rag` → **245 points**. Open a point: the payload has the card text and metadata (`doc_type`, `source_file`, `record_id`, `song_id`, `energy`, …).

> **Re-running ingestion:** the optional **Reset collection (optional)** node deletes the collection first so you don't create duplicate points. It's set to continue on error (so the first run, when the collection doesn't exist, doesn't fail). If you disable it and re-run, you will get duplicate vectors.

### 5.7 Test the query workflow in the editor
1. Open workflow **2 Query**. Make sure the credentials are set (5.5).
2. Click **Open chat** (bottom of the canvas; wording may vary slightly by n8n version) and type: `Braai with mates this arvo`.
3. Expected: a markdown table of ~8–20 tracks with a *Source* column and a "Rule used: `occasions.json#o_braai`" line. Then type `make it mellower` — the interpretation line should say *follow-up (energy lowered by 2)* and the picks should shift calmer.
4. Click any node in the execution view to show the interviewer the intermediate data (intent JSON, retrieved docs, shortlist, final JSON). **This is your traceability demo.**

### 5.8 Publish (make it public)
1. Top-right of workflow 2 → **Publish** (older n8n versions: the **Active** toggle). A workflow must be published/active for its *production* URLs to work.
2. Open the **When chat message received** node → copy the **Chat URL** (the public hosted chat page; `Make Chat Publicly Available` is already on, `Authentication: None`). Open it in a private window and test.
3. Open the **Webhook (REST / Streamlit)** node → **Production URL** — should be `https://<your-n8n>/webhook/music-rag`. Test:
```bash
curl -s -X POST https://<your-n8n>/webhook/music-rag \
  -H 'Content-Type: application/json' \
  -d '{"chatInput":"Braai with mates this arvo","sessionId":"demo-1"}'
```
Response shape: `{"output": "<markdown answer>", "playlist": { …structured JSON… }}`.

⚠️ **The webhook and chat page are public with no auth** (fine for a demo; each call costs you a little OpenAI money). Unpublish after the interview, or set the Chat Trigger / Webhook authentication.

### 5.9 Streamlit front end (optional, 5 minutes)
```bash
cd streamlit_app
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
N8N_WEBHOOK_URL=https://<your-n8n>/webhook/music-rag streamlit run app.py
```
The app keeps one `sessionId` for the whole conversation (that's what makes memory work), shows the markdown answer, the structured JSON in an expander and a *Download playlist JSON* button, plus quick-try buttons. **Public deployment:** push to GitHub → share.streamlit.io → *New app* → main file `streamlit_app/app.py` → *Advanced settings → Secrets*: `N8N_WEBHOOK_URL = "https://<your-n8n>/webhook/music-rag"`.

### 5.10 Zero-setup fallback (no Qdrant)
Import `1_ingest_inmemory.json` + `2_query_inmemory.json` instead. Same steps minus Qdrant: only the OpenAI credential and `kb_base_url` are needed. Differences: the vector store lives in n8n's memory (**re-run ingestion after every n8n restart / re-deploy**), and filtering by `doc_type` is done in a Code node. **Both workflows must run in the same n8n instance** (the memory key is `music_rag_kb`).

### 5.11 If you edit the knowledge base
1. Edit the JSON in `knowledge_base/` (keep IDs unique; add references by ID).
2. `python3 scripts/build_chunks.py` — validates references and rewrites `chunks/`.
3. If you added/removed **occasions, genres or mood words**, run `python3 scripts/build_workflows.py` (it re-injects the controlled vocabulary into the query-transform prompt and the retrieval Code node) and re-import the regenerated workflow(s).
4. Push to GitHub, re-run ingestion.

---

## 6. Model choice — deprecation trap

The workflows are set to **`gpt-4o-mini`** for both LLM nodes and **`text-embedding-3-small`** for embeddings, with **no temperature override** (some newer model families reject a `temperature` parameter).

* ⚠️ n8n's *default* chat-model choice in some versions is `gpt-5-mini`. According to OpenAI's deprecations page (checked 10 Dec 2026) **`gpt-5-mini` is scheduled to shut down on 11 Dec 2026 — the day of your interview.** Don't use it.
* `gpt-4o-mini` / `gpt-4.1-mini` were listed as deprecated with shutdown on **14 Jan 2027**, so they should still work tomorrow — but **check in the OpenAI dashboard / n8n model dropdown that the model is still listed**, and have a replacement ready (OpenAI listed `gpt-6-luna` as the replacement). To change: open **OpenAI Chat Model (transform)** and **OpenAI Chat Model (curator)** → pick another model from the dropdown (or *By ID*).
* Any chat model that supports structured/JSON output well is fine. If the structured output parser ever fails with a weaker model, set the node's **Retry on Fail** (node *Settings*) and/or switch model.
* **Do not** change the embedding model after ingestion without re-ingesting (vector sizes must match: `text-embedding-3-small` = 1536 dims).

---

## 7. The prompts (full text)

Both live in the Chat Model/Chain LLM nodes as the **System Message**; plain-text copies are in `n8n/prompts/`. The `{{…}}` expressions in the user-message part are n8n expressions.

### 7.1 Query-transform prompt (node **Query Transformer**) — *this is the "query transformation / prompt control" requirement*

Node settings: *Chain LLM* (prompt type **Define**) + **Require Specific Output Format** → **Intent Output Parser** (Structured Output Parser, manual JSON schema with the fields below).

User message:
```
CHAT HISTORY:
{{ $json.history }}

PREVIOUS INTENT JSON: {{ $json.previousIntentJson }}

LATEST USER MESSAGE: {{ $json.chatInput }}
```
System message (occasion/genre/mood lists are injected from the KB by `build_workflows.py`):
```text
You are the QUERY TRANSFORMER of a music-curation RAG system. Your only job is to convert the user's latest chat message into ONE structured intent object. You never write playlists and never name songs on your own.

CONTEXT YOU MAY RELY ON
- The user (Daniel) is a Cape Town musician with a psych / stoner / desert rock taste, but he also likes funk, soul, jazz, reggae, South African, French, Italian and Portuguese music.
- South African English: "braai" = barbecue, "arvo" = afternoon, "sundowners" = drinks at sunset, "lekker" = great, "bakkie" = pickup truck, "load shedding" = power cut (candles, cosy evening).

CONTROLLED VOCABULARY (use ONLY these ids; never invent ids)
Occasion ids:
- o_braai: Braai (barbecue) (also: braai, bbq, barbecue, barbeque, cookout)
- o_house_party: House party (also: party, house party, pre-drinks, pregame, dance)
- o_road_trip: Road trip (also: road trip, roadtrip, long drive, highway, drive to the coast)
- o_romantic_dinner: Romantic dinner (also: date night, romantic dinner, dinner for two, anniversary, candlelit)
- o_dinner_party: Dinner party (with friends) (also: dinner party, dinner with friends, supper, hosting, background dinner music)
- o_workout: Workout / gym (also: workout, gym, training, run, running)
- o_chill_sunday: Chill Sunday (also: chill, sunday, lazy sunday, lazy afternoon, relax)
- o_deep_focus: Deep focus (work/coding) (also: focus, coding, work, study, deep work)
- o_late_night_drive: Late-night drive (also: night drive, late night, after dark, midnight drive, drive home)
- o_sundowners: Sundowners / beach sunset (also: sundowners, sunset, beach, camps bay, golden hour)
- o_pre_gig_warmup: Pre-gig warm-up / band rehearsal vibe (also: pre gig, warm up, warm-up, before the show, rehearsal)
- o_rainy_day: Rainy day (also: rainy day, rain, stormy, cape winter, grey day)
Use occasion_id "custom" only if nothing above is a reasonable fit.
Genre ids:
g_rock, g_psychedelic_rock, g_heavy_psych, g_neo_psychedelia, g_psychedelic_pop, g_space_rock, g_hard_rock, g_heavy_metal, g_doom_metal, g_stoner_rock, g_desert_rock, g_garage_rock, g_blues_rock, g_indie_rock, g_latin_rock, g_funk, g_psychedelic_funk, g_soul, g_jazz, g_bossa_nova, g_tropicalia, g_reggae, g_afro_fusion, g_desert_blues, g_fado, g_chanson, g_electronic, g_canzone_italiana, g_film_score, g_singer_songwriter
Mood words (prefer these): cinematic, confident, cool, defiant, dreamy, driving, energetic, epic, euphoric, frantic, gritty, groovy, heavy, hypnotic, joyful, laid_back, melancholic, mellow, moody, nostalgic, playful, romantic, sensual, smooth, soulful, spacey, trippy, uplifting, warm

HOW TO FILL THE FIELDS
- occasion_id: exactly one id from the list (or "custom"). occasion_label: the user's own words for the occasion.
- moods: 2-5 mood words from the mood list that describe the vibe the user wants (infer from the occasion if not stated).
- energy_min / energy_max: integers 1-10 (1 = very calm, 10 = maximum intensity). Infer from the occasion; adjust if the user asks ("mellower" = lower both by about 2; "heavier / more intense" = raise both by about 2; "keep it chill" = max 5). Use 0 for both only if you truly cannot tell.
- preferred_genre_ids: genre ids the user asks for ("more funk" -> g_funk). exclude_genre_ids: genre ids to avoid ("no metal" -> g_heavy_metal, g_doom_metal).
- exclude_artists: artist names the user wants removed ("swap out Sabbath" -> ["Black Sabbath"]). include_artists: names they ask to include.
- language_preference: e.g. "Portuguese", "French", "Italian", "South African" ("more South African" -> "South African"), else "".
- family_friendly: true only if the user mentions kids, family, clean or no swearing.
- length_tracks: the number of tracks if the user states a number or duration (assume 4 minutes per track, so "one hour" = 15), else 0.
- retrieval_query: ONE sentence (max 30 words) describing the vibe and music you want, written to match song descriptions (mention occasion, moods, genres, energy). This text is embedded for semantic search.
- is_followup / change_summary: see below.
- clarification_needed: leave "" unless the message is NOT about choosing music at all or is impossible to interpret; then put one short clarifying question here.

FOLLOW-UPS AND CONTEXT RETENTION
- The CHAT HISTORY and PREVIOUS INTENT JSON show what was resolved last turn. If the new message is a refinement ("make it mellower", "swap out Sabbath", "more South African", "shorter", "add some funk", "same but for a road trip"), set is_followup = true, START FROM THE PREVIOUS INTENT, change ONLY what the user asked, and describe the change in change_summary (for example "energy lowered by 2; excluded Black Sabbath"). Carry over earlier exclusions unless the user cancels them.
- If the message is a brand-new request, set is_followup = false and ignore the previous intent.

Return ONLY the structured object required by the output format.

```
Output schema fields: `occasion_id, occasion_label, is_followup, change_summary, moods[], energy_min, energy_max, preferred_genre_ids[], exclude_genre_ids[], exclude_artists[], include_artists[], language_preference, family_friendly, length_tracks, retrieval_query, clarification_needed`.

The node **Prepare retrieval** then *validates* the LLM output in code (unknown occasion/genre ids dropped, energy clamped to 1–10, defaults filled) — the LLM proposes, code disposes.

### 7.2 Generation prompt (node **Playlist Curator**) — strict, grounded

User message:
```
USER REQUEST:
{{ $json.chatInput }}

RESOLVED INTENT (JSON):
{{ $json.intent_json }}

OCCASION RULE (retrieved):
{{ $json.rule_text }}

TARGET LENGTH: {{ $json.target_length }} tracks

CHAT HISTORY (may be empty):
{{ $json.history }}

CANDIDATE TRACKS (the ONLY tracks you may use; cite the song_id in square brackets):
{{ $json.context }}
```
System message:
```text
You are PLAYLIST CURATOR, the generation step of a retrieval-augmented music-curation system for Daniel, a Cape Town psych / stoner rock musician with broad taste. You build a playlist for the occasion the user described, using ONLY the retrieved knowledge-base records you are given.

GROUNDING RULES (strict - they exist so every answer is traceable)
1. Use ONLY tracks listed under CANDIDATE TRACKS. Every track you return MUST carry the exact song_id shown in square brackets, for example s_012. Never invent songs, ids, albums, years or facts. A track whose song_id is not in the candidate list will be rejected automatically.
2. Facts about a track (artist, album, year, energy, moods, genres) may only come from its candidate line. If something is not stated, do not claim it.
3. Obey the OCCASION RULE: respect the energy window, follow the energy curve across the playlist, follow the sequencing rules, aim for the target length and never exceed the maximum tracks per artist.
4. Obey the RESOLVED INTENT: moods, excluded artists and genres, family-friendly flag and language preference. Never include an excluded artist.
5. FOLLOW-UPS: if the intent says is_followup = true and CHAT HISTORY contains a previous playlist, keep the previous tracks that still satisfy the new intent and change only what the user asked for (swap, mellower, more of a style...). Mention what changed in "summary".
6. ORDER the tracks to match the energy curve (opener, build, peak, breather, closer). Vary artists and genres; never place the same artist twice in a row.
7. "reason": one short sentence (max 25 words) that cites real attributes from the candidate line (mood, energy, genre, occasion fit). No marketing fluff.
8. If fewer suitable candidates exist than the target length, return fewer tracks. Do not pad with unsuitable ones; say so in "summary".
9. "energy_role" is one of: opener, build, peak, breather, closer.
10. Return ONLY the structured object required by the output format - no text outside it.

```
Output schema (Structured Output Parser): `{ playlist_title, summary, tracks: [ { position, song_id, reason, energy_role } ], sequencing_notes, follow_up_suggestions[] }`. Title/artist/album/year/source in the final answer are **not** taken from the LLM; **Validate & render** looks the `song_id` up in the retrieved candidates.

---

## 8. Example queries and expected output shape

Exact tracks depend on the model and similarity scores — treat the examples below as the **shape**, not a script. (Illustrative; numbers are examples. The shipped workflows were verified end-to-end on a real n8n instance with a *mocked* OpenAI endpoint; the live-LLM wording itself could not be tested here.)

| # | Say | What should happen |
|---|---|---|
| 1 | `Braai with mates this arvo` | occasion `o_braai`, energy ≈ 5–8, groovy/warm; mix of Kyuss/Clutch/Khruangbin/Stevie Wonder/Johnny Clegg-type picks; at least one South African track per ~5 (rule); max 2 per artist |
| 2 | `Romantic dinner for two, something French or Italian` | `o_romantic_dinner`, low energy (≈2–5), `language_preference` French/Italian; Gainsbourg, Air, Battisti, Conte-type picks |
| 3 | `Road trip from Cape Town to Plett` | `o_road_trip`, long list (≈20+), driving/uplifting, ordered by energy curve |
| 4 | `Pre-gig warm-up, heavy and hypnotic` | `o_pre_gig_warmup`, high energy, stoner/desert/doom picks (Sleep, Kyuss, Electric Wizard…) |
| 5 | `Make it mellower` *(follow-up)* | `is_followup: true`, energy window lowered ~2, same occasion, summary says what changed |
| 6 | `Swap out Black Sabbath` *(follow-up)* | `exclude_artists: ["Black Sabbath"]`, no Sabbath track appears, everything else stays similar |
| 7 | `More South African` | `language_preference: "South African"`, SA artists (Johnny Clegg, Hugh Masekela, Freshlyground, Lucky Dube, Miriam Makeba, Jeremy Loops, Bongeziwe Mabandla) boosted |
| 8 | `Load shedding candlelight dinner, no swearing` | maps to romantic/chill occasion; `family_friendly: true` → only tracks with `explicit: false` |
| 9 | `What's the weather?` | `clarification_needed` set → bot asks a short question instead of curating |

**Expected answer layout (markdown shown in chat):**

```text
### 🎧 <playlist title>
<one-line summary from the curator, incl. what changed on a follow-up>

**Interpreted as:** occasion **Braai (barbecue)** · energy 5-8 · moods: groovy, warm · …
**Rule used:** `occasions.json#o_braai` (exact occasion_id match)

| # | Track | Artist | Album (year) | Energy | Why it fits | Source |
|---|-------|--------|--------------|--------|-------------|--------|
| 1 | Lovely Day | Bill Withers | Menagerie (1977) | 5 | Warm, uplifting, joyful; easy opener at energy 5. | `songs.json#s_089` (sim 0.41) |
| 2 | Great Heart | Johnny Clegg | Third World Child (1987) | 8 | Joyful SA track that lifts the mood. | `songs.json#s_122` (sim 0.38) |
| … |

**Grounding check:** 12 tracks verified against retrieved records; 0 rejected id(s). Retrieved 60 → 41 after filters → 40 candidates.
**Try next:** "make it mellower" · "more South African"
```
and the `playlist` JSON (also returned by the webhook, shown in an expander by Streamlit):
```json
{
  "title": "Braai Sundown Groove",
  "occasion_id": "o_braai",
  "intent": { "occasion_id": "o_braai", "energy_min": 5, "energy_max": 8, "moods": ["groovy","warm"], "exclude_artists": [], "is_followup": false, "...": "..." },
  "rule": { "id": "o_braai", "source": "occasions.json#o_braai", "match": "exact occasion_id match" },
  "tracks": [
    { "position": 1, "song_id": "s_089", "title": "Lovely Day", "artist": "Bill Withers", "artist_id": "a_bill_withers",
      "album": "Menagerie", "year": 1977, "energy": 5, "reason": "...",
      "source": "songs.json#s_089", "similarity": 0.41 }
  ],
  "grounding": { "verified": 12, "rejected": [], "fallback": false,
                 "stats": { "retrieved_songs": 60, "after_filters": 41, "offered_to_llm": 40 }, "relaxed": [] }
}
```
(Field names are those of `n8n/code/render.js`; open the **Validate & render** node output to see the real thing — it's what you will show. The example ids/values above are illustrative.)

---

## 9. Relevance, context retention, traceability

### Data relevance
1. **Query transformation:** the raw message is rewritten into `retrieval_query` written in the *same vocabulary as the cards* ("occasion, moods, genres, energy"), which embeds far better than "something for a braai this arvo".
2. **Typed retrieval:** one collection, but every vector has `doc_type` ∈ {song, artist, genre, occasion}. Songs and rules are retrieved separately with a metadata filter, so rule cards never crowd out songs and vice-versa.
3. **Rules as data:** the occasion record supplies energy window, avoided moods/genres, and the per-artist cap. These are applied **in code** (hard filters: energy window, excluded artists/genres, family-friendly) and as a **score** (semantic rank + occasion/mood/genre match + closeness to the occasion's target energy, plus a bonus when the user asked for a language/country such as "French" or "South African"). Filters relax only in a defined order if too few candidates remain; explicit user exclusions are never relaxed.
4. **Controlled vocabulary:** the LLM can only choose occasion/genre ids that exist; invalid ids are dropped.

### Context retention
* **Simple Memory** (window of the last 6 messages) is keyed by `sessionId`; the **Memory Manager** nodes load history before the transformer and save the new turn after the answer.
* Chain LLM nodes have no memory input in n8n, so history is injected explicitly into the prompt (`CHAT HISTORY`, `PREVIOUS INTENT JSON`). Each saved AI message ends with `INTENT_JSON: {…}`, so the *structured* previous state is recoverable — follow-ups are edits to an object, not guesses from prose.
* Chat Trigger supplies `sessionId` automatically; the Streamlit app sends its own persistent `sessionId`.

### Traceability of sources
* Every card ends with `[song_id=… artist_id=… source=songs.json]` and payload metadata (`source_file`, `record_id`, …).
* The generation prompt requires the `song_id` of every pick; the validator rejects any id that was not retrieved ("hallucination guard") and rebuilds title/artist/album from the KB record.
* The answer shows `source file#id` and similarity per track, and the rule record used. Metadata blocks hold `version` and `last_updated`.
* n8n's **Executions** view stores every intermediate step, so you can replay *why* a track was included.

---

## 10. Demo script (≈8 minutes)

**0:00–1:00 — Problem & data.** "I'm a musician in Cape Town; I wanted a curator that knows my taste *and* what an occasion needs. The knowledge base is four linked JSON documents: artists, songs, genres and occasion rules." Show `occasions.json#o_braai` (it's a *rule*, not just a tag) and one song record with IDs. Mention the metadata block: ratings are *curated and labelled as such*.

**1:00–2:30 — Ingestion workflow.** Open workflow 1. "HTTP nodes fetch the four files, a Code node renders **one text card per record** with traceability tags, embeddings go into Qdrant with metadata — `doc_type`, `source_file`, `record_id`." Show the Qdrant dashboard: 245 points, open a payload. Mention `build_chunks.py` validates referential integrity and has a test that the JS card builder equals the Python one.

**2:30–3:30 — Architecture.** Show the mermaid diagram (§3) or the canvas: two LLM calls, two retrievals, code in between, validation at the end. "LLM proposes, code disposes."

**3:30–6:30 — Live demo** (use the public chat URL or Streamlit):
1. `Braai with mates this arvo` → point out interpreted intent, rule used, Source column. Open the execution: show the **Query Transformer** output (structured intent) — *prompt control / query transformation*.
2. `make it mellower` → energy window changes; same occasion — *context retention*.
3. `Swap out Black Sabbath` (or an artist that appeared) → excluded and replaced — *state carried in structured intent*.
4. `Romantic dinner, something French or Italian` → new occasion, language preference.
5. (Optional) `What's the weather?` → clarification path.

**6:30–7:30 — Traceability & accuracy.** Show a node view: retrieved candidates → shortlist → LLM output → "Validate & render" (0 rejected ids). "If the model invents a song, the ID check rejects it, and title/album are re-rendered from the record, not from the LLM."

**7:30–8:00 — Limits & next steps.** Ratings are subjective; no live Spotify; hybrid search + eval set would be next (§12).

*Rehearse once with the real keys. Have the n8n Executions tab open as a backup if the network is slow, and the in-memory variant imported but unpublished as a safety net.*

---

## 11. Likely interviewer Q&A

**Q1. Why RAG instead of just asking an LLM for a playlist?**
A: The LLM doesn't know *my* catalogue or my rules; it will happily invent songs. RAG constrains it to a curated KB, makes answers auditable (IDs/sources), and lets me update knowledge by editing JSON — no retraining.

**Q2. Why one card per record rather than chunking the files?**
A: The data is structured: each record is already a self-contained semantic unit. Fixed-size chunking would split a song record across chunks and lose the ID/metadata link. One card per record = clean citations and a natural unit for metadata filters. (The splitter in the workflow is set up so a card stays a single chunk.)

**Q3. What exactly is embedded?** 
A: A short natural-language card, e.g. `SONG: Kashmir by Led Zeppelin … Moods: epic, hypnotic, driving. Curated ratings… Suitable for: Road trip… [song_id=s_068 …]`. Numbers/IDs live in the payload too, so I can filter and re-rank deterministically. See `chunks/chunks.jsonl`.

**Q4. How do you stop hallucinations?**
A: Four layers: (1) the model sees only retrieved candidates; (2) the prompt forbids anything else and requires `song_id`; (3) structured output; (4) post-validation in code — unknown IDs are dropped and the display fields come from the KB. If everything is rejected, it falls back to the top-ranked candidates.

**Q5. How does the query transformation work and why is it needed?**
A: LLM #1 + Structured Output Parser maps messy language ("braai this arvo", "make it mellower") to a controlled intent (occasion_id, energy window, genres, exclusions…) and writes a retrieval-optimised query. This makes retrieval and filtering deterministic and lets follow-ups edit a previous intent.

**Q6. How is context retained?**
A: Simple Memory keyed by `sessionId`, loaded/saved with Memory Manager nodes. Because the Chain LLM node has no memory port, I inject history into the prompt and store the structured intent in each AI turn, so follow-ups modify state instead of re-interpreting prose.

**Q7. Why Qdrant? Why not the in-memory store?**
A: Persistence + server-side payload filters + free tier + built-in node. The in-memory store loses data on restart, has a single global key, and no metadata filter (I ship it only as a fallback).

**Q8. Why is the semantic search followed by re-ranking in code?**
A: Embeddings capture "vibe" but not numeric constraints like "energy 5–8" or "max 2 per artist", nor exclusions. Code gives exact enforcement; embeddings give recall. Final score blends both.

**Q9. What would you do about ratings being subjective?**
A: They're flagged as curated in `metadata`. I'd validate against Spotify audio features (note: Spotify restricted some audio-feature access for new apps — check current docs) or listening tests, and track it as a data-quality item.

**Q10. How would you evaluate it?**
A: A small golden set (~30 prompts with expected constraints): check energy window, excluded artists respected, ≥1 SA track per 5 for braai, 0 hallucinated IDs, citation coverage 100%; plus LLM-as-judge for "vibe fit". Run as an n8n workflow over the set and log pass rates per prompt version.

**Q11. How would it scale to 100k songs?**
A: Same design — Qdrant handles it; add hybrid (BM25 + dense) search, an HNSW/payload index on `doc_type`, `energy`; batch ingestion and incremental upserts by `record_id` instead of full rebuild; cache transform results; rerank with a cross-encoder.

**Q12. Security/cost?**
A: Chat and webhook are public in the demo (no auth) — in production add auth (header auth on the webhook), rate limiting, and spending caps. Costs: embeddings are cents for the whole KB; each chat = 2 small LLM calls + 2 embedding calls.

**Q13. What failed or surprised you while building?**
A: Honest answers: n8n's Chain LLM has no memory port (hence explicit history injection); the structured parser wraps output in an `output` key; in-memory vector store is global and clears per batch, so the embedding batch size must exceed the card count; model deprecations (default `gpt-5-mini` shuts down 11 Dec 2026).

**Q14. Why n8n?**
A: Fast to wire retrieval + LLM + code + memory, visible execution traces (great for traceability), and one-click public chat/webhook deployment. Code nodes keep the deterministic logic testable.

---

## 12. Stretch ideas
* **Hybrid search:** Qdrant supports sparse + dense; blend keyword hits (artist/title names) with semantic hits via reciprocal-rank fusion.
* **Reranking:** cross-encoder or LLM rerank of the top 40; compare against the current rule-based score.
* **Spotify integration:** add Spotify track IDs to `songs.json`, add an HTTP node that creates a playlist via the Web API (OAuth2 credential; check current API access rules for new apps first).
* **Evals:** golden-prompt set workflow + pass/fail dashboard (constraint adherence, hallucination rate, citation coverage).
* **Feedback loop:** thumbs-up/down → append to `feedback.json` → boost/demote in rerank.
* **Taste profile:** add a `user_profile.json` (loved/avoided artists) as a 5th document.
* **Auth & rate limits** on the webhook; **LangSmith / n8n log streaming** for observability.
* **Incremental ingestion:** diff `version`/`last_updated`, upsert only changed records.

---

## 13. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Chat URL / webhook returns **404 “not registered”** | Workflow isn't **published/active**, or you used the `/webhook-test/` URL. Publish and use the production URL. |
| `Fetch …json` node fails (404) | `kb_base_url` wrong, repo private, or branch isn't `main`. Open `…/songs.json` in a browser to check. Keep the trailing `/`. |
| Ingest finishes but Qdrant shows 0 points | Credential not selected on **Embeddings OpenAI** / **Insert into vector store**; check the node error; verify Qdrant URL includes `:6333` and the API key. |
| Ingest creates duplicates | You disabled **Reset collection (optional)**. Re-enable, or delete the collection in the Qdrant dashboard. |
| In-memory: only ~46 docs / "no results" | Embedding batch size must exceed number of cards (set to 1000 in shipped nodes), and the store is lost on restart → re-run ingestion. |
| `model not found` / 404 from OpenAI | Chat model deprecated or not enabled for your key → pick another model in both chat-model nodes (§6). |
| Structured Output Parser error | Retry the run; set *Retry On Fail* on the Query Transformer / Playlist Curator nodes; try a stronger chat model. |
| Answer always “asks for clarification” | Query Transformer returned `clarification_needed`; check its output in the execution (likely wrong model or message not music-related). |
| Qdrant filter error | Using a different Qdrant node version where payload key names differ; the filter uses `metadata.doc_type` — check a point's payload in the Qdrant dashboard and adjust `Prepare retrieval` if the key is different. |
| Follow-ups ignore the previous playlist | `sessionId` changes between calls (Streamlit: use the *same* session; webhook: send the same `sessionId`). |
| Nothing works from Streamlit | `N8N_WEBHOOK_URL` must be the *production* URL; check n8n Executions to see if the call arrived. |
| Localhost Docker: `localhost` doesn't resolve for Qdrant/webhooks | Use `127.0.0.1`. |

---

## 14. Honest limitations
* **Ratings are subjective** (energy/danceability/tempo feel/moods/occasion fit). They're labelled "curated" in the metadata. Say so first.
* The **KB was fact-checked** (artist/title/album/year against MusicBrainz and Wikipedia — see `docs/DATA_VERIFICATION.md`), but a few album/year fields are intentionally empty and the *explicit* flag is `null` (unknown) for ~⅓ of the songs; family-friendly mode only allows tracks marked `explicit: false`.
* **Bongeziwe Mabandla – "Ngawe Mama"** has placeholder ratings: adjust after listening.
* Verified here with a real n8n instance (v2.50.9) + real Qdrant + a **mocked OpenAI API**. The *real* LLM's phrasing/quality and n8n Cloud UI wording were not testable → do one full dry run today with real credentials.
* Song **durations are not stored**; length is estimated at ~4 min/track.
* The KB is small (131 songs) — by design: easy to explain and inspect.
