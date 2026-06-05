# RAG API with Guardrails — Development Notes

## Overview

Combined two existing scripts (`rag.py` and `guard.py`) into a unified, production-ready Flask API that performs Retrieval-Augmented Generation (RAG) with PII protection and banned keyword filtering.

---

## Files Reviewed

### `rag.py`
Azure AI Search + OpenAI RAG pipeline:
- Creates a Blob Storage data source in Azure AI Search
- Creates a vector search index (HNSW algorithm, 3072 dimensions for `text-embedding-3-large`)
- Creates an indexer to crawl PDF files from Blob Storage
- Generates embeddings via Azure OpenAI and performs hybrid vector search
- Calls GPT-4 with retrieved document context to produce a cited answer

### `guard.py`
Flask API for PII protection and input/output moderation:
- PII regex patterns: credit cards, IBAN, SWIFT/BIC, IFSC, PAN, Aadhaar, SSN, passport, routing numbers, email, phone, customer ID, account number, DOB, CVV, PIN, IP address
- Banned keyword list covering violence, terrorism, drugs, cybercrime, financial crime, self-harm, hate speech
- `input_guardrail()` — rejects prompts containing banned keywords
- `mask_pii()` — replaces PII with placeholders (e.g., `<<EMAIL_1>>`)
- `unmask_pii()` — restores original PII values in the LLM response
- `output_moderation()` — redacts leaked passwords, API keys, secrets, bearer tokens from LLM output

---

## Bugs Fixed in `rag.py`

| Line | Bug | Fix |
|------|-----|-----|
| 25 | `indexer_nam e= "..."` — space in variable name (syntax error) | `indexer_name = "..."` |
| 236 | Stray `z` on its own line inside a multi-line system prompt string | Removed the `z` line |

---

## Code Removed from `rag.py`

- `main()` function and the `if __name__ == "__main__":` block were removed. The logic was migrated into `app.py` as Flask endpoint handlers so `rag.py` is now a clean, importable utility module.

---

## New File: `app.py`

Unified Flask API that imports and orchestrates both `rag.py` and `guard.py`.

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/setup/datasource` | Create Azure Blob data source |
| `POST` | `/api/setup/index` | Create vector search index |
| `POST` | `/api/setup/indexer` | Create indexer |
| `POST` | `/api/setup/run-indexer` | Run the indexer to populate the index |
| `POST` | `/api/query` | Protected RAG query endpoint |
| `GET`  | `/api/health` | Service health check |

### `/api/query` — Guardrail Flow

```
User Prompt
    │
    ▼
[1] input_guardrail()       ← banned keyword check → 400 if blocked
    │
    ▼
[2] mask_pii()              ← replace PII with <<TYPE_N>> placeholders
    │
    ▼
[3] vector_search()         ← embed sanitized prompt → hybrid search in Azure AI Search
    │
    ▼
[4] Build context           ← number retrieved chunks [1], [2], ... [N]
    │
    ▼
[5] Azure OpenAI GPT-4      ← system prompt + context + sanitized question
    │
    ▼
[6] output_moderation()     ← redact leaked secrets from LLM output
    │
    ▼
[7] unmask_pii()            ← restore original PII values in the answer
    │
    ▼
[8] Filter cited sources    ← only return sources referenced as [N] in answer
    │
    ▼
JSON Response: { answer, sources, sanitized_prompt }
```

### Request/Response Example

**Request:**
```json
POST /api/query
{
  "prompt": "What is the notice period for leave less than a week?"
}
```

**Response:**
```json
{
  "answer": "According to the leave policy...",
  "sources": ["leave_policy_2024.pdf"],
  "sanitized_prompt": "What is the notice period for leave less than a week?"
}
```

**Blocked keyword response (HTTP 400):**
```json
{
  "error": "Prompt rejected: contains banned or unsafe content."
}
```

---

## New File: `requirements.txt`

```
flask>=3.1.0
flask-cors>=5.0.0
azure-search-documents>=11.6.0
azure-core>=1.34.0
openai>=1.82.0
gunicorn>=23.0.0
```

### Packages Installed (resolved versions)

| Package | Installed Version |
|---------|-------------------|
| flask | 3.1.3 |
| flask-cors | 6.0.2 |
| azure-search-documents | 12.0.0 |
| azure-core | 1.41.0 |
| openai | 2.40.0 |
| gunicorn | 26.0.0 |

All imports verified compatible with `azure-search-documents` 12.0.0.

---

## How to Run

### Development
```bash
python app.py
# Server starts at http://localhost:5000
```

### Production (Azure App Service / Linux)
```bash
gunicorn --bind=0.0.0.0:5000 --timeout 600 app:app
```

---

## Configuration (placeholders to replace)

In `rag.py`:
```python
search_service_endpoint = "https://[YOUR-AZURE_AI_SEARCH_SERVICE].search.windows.net"
search_admin_key        = "[AI-SERVICE-ADMIN-KEY]"
blob_connection_string  = "[YOUR-BLOB-CONNECTION-STRING]"
```

In `rag.py` (OpenAI):
```python
openai.api_base = "https://[AZURE-OPEN-AI-SERVICE].openai.azure.com/"
openai.api_key  = "[AZURE-OPEN-AI-KEY]"
```

In `guard.py`:
```python
AZURE_OPENAI_ENDPOINT = "https://azureopenaimsit.openai.azure.com/"
AZURE_OPENAI_API_KEY  = ""   # set in App Service Application Settings
```

---

## File Summary

```
pyragguarg/
├── rag.py          — Azure AI Search + OpenAI RAG utilities (bugs fixed, main() removed)
├── guard.py        — PII masking, keyword guardrails, output moderation (unchanged)
├── app.py          — Unified Flask API (new)
├── requirements.txt — Python dependencies (new)
└── notes.md        — This file (new)
```
