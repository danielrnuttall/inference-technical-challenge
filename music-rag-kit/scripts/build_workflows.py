#!/usr/bin/env python3
"""
build_workflows.py - (re)generate the importable n8n workflow JSON files.

Why a generator? The workflows embed things that come from the knowledge base (the list of valid occasion /
genre ids used in the query-transform prompt) and the JavaScript in n8n/code/*.js. Regenerate after editing
either of them:      python3 scripts/build_workflows.py
Outputs (n8n/workflows/):
    1_ingest_qdrant.json      2_query_qdrant.json        <- recommended (Qdrant Cloud free tier)
    1_ingest_inmemory.json    2_query_inmemory.json      <- zero-setup fallback (n8n In-Memory Vector Store)
Standard library only.
"""
import json, os, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, "knowledge_base")
CODE = os.path.join(ROOT, "n8n", "code")
PROMPTS = os.path.join(ROOT, "n8n", "prompts")
OUT = os.path.join(ROOT, "n8n", "workflows")
NS = uuid.UUID("6f1b2f0e-5c1d-4c52-9a55-2a6c0a8f1f00")
COLLECTION = "music_rag"
MEMORY_KEY = "music_rag_kb"
DEFAULT_KB_URL = "https://raw.githubusercontent.com/YOUR_GITHUB_USER/music-rag-kit/main/knowledge_base/"

def uid(*parts): return str(uuid.uuid5(NS, "/".join(parts)))
def read(path):
    with open(path, encoding="utf-8") as f: return f.read()

def kb_lists():
    occ = json.loads(read(os.path.join(KB, "occasions.json")))["occasions"]
    gen = json.loads(read(os.path.join(KB, "genres.json")))["genres"]
    songs = json.loads(read(os.path.join(KB, "songs.json")))
    return occ, gen, songs["metadata"]["mood_vocabulary"]

class WF:
    def __init__(self, name, tag):
        self.name, self.tag = name, tag
        self.nodes, self.conns = [], {}
    def node(self, name, type_, version, params, pos, **extra):
        n = {"parameters": params, "id": uid(self.tag, name), "name": name, "type": type_, "typeVersion": version, "position": list(pos)}
        n.update(extra); self.nodes.append(n); return name
    def link(self, src, dst, kind="main", src_index=0, dst_index=0):
        self.conns.setdefault(src, {}).setdefault(kind, [])
        lst = self.conns[src][kind]
        while len(lst) <= src_index: lst.append([])
        lst[src_index].append({"node": dst, "type": kind, "index": dst_index})
    def sticky(self, name, content, pos, w=360, h=200, color=4):
        self.node(name, "n8n-nodes-base.stickyNote", 1, {"content": content, "height": h, "width": w, "color": color}, pos)
    def dump(self):
        return {"name": self.name, "nodes": self.nodes, "connections": self.conns, "active": False,
                "settings": {"executionOrder": "v1"}, "versionId": uid(self.tag, "version"), "meta": {"templateCredsSetupCompleted": False},
                "id": uid(self.tag, "workflow")[:16].replace("-", ""), "tags": []}

# ---- credential placeholders (replace after import: open each red node and pick your credential)
CRED_OPENAI = {"openAiApi": {"id": "REPLACE_ME", "name": "OpenAI account (REPLACE_ME)"}}
CRED_QDRANT = {"qdrantApi": {"id": "REPLACE_ME", "name": "Qdrant account (REPLACE_ME)"}}

def assign(name, value, typ="string"):
    return {"id": uid("assign", name, value[:30]), "name": name, "value": value, "type": typ}

def vector_node(wf, store, name, mode, pos, embeddings, **kw):
    """store = 'qdrant' | 'inmemory'. kw: prompt, topK, filter_expr (qdrant only)."""
    if store == "qdrant":
        p = {"mode": mode, "qdrantCollection": {"__rl": True, "value": COLLECTION, "mode": "id"}}
        if mode == "load":
            p.update({"prompt": kw["prompt"], "topK": kw["topK"], "includeDocumentMetadata": True})
            p["options"] = {"searchFilterJson": kw["filter_expr"]}
        n = wf.node(name, "@n8n/n8n-nodes-langchain.vectorStoreQdrant", 1.3, p, pos, credentials=CRED_QDRANT, **({"alwaysOutputData": True} if mode == "load" else {}))
    else:
        p = {"mode": mode, "memoryKey": {"__rl": True, "value": MEMORY_KEY, "mode": "list", "cachedResultName": MEMORY_KEY}}
        if mode == "insert": p.update({"clearStore": True, "embeddingBatchSize": 1000})  # batch > chunk count: clearStore runs once per batch!
        if mode == "load": p.update({"prompt": kw["prompt"], "topK": kw["topK"], "includeDocumentMetadata": True})
        n = wf.node(name, "@n8n/n8n-nodes-langchain.vectorStoreInMemory", 1.3, p, pos, **({"alwaysOutputData": True} if mode == "load" else {}))
    wf.link(embeddings, n, "ai_embedding")
    return n

def embeddings_node(wf, pos):
    return wf.node("Embeddings OpenAI", "@n8n/n8n-nodes-langchain.embeddingsOpenAi", 1.2,
                   {"model": "text-embedding-3-small", "options": {}}, pos, credentials=CRED_OPENAI)

# ======================================================================== INGESTION
def build_ingest(store):
    wf = WF(f"Music RAG - 1. Ingest knowledge base ({'Qdrant' if store == 'qdrant' else 'In-Memory'})", "ingest-" + store)
    wf.sticky("Note - what this does",
              "## 1. Ingestion\n1. Set `kb_base_url` in **Config** (public URL of your `knowledge_base/` folder, e.g. GitHub raw URL, ending with `/`).\n"
              "2. **Fetch** the 4 JSON files.\n3. **Build cards**: one text card per song/artist/genre/occasion, joined across files, with traceability metadata (doc_type, source_file, record_id, ids).\n"
              "4. **Embed** (OpenAI text-embedding-3-small) and **insert** into the vector store.\n"
              + ("\nRe-running is safe: *Reset collection* deletes the Qdrant collection first (needs `qdrant_url` in Config)." if store == "qdrant" else
                 "\nIn-Memory store: `Clear Store` is on, so re-running replaces the content. The store is lost when n8n restarts - just run this workflow again."),
              (-40, -80), 520, 230)
    wf.node("Run ingestion", "n8n-nodes-base.manualTrigger", 1, {}, (0, 200))
    cfg = [assign("kb_base_url", DEFAULT_KB_URL)]
    if store == "qdrant":
        cfg.append(assign("qdrant_url", "https://YOUR-CLUSTER-ID.REGION.cloud.qdrant.io:6333"))
    wf.node("Config", "n8n-nodes-base.set", 3.4, {"assignments": {"assignments": cfg}, "options": {}}, (220, 200))
    wf.link("Run ingestion", "Config")
    prev = "Config"; x = 440
    if store == "qdrant":
        wf.node("Reset collection (optional)", "n8n-nodes-base.httpRequest", 4.2,
                {"method": "DELETE", "url": f"={{{{ $('Config').first().json.qdrant_url.replace(/\\/$/, '') }}}}/collections/{COLLECTION}",
                 "authentication": "predefinedCredentialType", "nodeCredentialType": "qdrantApi", "options": {}},
                (x, 200), credentials=CRED_QDRANT, continueOnFail=True, notes="Deletes the collection so re-ingestion never creates duplicates. Safe if the collection does not exist yet.")
        wf.link(prev, "Reset collection (optional)"); prev = "Reset collection (optional)"; x += 220
    for f in ("artists", "songs", "genres", "occasions"):
        nm = f"Fetch {f}.json"
        wf.node(nm, "n8n-nodes-base.httpRequest", 4.2,
                {"url": f"={{{{ $('Config').first().json.kb_base_url + '{f}.json' }}}}",
                 "options": {"response": {"response": {"responseFormat": "json"}}}}, (x, 200))
        wf.link(prev, nm); prev = nm; x += 220
    wf.node("Build cards", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": read(os.path.join(CODE, "build_cards.js"))}, (x, 200),
            notes="Joins songs + artists + genres + occasions into one text card per record. Mirrors scripts/build_chunks.py.")
    wf.link(prev, "Build cards"); x += 240
    emb = embeddings_node(wf, (x - 40, 520))
    ins = vector_node(wf, store, "Insert into vector store", "insert", (x, 200), emb)
    wf.link("Build cards", ins)
    meta = [("doc_type", "doc_type"), ("source_file", "source_file"), ("record_id", "record_id"), ("song_id", "song_id"), ("artist_id", "artist_id"),
            ("occasion_id", "occasion_id"), ("title", "title"), ("artist_name", "artist_name"), ("energy", "energy")]
    mv = [{"name": n, "value": f"={{{{ $json.metadata.{k} }}}}"} for n, k in meta]
    mv.append({"name": "record", "value": "={{ JSON.stringify($json.metadata.record) }}"})
    wf.node("Default Data Loader", "@n8n/n8n-nodes-langchain.documentDefaultDataLoader", 1.1,
            {"dataType": "json", "jsonMode": "expressionData", "jsonData": "={{ $json.text }}", "textSplittingMode": "custom",
             "options": {"metadata": {"metadataValues": mv}}}, (x + 220, 440))
    wf.node("Text Splitter (card = chunk)", "@n8n/n8n-nodes-langchain.textSplitterRecursiveCharacterTextSplitter", 1,
            {"chunkSize": 3000, "chunkOverlap": 0, "options": {}}, (x + 220, 620),
            notes="chunkSize is deliberately larger than any card, so each card stays ONE chunk (we chunk by record, not by character count).")
    wf.link("Text Splitter (card = chunk)", "Default Data Loader", "ai_textSplitter")
    wf.link("Default Data Loader", ins, "ai_document")
    return wf.dump()

# ======================================================================== QUERY
def schema(props, required):
    return json.dumps({"type": "object", "properties": props, "required": required}, indent=2)

def build_query(store):
    occ, gen, moods = kb_lists()
    wf = WF(f"Music RAG - 2. Playlist curator chat ({'Qdrant' if store == 'qdrant' else 'In-Memory'})", "query-" + store)
    occ_js = json.dumps([{"id": o["id"], "name": o["occasion"], "aliases": o["aliases"]} for o in occ])
    gen_js = json.dumps({g["id"]: g["name"] for g in gen})
    occ_list = "\n".join(f'- {o["id"]}: {o["occasion"]} (also: {", ".join(o["aliases"][:5])})' for o in occ)
    gen_list = ", ".join(g["id"] for g in gen)
    tsys = read(os.path.join(PROMPTS, "query_transform_system.txt")).replace("__OCCASION_LIST__", occ_list).replace("__GENRE_LIST__", gen_list).replace("__MOOD_LIST__", ", ".join(moods))
    csys = read(os.path.join(PROMPTS, "playlist_curator_system.txt"))
    prep_js = read(os.path.join(CODE, "prepare_retrieval.js")).replace("__OCCASIONS__", occ_js).replace("__GENRES__", gen_js)

    wf.sticky("Note - pipeline", "## 2. Query pipeline\nChat -> **history** -> **query transform** (LLM -> structured intent) -> **retrieve rule + songs** (vector search + metadata filter) -> **filter & rerank** with occasion rules -> **generate** (strict prompt, structured output) -> **validate ids / render with citations** -> **save to memory**.\n\nPublic chat URL: open *When chat message received* -> copy the Chat URL (workflow must be **Active**). REST alternative: POST /webhook/music-rag.", (-60, -140), 640, 190)
    wf.sticky("Note - credentials", "### Credentials to set\n- OpenAI (3 nodes: 2 chat models + embeddings)\n" + ("- Qdrant (2 retrieval nodes) - same credential as ingestion\n- Collection name: `music_rag`" if store == "qdrant" else "- In-Memory store key: `music_rag_kb` (must match the ingestion workflow)"), (1050, -140), 380, 170, 5)

    wf.node("When chat message received", "@n8n/n8n-nodes-langchain.chatTrigger", 1.1,
            {"public": True, "mode": "hostedChat", "authentication": "none",
             "initialMessages": "Hi! 🎸 I'm your playlist curator. Tell me what you're up to - a braai, a road trip, a romantic dinner, a pre-gig warm-up - and I'll build a playlist from my knowledge base. You can refine it afterwards: \"make it mellower\", \"swap out Sabbath\", \"more South African\".",
             "options": {"title": "🎸 Playlist Curator", "subtitle": "RAG over artists, songs, genres and occasion rules", "inputPlaceholder": "e.g. braai with mates this arvo...",
                         "responseMode": "lastNode", "allowedOrigins": "*", "loadPreviousSession": "notSupported"}},
            (0, 240), webhookId=uid("query-" + store, "chat-webhook"))
    wf.node("Webhook (REST / Streamlit)", "n8n-nodes-base.webhook", 2.1,
            {"httpMethod": "POST", "path": "music-rag", "authentication": "none", "responseMode": "lastNode", "responseData": "firstEntryJson", "options": {}},
            (0, 420), webhookId=uid("query-" + store, "rest-webhook"))
    wf.node("Normalize Input", "n8n-nodes-base.set", 3.4,
            {"assignments": {"assignments": [
                assign("chatInput", "={{ $json.chatInput ?? $json.body?.chatInput ?? '' }}"),
                assign("sessionId", "={{ $json.sessionId ?? $json.body?.sessionId ?? 'default-session' }}")]}, "options": {}}, (240, 330))
    wf.link("When chat message received", "Normalize Input"); wf.link("Webhook (REST / Streamlit)", "Normalize Input")

    mem = wf.node("Simple Memory", "@n8n/n8n-nodes-langchain.memoryBufferWindow", 1.3,
                  {"sessionIdType": "customKey", "sessionKey": "={{ $('Normalize Input').first().json.sessionId }}", "contextWindowLength": 6}, (480, 560),
                  notes="Per-session window memory (in n8n process memory). Swap for Postgres/Redis Chat Memory for persistence.")
    wf.node("Load chat history", "@n8n/n8n-nodes-langchain.memoryManager", 1.1, {"mode": "load", "simplifyOutput": True, "options": {"groupMessages": True}}, (480, 330))
    wf.link("Normalize Input", "Load chat history"); wf.link(mem, "Load chat history", "ai_memory")
    wf.node("Format history", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": read(os.path.join(CODE, "format_history.js"))}, (720, 330))
    wf.link("Load chat history", "Format history")

    # --- query transformation
    intent_schema = schema({
        "occasion_id": {"type": "string"}, "occasion_label": {"type": "string"}, "is_followup": {"type": "boolean"}, "change_summary": {"type": "string"},
        "moods": {"type": "array", "items": {"type": "string"}}, "energy_min": {"type": "integer"}, "energy_max": {"type": "integer"},
        "preferred_genre_ids": {"type": "array", "items": {"type": "string"}}, "exclude_genre_ids": {"type": "array", "items": {"type": "string"}},
        "exclude_artists": {"type": "array", "items": {"type": "string"}}, "include_artists": {"type": "array", "items": {"type": "string"}},
        "language_preference": {"type": "string"}, "family_friendly": {"type": "boolean"}, "length_tracks": {"type": "integer"},
        "retrieval_query": {"type": "string"}, "clarification_needed": {"type": "string"}},
        ["occasion_id", "occasion_label", "is_followup", "change_summary", "moods", "energy_min", "energy_max", "preferred_genre_ids", "exclude_genre_ids",
         "exclude_artists", "include_artists", "language_preference", "family_friendly", "length_tracks", "retrieval_query", "clarification_needed"])
    qt = wf.node("Query Transformer", "@n8n/n8n-nodes-langchain.chainLlm", 1.7,
                 {"promptType": "define",
                  "text": "=CHAT HISTORY:\n{{ $json.history }}\n\nPREVIOUS INTENT JSON: {{ $json.previousIntentJson }}\n\nLATEST USER MESSAGE: {{ $json.chatInput }}",
                  "hasOutputParser": True,
                  "messages": {"messageValues": [{"type": "SystemMessagePromptTemplate", "message": tsys}]}}, (960, 330),
                 notes="PROMPT CONTROL / QUERY TRANSFORMATION: free text -> structured intent (occasion id, moods, energy window, exclusions, retrieval query).")
    wf.node("OpenAI Chat Model (transform)", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 1.2,
            {"model": {"__rl": True, "value": "gpt-4o-mini", "mode": "list", "cachedResultName": "gpt-4o-mini"}, "options": {}}, (900, 560), credentials=CRED_OPENAI)
    wf.node("Intent Output Parser", "@n8n/n8n-nodes-langchain.outputParserStructured", 1.3, {"schemaType": "manual", "inputSchema": intent_schema}, (1060, 560))
    wf.link("Format history", qt)
    wf.link("OpenAI Chat Model (transform)", qt, "ai_languageModel"); wf.link("Intent Output Parser", qt, "ai_outputParser")

    wf.node("Prepare retrieval", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": prep_js}, (1220, 330),
            notes="Validates the intent against the controlled vocabulary (ids), builds the retrieval query text and metadata filters.")
    wf.link(qt, "Prepare retrieval")
    wf.node("Needs clarification?", "n8n-nodes-base.if", 2.2,
            {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                            "conditions": [{"id": uid("if", "clar"), "leftValue": "={{ $json.needs_clarification }}", "rightValue": "",
                                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}], "combinator": "and"}, "options": {}}, (1440, 330))
    wf.link("Prepare retrieval", "Needs clarification?")
    wf.node("Ask for clarification", "n8n-nodes-base.set", 3.4,
            {"assignments": {"assignments": [assign("output", "={{ $json.intent.clarification_needed || 'Tell me what the music is for (a braai, a road trip, a dinner...) and I will build a playlist.' }}")]}, "options": {}}, (1660, 200))
    wf.link("Needs clarification?", "Ask for clarification", src_index=0)

    emb = embeddings_node(wf, (1700, 700))
    # --- retrieval (rule lookup with metadata filter, then song semantic search)
    if store == "qdrant":
        rule = vector_node(wf, store, "Retrieve occasion rule", "load", (1660, 430), emb, prompt="={{ $json.ruleQuery }}", topK=3, filter_expr="={{ $json.ruleFilter }}")
    else:
        rule = vector_node(wf, store, "Retrieve occasion rule", "load", (1660, 430), emb, prompt="={{ $json.ruleQuery }}", topK=60)
    wf.link("Needs clarification?", rule, src_index=1)
    wf.node("Pick occasion rule", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": read(os.path.join(CODE, "pick_rule.js"))}, (1880, 430))
    wf.link(rule, "Pick occasion rule")
    if store == "qdrant":
        songs = vector_node(wf, store, "Retrieve candidate songs", "load", (2100, 430), emb, prompt="={{ $json.retrievalQuery }}", topK=60, filter_expr="={{ $json.songFilter }}")
    else:
        songs = vector_node(wf, store, "Retrieve candidate songs", "load", (2100, 430), emb, prompt="={{ $json.retrievalQuery }}", topK=140)
    wf.link("Pick occasion rule", songs)
    wf.node("Filter, rerank & assemble", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": read(os.path.join(CODE, "shortlist.js"))}, (2320, 430),
            notes="Hard filters + rule-based rerank + per-artist cap; builds the grounded CONTEXT block with source ids.")
    wf.link(songs, "Filter, rerank & assemble")

    # --- generation
    playlist_schema = schema({
        "playlist_title": {"type": "string"}, "summary": {"type": "string"},
        "tracks": {"type": "array", "items": {"type": "object", "properties": {"position": {"type": "integer"}, "song_id": {"type": "string"}, "reason": {"type": "string"}, "energy_role": {"type": "string"}},
                                                "required": ["position", "song_id", "reason", "energy_role"]}},
        "sequencing_notes": {"type": "string"}, "follow_up_suggestions": {"type": "array", "items": {"type": "string"}}},
        ["playlist_title", "summary", "tracks", "sequencing_notes", "follow_up_suggestions"])
    cur_text = ("=USER REQUEST:\n{{ $json.chatInput }}\n\nRESOLVED INTENT (JSON):\n{{ $json.intent_json }}\n\nOCCASION RULE (retrieved):\n{{ $json.rule_text }}\n\n"
                "TARGET LENGTH: {{ $json.target_length }} tracks\n\nCHAT HISTORY (may be empty):\n{{ $json.history }}\n\n"
                "CANDIDATE TRACKS (the ONLY tracks you may use; cite the song_id in square brackets):\n{{ $json.context }}")
    cur = wf.node("Playlist Curator", "@n8n/n8n-nodes-langchain.chainLlm", 1.7,
                  {"promptType": "define", "text": cur_text, "hasOutputParser": True,
                   "messages": {"messageValues": [{"type": "SystemMessagePromptTemplate", "message": csys}]}}, (2540, 430),
                  notes="Grounded generation: strict system prompt + retrieved records only + structured JSON output.")
    wf.node("OpenAI Chat Model (curator)", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 1.2,
            {"model": {"__rl": True, "value": "gpt-4o-mini", "mode": "list", "cachedResultName": "gpt-4o-mini"}, "options": {}}, (2480, 660), credentials=CRED_OPENAI)
    wf.node("Playlist Output Parser", "@n8n/n8n-nodes-langchain.outputParserStructured", 1.3, {"schemaType": "manual", "inputSchema": playlist_schema}, (2640, 660))
    wf.link("Filter, rerank & assemble", cur)
    wf.link("OpenAI Chat Model (curator)", cur, "ai_languageModel"); wf.link("Playlist Output Parser", cur, "ai_outputParser")
    wf.node("Validate & render", "n8n-nodes-base.code", 2, {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": read(os.path.join(CODE, "render.js"))}, (2760, 430),
            notes="Grounding guard: re-looks-up every returned song_id in the retrieved candidates, rejects unknown ids, renders citations from KB records.")
    wf.link(cur, "Validate & render")
    wf.node("Save turn to memory", "@n8n/n8n-nodes-langchain.memoryManager", 1.1,
            {"mode": "insert", "insertMode": "insert",
             "messages": {"messageValues": [
                 {"type": "user", "message": "={{ $('Normalize Input').first().json.chatInput }}"},
                 {"type": "ai", "message": "={{ $json.memory_summary }}"}]}}, (2980, 430))
    wf.link("Validate & render", "Save turn to memory"); wf.link(mem, "Save turn to memory", "ai_memory")
    wf.node("Final response", "n8n-nodes-base.set", 3.4,
            {"assignments": {"assignments": [assign("output", "={{ $('Validate & render').first().json.output }}"),
                                             assign("playlist", "={{ $('Validate & render').first().json.playlist }}", "object")]}, "options": {}}, (3200, 430))
    wf.link("Save turn to memory", "Final response")
    return wf.dump()

def main():
    os.makedirs(OUT, exist_ok=True)
    files = {"1_ingest_qdrant.json": build_ingest("qdrant"), "1_ingest_inmemory.json": build_ingest("inmemory"),
             "2_query_qdrant.json": build_query("qdrant"), "2_query_inmemory.json": build_query("inmemory")}
    for name, wf in files.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(wf, f, indent=2, ensure_ascii=False); f.write("\n")
        print("wrote", name, len(wf["nodes"]), "nodes")

if __name__ == "__main__":
    main()
