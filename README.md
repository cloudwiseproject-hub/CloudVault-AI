# CloudVault AI

A local file vault with resumable uploads, encrypted storage, version history and a document assistant that cites its sources. Run the demo on Python 3.12 without an API key.

## Try it in five minutes

Clone the repository and enter its folder.

```sh
git clone https://github.com/cloudwiseproject-hub/CloudVault-AI.git
cd CloudVault-AI
```

**Windows** — run `Start.cmd` with Python 3.12 installed. The launcher creates a virtual environment and installs dependencies on first use.

**Linux or macOS**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [localhost on port 5050](http://127.0.0.1:5050), create a demo account and upload [Practice.txt](Practice.txt). Wait for indexing, then choose **Ask CloudVault**.

1. Ask “What should I study in week 3?” and open the citation to check the graph traversal assignment.
2. Ask “What about week 4?” to see the dynamic programming entry.
3. Upload a changed copy using the same filename. Compare the two versions and check which one the assistant cites.
4. Create a short-lived link, test it in a private window, revoke it and retry. Default links work on this computer only.

## Architecture

```mermaid
flowchart TD
    B[Browser] --> W[Waitress and Flask]
    W --> S[(SQLite WAL)]
    W --> C[SHA-256 chunk store]
    C --> R[Two AES-GCM copies on one host]
    S --> I[Background indexer]
    I --> C
    I --> X[Text and document extraction]
    X --> M[TF-IDF and Naive Bayes]
    M --> S
    W --> Q[Owner-scoped retrieval]
    Q --> S
    Q --> B
    B -->|User reviews and selects passages| G[Gemini adapter]
    G -->|Recheck ownership and version| S
    G -->|Optional HTTPS request| A[Google Gemini]
    T[Optional tunnel] --> D[Download-only gateway]
    D --> W
```

### Design decisions

| Problem | Implementation | Tradeoff |
| --- | --- | --- |
| Interrupted transfers | Browser hashes 1 MiB chunks and resumes a job after file reselection | 512 MiB file limit |
| Concurrent writes | Unique job and part keys, idempotent commits, ordered version IDs | SQLite serializes writes |
| Duplicate data and corruption | SHA-256 deduplication, rendezvous placement, authenticated read repair | Both replicas share one machine |
| Slow document parsing | SQLite-backed queue and bounded child-process extraction | Only excerpts are indexed |
| Document questions | Local TF-IDF retrieval, schedule rules and expandable quotes | Two concurrent chat workers and limited context |
| Optional generation | User reviews excerpts, server checks current access, Gemini drafts a cited answer | Citations require human verification |

## Document intelligence

The indexer supports PDF text, DOCX paragraphs, XLSX cells and selected plain-text formats. It indexes up to 24,000 characters per supported file. OCR is outside the current scope. File labels use a small illustrative training set and extension rules. Search combines substring matching and latent semantic analysis. Chat searches the latest indexed versions of up to 40 active files and 5,000 passages. Selecting one file narrows the scope.

**Optional Gemini** — select Review for Gemini after a local answer. Check the question and sources, remove unwanted excerpts and enter a Google AI Studio key for that request. Google receives selected text and the question when you confirm. Charges and data terms depend on your project. The application does not persist the key. Keep API keys out of Git and screenshots.

**Optional Ollama** — local embedding and generation controls expect all-minilm and qwen2.5:1.5b on a trusted local Ollama service. The default demo requires neither.

## Verification

From the activated environment run `python -m unittest test_chat test_cloud`. Tests cover owner isolation, deleted and superseded versions, citation checks, overload handling and cloud request review. External model calls are simulated.

For integration tests, stop the demo and use a fresh disposable vault. In **both** terminals activate the same Python environment and set `export VAULT="$PWD/test-data"` on Linux/macOS or `$env:VAULT="$PWD\test-data"` in PowerShell. Start `python app.py` in one and run `python verify.py`, then `python load_test.py` in the other. The recovery test deliberately damages a test replica. Never use your personal vault. Close both terminals after testing.

| Local development run on Linux, Python 3.12 | Result |
| --- | --- |
| Automated tests | 11 passed |
| 24 concurrent 64 KiB upload, commit and download cycles across 8 accounts | 0 failed, median 112 ms, max 220 ms |
| 1,000 asynchronous list requests, one session and one file | 0 failed, p95 907 ms |

These are single-machine smoke tests. They do not establish capacity for 1,000 simultaneous users or AI requests.

## Security boundaries

Use trusted test files. This is a single-host prototype. The default vault contains a local encryption key, metadata and ciphertext. Keep the whole directory private and back it up separately. File metadata is readable locally. Trash retains data. Replication cannot protect against loss of the host. There is no malware scanner or production security audit.

Account security includes password hashing, optional authenticator codes, signed sessions and login throttling. Keep your authenticator setup key safe because there is no email recovery. To enable aggregate metrics, set VAULT_ADMIN to an existing trusted username before startup.

For temporary sharing, install cloudflared, stop the local server and run `python internet.py`. Only the download listener on port 5052 should be forwarded. Never expose the dashboard, model service or vault directory. Cloudflare handles traffic in transit. Use sample data and stop the tunnel when finished.
