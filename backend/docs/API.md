# API Reference

Complete contract for the Undip Research Semantic Search API. Every field,
status, and error below matches `service/main.py` (app version `0.3.0`).

- Base URL (local): `http://localhost:8000`
- Media type: `application/vnd.api+json` for search responses (JSON:API 1.1); `application/json` for `/health` and `/ready`
- Interactive docs: `/docs` · schema: `/openapi.json`

## Contents

- [Scoring: similarity, not distance](#scoring-similarity-not-distance)
- [`GET /api/v1/journals`](#get-apiv1journals)
- [`GET /health`](#get-health)
- [`GET /ready`](#get-ready)
- [Admin authentication](#admin-authentication)
- [Admin settings and guidance](#admin-settings-and-guidance)
- [Errors](#errors)
- [CORS](#cors)
- [Limits and timing](#limits-and-timing)
- [Contract changelog](#contract-changelog)

## Scoring: similarity, not distance

ChromaDB returns a **cosine distance**. The API exposes a **similarity**:

```
score = round(1 - cosine_distance, 6)
```

Higher `score` means closer. `threshold` is a **minimum** similarity — the opposite
of the distance semantics used in the first version of this API (and in the
retired ingestion notebook).

| distance | score | passes `threshold: 0.5`? |
|---|---|---|
| 0.10 | 0.90 | yes — very close match |
| 0.50 | 0.50 | yes — exactly on the boundary |
| 0.90 | 0.10 | no — filtered out |

The comparison uses the rounded value, so a distance of `0.5` passes at
`threshold: 0.5` rather than failing on floating-point noise.

**Field names are English**, matching the wire contract. Values stay Indonesian,
matching the product language. They are quoted verbatim throughout this document:

| Key | Meaning |
|---|---|
| `rank` | rank (dense, 1-based, after threshold filtering) |
| `score` | similarity score |
| `title` | title |
| `authors` | authors |
| `abstract` | abstract / description |
| `summary` | AI summary |
| `summary_error` | reason the summary is missing |
| `guidance` | guidance for the user |
| `best_score` | highest similarity found (even if below threshold) |

---

## `GET /api/v1/journals`

A JSON:API 1.1 collection endpoint. The response `Content-Type` is always
`application/vnd.api+json`. The query travels in `filter[q]`, the threshold in
`filter[threshold]`, and pagination in `page[size]` / `page[number]`.

### Query parameters

| Parameter | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `filter[q]` | string | yes | at least 1 character **after** trimming | Leading/trailing whitespace is stripped, so `"   "` is rejected. Maximum length 512 characters. Indonesian and English both work. |
| `filter[threshold]` | number | no | `0.1 ≤ threshold ≤ 0.9` by default | Default `0.60`. Minimum similarity; higher is stricter. The accepted range and default are deployment settings: `THRESHOLD_MIN` / `THRESHOLD_MAX` / `THRESHOLD_DEFAULT` (see [Configuration](../README.md#configuration)). The default is measured on the shipped corpus; see [Why the default is 0.60](../README.md#why-the-default-is-060). |
| `page[size]` | integer | no | `1 ≤ size ≤ 100`, default `10` | Upper bound is `SEARCH_N_RESULTS` (100). |
| `page[number]` | integer | no | `≥ 1`, default `1` | 1-based page index into the filtered set. |

A missing or whitespace-only `filter[q]` is a `422`. The default page size is 10.

```bash
curl -G http://localhost:8000/api/v1/journals \
  -H "Accept: application/vnd.api+json" \
  --data-urlencode "filter[q]=faktor risiko stunting balita" \
  --data-urlencode "filter[threshold]=0.60" \
  --data-urlencode "page[size]=10" \
  --data-urlencode "page[number]=1"
```

### Response document

Always `200 OK` for a valid request — LLM failures do not produce error
statuses. `data` and `errors` never coexist in the same document.

| Member | Type | Meaning |
|---|---|---|
| `jsonapi` | object | `{"version": "1.1"}` |
| `links` | object | `self`, `first`, `last`, `prev`, `next`. `prev`/`next` are `null` at the boundaries. |
| `meta.query` | string | Echo of the trimmed request query |
| `meta.threshold` | number | Echo of the applied threshold |
| `meta.status` | enum | `full`, `list_only`, or `no_results` |
| `meta.summary` | string \| null | AI summary with `[n]` citations; `null` unless `status` is `full`. Built once over the whole filtered set, so identical on every page. |
| `meta.summary_error` | string \| null | User-facing reason the summary is missing; `null` unless `status` is `list_only` |
| `meta.best_score` | number \| null | Best similarity found when nothing passed the threshold; `null` otherwise (and `null` when the collection is empty) |
| `meta.guidance` | array of string | For `no_results`: the threshold applied, the best similarity found, and generic suggestions. It never tells the user to lower the threshold. |
| `meta.page` | object | `{size, number, total}` |
| `data` | array | The page's resources, best first; may be empty |

Every member is always present. `null` and `[]` are meaningful — see the status
matrix.

### Pagination and `meta.page.total`

`meta.page.total` is the size of the **filtered fetched set**, capped at
`SEARCH_N_RESULTS` (100). The service always asks Chroma for the top 100 nearest
neighbours, so a query with more than 100 matches reports `total: 100`, not the
true corpus-wide count. `links.last` is derived from that same capped total, so
`total` and `last` always agree. Both are deliberately capped: there is no way
to page past the 100th match.

### `data[]` resource

| Member | Type | Meaning |
|---|---|---|
| `type` | string | Always `"journals"` |
| `id` | string | Identity, resolved in order: `oai:eprints2.undip.ac.id:<digits>` → the digits; otherwise a non-empty `oai_identifier` unchanged; otherwise a non-empty `url` |
| `attributes.title` | string | Paper title |
| `attributes.authors` | string | Authors, comma-separated as stored during ingestion |
| `attributes.abstract` | string | Abstract |
| `attributes.url` | string | Paper URL; may be `""` if metadata lacked one |
| `attributes.date` | string | Publication date as stored (free text, e.g. `2023-06-01`) |
| `meta.rank` | integer | Dense rank in the **whole filtered set**: `1..total`, no gaps, continuing across pages. **Citation numbers in `meta.summary` refer to this value.** |
| `meta.score` | number | Similarity, rounded to 6 decimals. Descending across the set. |
| `links.self` | string | Link to the single resource |

A row with no `oai_identifier` and no `url` has no identity; the response is a
`500` with code `missing_identity` (see [Errors](#errors)) rather than skipping
the row. Missing metadata otherwise never raises an error: absent attribute
fields are returned as `""`.

### Status matrix

| `meta.status` | `data` | `meta.summary` | `meta.summary_error` | `meta.best_score` | `meta.guidance` |
|---|---|---|---|---|---|
| `full` | ≥ 1 | summary text | `null` | `null` | `[]` |
| `list_only` | ≥ 1 | `null` | error reason | `null` | `[]` |
| `no_results` (nothing passed) | `[]` | `null` | `null` | best score | threshold + best score + generic hints |
| `no_results` (empty DB) | `[]` | `null` | `null` | `null` | "nothing indexed" hints |

`no_results` is a legitimate outcome, not a failure: the corpus has nothing above
the relevance bar the client asked for. Do not treat it as an error and do not
lower the threshold just to fill the list.

`list_only` is a graceful degradation, not an error: the search succeeded, the
summary did not.

### Example: `full`

```json
{
  "jsonapi": {"version": "1.1"},
  "links": {
    "self": "http://localhost:8000/api/v1/journals?filter[q]=faktor+risiko+stunting+balita&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "first": "http://localhost:8000/api/v1/journals?filter[q]=faktor+risiko+stunting+balita&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "last": "http://localhost:8000/api/v1/journals?filter[q]=faktor+risiko+stunting+balita&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "prev": null,
    "next": null
  },
  "meta": {
    "query": "faktor risiko stunting balita",
    "threshold": 0.6,
    "status": "full",
    "summary": "Stunting dipengaruhi oleh pengetahuan ibu dan asupan gizi [1]. Studi lain menyebut peran posyandu [2].",
    "summary_error": null,
    "best_score": null,
    "guidance": [],
    "page": {"size": 10, "number": 1, "total": 2}
  },
  "data": [
    {
      "type": "journals",
      "id": "12345",
      "attributes": {
        "title": "Analisis Faktor Risiko Stunting pada Balita di Kabupaten Semarang",
        "authors": "Rina Kusuma, Bambang Setiawan",
        "abstract": "Stunting masih menjadi masalah gizi utama di Indonesia. Penelitian ini menganalisis faktor risiko kejadian stunting pada balita usia 24-59 bulan.",
        "url": "https://eprints2.undip.ac.id/id/eprint/12345/",
        "date": "2023-06-01"
      },
      "meta": {"rank": 1, "score": 0.82},
      "links": {"self": "http://localhost:8000/api/v1/journals/12345"}
    },
    {
      "type": "journals",
      "id": "12346",
      "attributes": {
        "title": "Hubungan Tingkat Pengetahuan Ibu dengan Status Gizi Balita",
        "authors": "Dewi Lestari",
        "abstract": "Pengetahuan ibu berperan penting dalam pemenuhan gizi balita. Studi cross-sectional ini melibatkan 120 responden di Puskesmas Tembalang.",
        "url": "https://eprints2.undip.ac.id/id/eprint/12346/",
        "date": "2022-11-15"
      },
      "meta": {"rank": 2, "score": 0.69},
      "links": {"self": "http://localhost:8000/api/v1/journals/12346"}
    }
  ]
}
```

`[1]` and `[2]` refer to `meta.rank` 1 and 2. Only the top `SUMMARY_TOP_K = 5`
results are sent to the LLM, so valid citation numbers are always
`1..min(total, 5)`. Any `[n]` outside that range is stripped from the summary
before it is returned.

### Example: `list_only` (LLM failed)

```json
{
  "jsonapi": {"version": "1.1"},
  "links": {
    "self": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "first": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "last": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "prev": null,
    "next": null
  },
  "meta": {
    "query": "stunting",
    "threshold": 0.6,
    "status": "list_only",
    "summary": null,
    "summary_error": "Kuota atau batas permintaan LLM tercapai. Coba lagi sebentar lagi.",
    "best_score": null,
    "guidance": [],
    "page": {"size": 10, "number": 1, "total": 2}
  },
  "data": [
    {"type": "journals", "id": "12345", "attributes": {"title": "Analisis Faktor Risiko Stunting pada Balita di Kabupaten Semarang", "authors": "Rina Kusuma, Bambang Setiawan", "abstract": "Stunting masih menjadi masalah gizi utama di Indonesia. Penelitian ini menganalisis faktor risiko kejadian stunting pada balita usia 24-59 bulan.", "url": "https://eprints2.undip.ac.id/id/eprint/12345/", "date": "2023-06-01"}, "meta": {"rank": 1, "score": 0.82}, "links": {"self": "http://localhost:8000/api/v1/journals/12345"}},
    {"type": "journals", "id": "12346", "attributes": {"title": "Hubungan Tingkat Pengetahuan Ibu dengan Status Gizi Balita", "authors": "Dewi Lestari", "abstract": "Pengetahuan ibu berperan penting dalam pemenuhan gizi balita. Studi cross-sectional ini melibatkan 120 responden di Puskesmas Tembalang.", "url": "https://eprints2.undip.ac.id/id/eprint/12346/", "date": "2022-11-15"}, "meta": {"rank": 2, "score": 0.69}, "links": {"self": "http://localhost:8000/api/v1/journals/12346"}}
  ]
}
```

Possible `meta.summary_error` values (user-facing, Indonesian):

| Message | Cause |
|---|---|
| `Ringkasan AI belum dikonfigurasi.` | `GEMINI_API_KEY` or `GEMINI_MODEL` missing |
| `Kuota atau batas permintaan LLM tercapai. Coba lagi sebentar lagi.` | HTTP 429 |
| `Model LLM '<name>' tidak ditemukan. Periksa nilai GEMINI_MODEL.` | HTTP 404 — usually a retired/wrong model name |
| `Layanan LLM mengembalikan error (<code>). Coba lagi.` | Any other Gemini API error |
| `LLM tidak menghasilkan ringkasan. Coba lagi.` | Empty completion |
| `LLM tidak merespons tepat waktu. Coba lagi.` | Exceeded `LLM_TIMEOUT_SECONDS` (15 s) |
| `Ringkasan gagal dibuat. Coba lagi.` | Unexpected exception; details stay in the server log |

There is no automatic retry. The client decides whether to retry.

### Example: `no_results` (nothing above the threshold)

```json
{
  "jsonapi": {"version": "1.1"},
  "links": {
    "self": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "first": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "last": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "prev": null,
    "next": null
  },
  "meta": {
    "query": "stunting",
    "threshold": 0.6,
    "status": "no_results",
    "summary": null,
    "summary_error": null,
    "best_score": 0.4716,
    "guidance": [
      "Tidak ada jurnal yang mencapai ambang kemiripan 0.60.",
      "Kemiripan tertinggi yang ditemukan: 0.47.",
      "Coba kata kunci yang lebih spesifik.",
      "Perluas topik pencarian."
    ],
    "page": {"size": 10, "number": 1, "total": 0}
  },
  "data": []
}
```

`meta.best_score` lets a client explain the miss without a second request. The
guidance is diagnostic: it reports why the list is empty and how far the best
candidate was. It deliberately does not tell the user to lower the threshold,
because the threshold is the relevance guarantee — an empty answer is correct
when the corpus has nothing relevant.

### Example: `no_results` (empty collection)

```json
{
  "jsonapi": {"version": "1.1"},
  "links": {
    "self": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "first": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "last": "http://localhost:8000/api/v1/journals?filter[q]=stunting&filter[threshold]=0.6&page[size]=10&page[number]=1",
    "prev": null,
    "next": null
  },
  "meta": {
    "query": "stunting",
    "threshold": 0.6,
    "status": "no_results",
    "summary": null,
    "summary_error": null,
    "best_score": null,
    "guidance": [
      "Belum ada dokumen terindeks di basis data."
    ],
    "page": {"size": 10, "number": 1, "total": 0}
  },
  "data": []
}
```

### Errors

Errors use the JSON:API error document, also with
`Content-Type: application/vnd.api+json`. `data` and `errors` never coexist.

```json
{
  "jsonapi": {"version": "1.1"},
  "errors": [
    {
      "status": "422",
      "code": "invalid_query_parameter",
      "title": "Unprocessable Entity",
      "detail": "String should have at least 1 character",
      "source": {"pointer": "/filter/q"},
      "meta": {"request_id": "..."}
    }
  ]
}
```

| Status | `code` | Cause |
|---|---|---|
| `415` | `unsupported_media_type` | Request `Content-Type` is `application/vnd.api+json` but carries a parameter other than `ext` or `profile` |
| `406` | `not_acceptable` | No usable media type in `Accept` (`application/vnd.api+json`, `application/json`, `*/*` are all usable) |
| `422` | `invalid_query_parameter` | A query parameter failed validation (missing/blank `filter[q]`, threshold or page out of bounds) |
| `429` | `rate_limited` | Per client IP request budget (`RATE_LIMIT_PER_MINUTE`, default 60) exceeded; carries `Retry-After` header |
| `500` | `missing_identity` | A matching row had neither an `oai_identifier` nor a `url` to form an id |

`422` is returned before any embedding, search, or LLM call. `missing_identity`
is the only 500 raised by the route; other infrastructure faults (the ChromaDB
collection disappearing after startup) also return `500`. Missing metadata and
every LLM failure are handled and do **not** produce a 500.

`application/json`, `*/*` and an absent `Accept` are all accepted (`200`).

### Behaviour notes

- **Candidate pool.** The service always asks Chroma for `N_RESULTS = 100`
  nearest neighbours, then filters in Python by `score >= threshold`.
  Pagination walks only that filtered set, so `meta.page.total` and `links.last`
  never exceed the top 100.
- **Ordering.** Chroma returns ascending distance; the service preserves that
  order, so `data` is descending by `meta.score`. Ties keep Chroma's order.
- **LLM input.** Query text plus title and abstract of the top 5 results. The
  prompt instructs the model to answer only from those sources and to cite each
  claim as `[n]`.
- **Logging.** `X-Request-ID` is accepted from the caller or generated and
  always echoed in the response. The log lines are in
  [README.md](../README.md#observability).
- **Concurrency.** Endpoint is `async`; encoding and the Chroma query run in a
  threadpool, so a slow query does not block the event loop.

---

## `GET /health`

Liveness only; no database work, so it is safe to poll every 30 s (the Compose
healthcheck does). Always `200` while the process serves HTTP.

| Field | Type | Meaning |
|---|---|---|
| `status` | string | Always `"ok"` |
| `version` | string | Application version |
| `uptime_s` | number \| null | Seconds since startup |

```json
{ "status": "ok", "version": "0.3.0", "uptime_s": 142.7 }
```

---

## `GET /ready`

Readiness: can this process actually answer searches? Returns `200` when every
check passes and `503` with a `problems` list otherwise. The checks run against
the live collection, so this is the endpoint to load before a demo.

| Field | Type | Meaning |
|---|---|---|
| `status` | string | `"ok"` or `"not_ready"` |
| `documents` | integer | Number of vectors in the collection |
| `metric` | string \| null | `hnsw:space`; must be `"cosine"` |
| `model` | string | Current `EMBEDDING_MODEL` |
| `max_seq_length` | integer \| null | The window `encode()` truncates at |
| `max_position_embeddings` | integer \| null | The encoder's positional budget, from the model config |
| `embed_dtype` | string \| null | Configured `EMBED_DTYPE`, as written — may be `auto`, not a resolved name |
| `embed_max_seq_length` | integer \| null | Configured `EMBED_MAX_SEQ_LENGTH`; `0` keeps the model's own window |
| `collection_embed_dtype` | string \| null | Resolved weight dtype recorded when the collection was built, or `null` |
| `collection_embed_max_seq_length` | integer \| null | Token window recorded when the collection was built, or `null` |
| `version` | string | Application version |
| `uptime_s` | number \| null | Seconds since startup |
| `llm_configured` | boolean | Whether both Gemini env vars are set (does **not** validate the key or model name) |
| `last_ingest` | object \| null | The most recent entry of `data/temp/history.json` (append-only JSONL, one line per successful run), or `null` if no run is recorded |
| `oai_sync_failure` | object \| null | Latest malformed OAI record that blocked `--sync`; informational and does not fail readiness |
| `problems` | array | Human-readable reasons the service is not ready; empty when `ok` |

```json
{
  "status": "ok",
  "documents": 47993,
  "metric": "cosine",
  "model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
  "max_seq_length": 128,
  "max_position_embeddings": 512,
  "embed_dtype": "float16",
  "embed_max_seq_length": 128,
  "collection_embed_dtype": "float16",
  "collection_embed_max_seq_length": 128,
  "version": "0.3.0",
  "uptime_s": 142.7,
  "llm_configured": true,
  "last_ingest": {
    "status": "ok",
    "stage": "harvest",
    "records_harvested": 47993,
    "records_skipped": 3,
    "documents_indexed": null,
    "documents_added": null,
    "resume_from": { "records": 200, "scanned": 3811 }
  },
  "oai_sync_failure": null,
  "problems": []
}
```

`last_ingest.documents_added` is the number of rows that run inserted into the
collection, next to `documents_indexed`, which is the resulting collection size.
It is `null` for `harvest` and `query`, which insert none, so an incremental
append is distinguishable from a rebuild that lands on the same total.

`max_seq_length` and `max_position_embeddings` are informational only. Both are
`null` when the loaded model does not expose them, and neither affects the
status code.

The `503` cases, all reported in `problems`:

- `documents: 0` → ingestion never ran; every search will be `no_results`.
- `metric` not `"cosine"` → stored vectors were built with a different distance
  function; `score` is not a similarity and the 0.1–0.9 threshold is meaningless.
- collection model differs from `EMBEDDING_MODEL` → re-run `python -m ingestion --index`.
- collection was built with another weight dtype →
  `collection built embed_dtype '<recorded>' but EMBED_DTYPE resolves '<resolved>': re-run 'python -m ingestion --index'`
- collection was built with another token window →
  `collection built window <recorded> but EMBED_MAX_SEQ_LENGTH <configured>: re-run 'python -m ingestion --index'`

`embed_dtype`, `embed_max_seq_length`, `collection_embed_dtype` and
`collection_embed_max_seq_length` are informational. A collection built before
those keys existed reports `null` for the `collection_*` pair: unknown, not
wrong, so it is not a `503` reason on its own. The dtype check compares the
recorded resolved name against the configured value resolved the same way, so
`EMBED_DTYPE=auto` does not mismatch a collection it built.

A failed ingest does **not** by itself fail search readiness: `data/temp/history.json`
only ever gains an entry for a successful run, so `last_ingest` always describes
a corpus that exists. A malformed OAI record is reported in `oai_sync_failure`
and does not fail readiness; marker, logging and clear-on-success rules are in
[DATA.md](DATA.md#blocked-incremental-syncs).

`llm_configured: false` does not fail readiness: searches work, summaries never
appear. Use `GET /api/v1/journals` to prove the LLM actually responds.

---

## Admin authentication

All `/api/v1/admin/*` endpoints are gated by a session cookie. Public search
(`GET /api/v1/journals`), `/health`, and `/ready` stay open.

Credentials come from `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` in the
environment. The hash is a stdlib scrypt string `scrypt$<salt_hex>$<hash_hex>`;
generate it from `backend/` with `python -m service.admin.auth`. When either
variable is unset, every admin endpoint fails closed with `503`
(`admin_not_configured`) — there is no default username or password.

| Endpoint | Method | Auth | Response |
|---|---|---|---|
| `/api/v1/admin/login` | `POST` | credentials in body `{"username", "password"}` | `200 {"status": "ok", "username": "..."}` + `Set-Cookie: aisen_admin_session=...; HttpOnly; SameSite=Strict; Path=/` (`Secure` on HTTPS or when `ADMIN_COOKIE_SECURE` is truthy) |
| `/api/v1/admin/me` | `GET` | session cookie | `200 {"username": "..."}` |
| `/api/v1/admin/logout` | `POST` | session cookie | `200 {"status": "ok"}` + cookie cleared |

- Sessions live in process memory with an 8-hour TTL; restarting the API logs
  every admin out.
- Login is rate-limited to 8 attempts per minute per client IP (`429`,
  `Retry-After`), and failed logins emit `admin_login_failed`.
- State-changing admin requests (`POST`/`PUT`/`PATCH`/`DELETE`) check `Origin`
  when the header is present: the origin must match the request host or appear
  in `CORS_ALLOW_ORIGINS`, otherwise `403` (`origin_not_allowed`). This
  complements `SameSite=Strict`.
- Auth/CSRF errors use the same JSON:API error envelope (`401 unauthorized`,
  `403 origin_not_allowed`, `503 admin_not_configured`,
  `429 rate_limited`), and `401 invalid_credentials` on wrong login.
- Cookies require explicit origins in `CORS_ALLOW_ORIGINS` plus
  `allow_credentials`; wildcard `*` stays credential-free. For local dev, set
  `CORS_ALLOW_ORIGINS=http://localhost:5173` and call the API from the browser
  with `credentials: "include"`.
- **Behind a TLS-terminating reverse proxy**: `Secure` is also set from
  `X-Forwarded-Proto: https` (or `ADMIN_COOKIE_SECURE=1`). `X-Forwarded-Host`
  is deliberately not trusted by the `Origin` check, so list the public admin
  origin in `CORS_ALLOW_ORIGINS`. A malformed `ADMIN_PASSWORD_HASH` fails closed
  as `503 admin_not_configured`. Note that the login rate limit is per client IP
  as seen by uvicorn — if every request arrives from one proxy IP, all admins
  share that 8/min budget.

### Admin settings and guidance

All settings routes require the admin session cookie.

| Endpoint | Method | Response |
|---|---|---|
| `/api/v1/admin/catalog` | `GET` | `{"risk_levels", "settings": [...], "actions": [...]}` — the single source of UI guidance; each entry has `key`, `label`, `description` (fungsi), `effect` (akibat), `risk`, `risk_label`, `type`, `choices`, `min`, `max`, `secret`, `runtime`. Actions also carry `confirm_phrase`. |
| `/api/v1/admin/settings` | `GET` | `{"settings": {key: {"value"\|"configured", "source", "apply_mode"}}}` |
| `/api/v1/admin/settings` | `PUT` | `{"status": "ok", "key", "risk", "risk_label", "applied", "requires", "guidance", "message", "value"\|"configured"}` |
| `/api/v1/admin/status` | `GET` | `{"pending_restart": [...], "pending_rebuild": [...], "index_mismatch", "requires_restart", "requires_rebuild", "active_job"}` |
| `/api/v1/admin/jobs` | `GET` | `{"jobs": [{id, action, label, requested_by, created_at, started_at, finished_at, status, progress, error, command}, ...]}` — newest first, max 50 |
| `/api/v1/admin/jobs` | `POST` | `202 {"status": "queued", "job": {...}}`; body `{"action": "run_ingest"\|"rebuild_index"\|"delete_data", "confirm_token": "<action.confirm_phrase>"}` |
| `/api/v1/admin/jobs/{job_id}` | `GET` | one job record, or `404 job_not_found` |
| `/api/v1/admin/audit` | `GET` | `{"events": [...]}` — newest first; query `limit` (1–500, default 100), `action`, `actor` |

- Risk levels and apply modes: `safe_live` → **Aman langsung**; `restart_required` → **Butuh restart**; `rebuild_index` → **Butuh rebuild index**; `destructive` → **Berat / merusak** (jobs only, never a `PUT /settings`).
- Secrets (`GEMINI_API_KEY`, `ALERT_WEBHOOK_URL`) are **never** returned: `/settings` reports only `configured: true/false` and omits `value`. Setting or clearing them happens through `PUT` with the secret in the request body, which is never logged.
- `source` is `override`, `env`, or `default`; `override` values live in git-ignored `data/admin/overrides.json` (inside the shared `../data` mount, `0600` on POSIX because secrets are stored there in plaintext for restart bootstrap), with `.env` as the baseline.
- `PUT /settings` accepts `{"key": "...", "value": ...}` for every catalog setting except destructive actions:
  - `safe_live` → `applied: true`, `requires: null`, effective on the next request.
  - `restart_required` → `applied: false`, `requires: "restart"`, saved override takes effect when the API restarts (applied to `os.environ` by `service/admin/bootstrap.py` before `common.config` is imported).
  - `rebuild_index` → `applied: false`, `requires: "rebuild_index"`, saved override takes effect on restart and requires a full index rebuild to align stored vectors.
  - `{"key": "...", "reset": true}` removes an override so the value falls back to `.env` / default (for restart/rebuild keys, restart is still needed for the running process).
- `GET /status` lists pending restart/rebuild override keys, compares effective configured embedding model, dtype, and window with collection metadata (`index_mismatch`; absent or unreadable metadata means unknown, not wrong), and reports `active_job` (the queued/running job, or `null`). It reflects effective (override-layered) settings right away, while `pending_restart` / `pending_rebuild` tell the UI that the running process still needs a restart or index rebuild.
- Restart/rebuild overrides are preflighted with `Settings.from_env(candidate_env)` before saving, so a bad `TZ` or conflicting combination cannot lock out the next API start (`422 restart_preflight_failed`).
- Destructive actions are enqueued through `POST /jobs` with the exact `confirm_phrase` from `/catalog` (`JALANKAN INGEST`, `REBUILD INDEX`, `HAPUS DATA`); a wrong or missing token returns `422 confirmation_required`, an unknown action returns `404 unknown_action`. Only one heavy job may exist at a time: a second request returns `409 job_in_progress` with the active job id and `.ingest.lock` holder when present. Queue state mutations (`enqueue`/`claim_next`/`recover_stale_jobs`/`update_job`) are serialized with a POSIX `flock` on `data/admin/jobs/.queue.lock` (plus an in-process thread lock) so API and `admin-worker` processes sharing `../data` cannot double-enqueue or double-claim; run exactly one `admin-worker` replica. The `admin-worker` Compose service (built with `INGEST=1`) claims queued jobs and runs them under `ingestion.support.locking.ingest_lock()`, the same single-writer guard as the CLI; `run_ingest` maps to `python -m ingestion --all`, `rebuild_index` to `python -m ingestion --index --fresh`, and `delete_data` removes `CHROMA_DB_PATH` and resumable `TEMP_DIR` contents while preserving `.ingest.lock`. Job records live in git-ignored `data/admin/jobs/`. `lock_holder()` verifies the `pid` in `.ingest.lock` is alive before reporting it in a 409, and on worker startup `recover_stale_jobs()` marks abandoned `running` jobs (dead `worker_pid`) as `failed` so the queue cannot hang after a worker crash; the lock file itself is never deleted.
- Invalid values (type, bounds, choices, or cross-field rules like `THRESHOLD_DEFAULT` between min/max and `SUMMARY_TOP_K <= SEARCH_N_RESULTS`) return `422` without writing anything. Unknown keys return `404 unknown_setting`.
- `SUMMARY_ENABLED=0` disables Gemini calls and returns `list_only` with `summary_error: "Ringkasan AI dinonaktifkan oleh admin."`.
- Every accepted change emits a structured `admin_setting_changed` log event with actor, key, before/after (secrets redacted), and `request_id`.
- `GET /audit` reads the append-only `data/admin/audit.jsonl` written by both the API and `admin-worker` (one JSON object per line: `timestamp`, `actor`, `action`, `key`, `before`, `after`, `outcome`, `request_id`, `job_id`, `detail`). It records `login` (success and failure), `logout`, `setting_changed` (accepted and rejected), `job_enqueued` (accepted and rejected), `job_started`, and `job_finished`. Known secret values (`GEMINI_API_KEY`, `ALERT_WEBHOOK_URL`, `ADMIN_PASSWORD_HASH`) and secret-shaped fields (`password`, `confirm_token`, `api_key`, `authorization`, `cookie`, ...) are replaced with `"<redacted>"` before the line is written, so neither the file nor the API response can expose credentials; redaction is deliberately conservative (known secrets + secret-shaped keys + obvious `Bearer`/`token=`/URL-userinfo patterns, and capped detail length), so arbitrary credentials echoed inside third-party/CLI error strings are not guaranteed to be recognised. Appends/rotation are serialised across API and worker processes with `flock` on a dedicated lock file on POSIX (`0600` file mode). `ADMIN_AUDIT_MAX_BYTES` (default 10485760) and `ADMIN_AUDIT_MAX_FILES` (default 5) cap growth by rotating `audit.jsonl` to numbered backups.

---

## Errors

An unexpected server error returns `500` with the JSON:API error envelope,
carrying the request id, so a user can quote one string that matches the logs:

```json
{
  "jsonapi": {"version": "1.1"},
  "errors": [
    {
      "status": "500",
      "code": "internal_error",
      "title": "Internal Server Error",
      "detail": "Terjadi kesalahan internal. Coba lagi.",
      "meta": {"request_id": "9f2c…"}
    }
  ]
}
```

The same value is in the `X-Request-ID` response header.

---

## CORS

No allowed origins by default (`CORS_ALLOW_ORIGINS` unset or empty), all methods,
all headers, credentials disabled. No `access-control-allow-origin` header is
sent until an origin is configured.

Without an explicit origin the API sets no cookies, and the frontend runs on the
same origin behind the nginx proxy. For a cross-origin client (the Vite dev
server, or a deployed frontend on another host), set `CORS_ALLOW_ORIGINS` to the
real frontend origin(s), comma-separated, e.g.
`CORS_ALLOW_ORIGINS=https://aisen.example.com`. With explicit origins,
`allow_credentials` is enabled so the admin session cookie can cross origins;
`CORS_ALLOW_ORIGINS=*` stays credential-free and therefore cannot be used by the
admin dashboard.

Every response also carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Content-Security-Policy` header (`service/middleware.py`). docs paths `/docs`, `/redoc`, and `/openapi.json` receive relaxed CSP so Swagger UI and ReDoc can load CDN assets.

---

## Limits and timing

| Limit | Value | Source |
|---|---|---|
| Candidates fetched per query | 100 | `SEARCH_N_RESULTS` |
| `meta.page.total` cap | 100 | `SEARCH_N_RESULTS` |
| `page[size]` range | 1 - 100, default 10 | `JournalParams` |
| Results sent to the LLM | 5 | `SUMMARY_TOP_K` |
| LLM wait before fallback | 15 s | `LLM_TIMEOUT_SECONDS` |
| `filter[q]` minimum length | 1–512 characters after trim | `JournalParams` |
| `filter[threshold]` range | 0.1 - 0.9, default 0.60 | `THRESHOLD_MIN/MAX/DEFAULT` |
| Requests per minute per IP | 60 | `RATE_LIMIT_PER_MINUTE` |
| LLM summary calls per minute per IP | 10 | `RATE_LIMIT_LLM_PER_MINUTE` |
| Cold start (first boot) | minutes | embedding-model download |
| Warm start | seconds | model + DB load |
| Typical search latency | dominated by the LLM; retrieval is tens of ms | — |

---

## Contract changelog

Useful for frontend clients written against an earlier build.

| Change | Before | After |
|---|---|---|
| Search endpoint | a `POST` search with a JSON body | `GET /api/v1/journals` with `filter[q]` / `filter[threshold]` / `page[size]` / `page[number]` |
| Search response | flat `{query, threshold, count, results, status, summary, …}` | JSON:API 1.1 document `{jsonapi, links, meta, data}` |
| Search response media type | `application/json` | `application/vnd.api+json` |
| Search errors | FastAPI `{"detail": [...]}` | JSON:API `{"jsonapi", "errors": [...]}`; `415`/`406` for media types |
| Pagination | none | `page[size]` (1-100, default 10), `page[number]`, `links` |
| Result keys | flat `rank`, `score`, `title`, … | `type`/`id`/`attributes`/`meta`/`links`; rank and score under `meta` |
| Score semantics | `skor` = distance, lower = better | `skor` = similarity, higher = better |
| AI summary | none | optional, `status` reflects whether it was produced |
| Summary prompt | terse; no length or structure limit | capped at 3 paragraphs / 180 words, forbids invented facts and repeated titles |
| Citations | `[1, 2, 3]` left as-is | split into `[1] [2] [3]`; invalid numbers removed |
| `/health` | `{status, documents}` | `{status, version, uptime_s}`; the data facts moved to `/ready` |
| Readiness | — | `/ready` returns `503` with `problems` when the index is empty, non-cosine, or built with a mismatched model |
| Ingestion failures | recorded as a failed last run, which failed readiness | `INGEST FAILED` log line only; `history.json` gains an entry only for successful runs |
| Admin endpoints | — | `/api/v1/admin/login`, `/me`, `/logout` with HttpOnly session cookie, gated by `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` |
| Admin settings | — | `GET /catalog`, `GET /settings`, `PUT /settings` with data-driven risk guidance and live `safe_live` overrides |
| AI summary switch | always attempted when Gemini is configured | `SUMMARY_ENABLED` (default `1`) toggles summaries live from the admin dashboard |
| Metadata handling | direct indexing, `KeyError` possible | missing fields become `""` |
| LLM timeout | 20 s → 8 s | 15 s (measured: real calls run 1–7 s with a tail past 8 s) |
| Default threshold | `0.5` (a guess) | `0.53`, then `0.60` once measured on the full 47,993-record corpus (noise ≤ 0.559, relevant phrases ≥ 0.74) |
| `no_results` guidance | "Kemiripan tertinggi …; turunkan threshold di bawah nilai itu." | reports the threshold and best score, no instruction to lower it — an empty result is valid |
| Ingestion | notebook run by hand | `python -m ingestion --all` (same harvest, JSON, and Chroma build), resumable per stage |

See [OPERATIONS.md](OPERATIONS.md) for the operational checklist and [DATA.md](DATA.md) for
how the collection must be built for these scores to mean anything.
