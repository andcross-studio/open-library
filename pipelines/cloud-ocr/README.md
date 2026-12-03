# Multi-Script Cloud GPU OCR Toolkit (`pipelines/cloud-ocr/`)

Resumable, checkpointed, multi-script Google Colab GPU OCR pipeline for **strictly dual-jurisdiction Worldwide Public-Domain scans** across **Syriac**, **Latin**, and **Polytonic Greek**, using **100% commercial-clean (Apache-2.0 / CC-BY-4.0)** OCR engines and weights.

- **Master verified scan queue & model registry:** [`manifest.json`](manifest.json) (60 verified Worldwide-PD volumes across 3 priority queues: 12 Syriac, 28 Latin, 20 Polytonic Greek)
- **Unified Colab GPU worker:** [`colab_worker.py`](colab_worker.py)
- **Local 2-GPU orchestrator & leak-proof teardown coordinator:** [`colab_orchestrator.py`](colab_orchestrator.py)
- **Standalone Mosul Peshitta GPU script (byte-compatible with `ocr_mosul.py`):** [`../syriac-peshitta/colab_mosul_gpu.py`](../syriac-peshitta/colab_mosul_gpu.py)
- **Offline unit tests:** [`test_cloud_ocr.py`](test_cloud_ocr.py)

---

## 1. Prerequisites & Headless Linux OAuth Setup

Never commit OAuth credentials, keyring files, PDFs, model binaries, or `.tar.gz` archives into git.

### Install `google-colab-cli` with plaintext keyring support (for headless Linux)

```bash
uv tool install --with keyrings.alt google-colab-cli
```

Verify the binary is available (`~/.local/bin/colab` or `PATH`):

```bash
colab version
```

### One-time OAuth2 Login on Headless Linux

Headless Linux servers lack a desktop Secret Service daemon (`gnome-keyring` / `kwallet`), so pass `PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring` to store the OAuth token locally in `~/.local/share/python_keyring/keyring_pass.cfg` (ensure the parent directory is `chmod 700` and the file is `chmod 600` — **never commit it**):

```bash
mkdir -p ~/.local/share/python_keyring && chmod 700 ~/.local/share/python_keyring
PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring \
  colab --auth=oauth2 usage
```

Follow the printed Google OAuth URL in any browser, paste back the authorization code, and confirm your compute-unit balance prints cleanly.

### Set Local Content Storage Directory

Point `OPEN_LIBRARY_CONTENT_DIR` at your local non-git content storage root (outside the repository checkout):

```bash
export OPEN_LIBRARY_CONTENT_DIR="/path/to/open-library-content"
```

Downloaded `.tar.gz` checkpoints are extracted atomically into:

```text
$OPEN_LIBRARY_CONTENT_DIR/sources/cloud-ocr/<book_id>/pages/pNNNN.json
```

---

## 2. Empirical Throughput, Cost Math & GPU Fallback Ladder

Measured live on Google Colab T4 GPUs with Kraken 7.2 (`batch_size=32`, 4-thread `pdftoppm` prefetching) on the 300 ppi two-column Mosul Peshitta:

| Metric | Measured / Configured Value |
|---|---|
| **T4 burn rate** | **1.32 CU / hr** per T4 GPU VM |
| **Steady-state OCR throughput (T4)** | **~14 s / page** (~257 pages / hr per T4) |
| **Effective page yield** | **~190 pages per 1 CU** (2,740+ CU ≈ **500,000+ pages**) |
| **Concurrent GPU VM cap** | **2 GPU VMs max** (Colab Pro/Pro+ concurrent limit) |
| **Auto-fallback GPU probe order** | `L4` → `A100` → `T4 --high-mem` → `T4` |
| **Auto multi-worker VRAM scaling** | `T4` (15 GB): 1 worker (`batch=32`) · `L4` (24 GB): 2 workers (`batch=48`) · `A100` (40 GB): 3 workers (`batch=64`) · `A100/H100` (80 GB): 4 workers |

### Critical Live Colab Fix: `safetensors>=0.8.0`

Google Colab's default VM image ships an older `safetensors` wheel that fails when loading Kraken 7.2 `.safetensors` models (`mosul_east_syriac.safetensors`, `CLLG - 3.safetensors`). Always upgrade `safetensors` alongside `kraken` during VM bootstrap (handled automatically by `colab_worker.py --bootstrap`):

```bash
apt-get -qq update && apt-get -qq install -y poppler-utils tesseract-ocr
pip install -q -U "safetensors>=0.8.0" "kraken>=7.2.0"
```

---

## 3. Commercial-Clean Engine Profiles & Strict PD Policy

Every scan in `manifest.json` satisfies **dual-jurisdiction Worldwide Public Domain**:
- Published `<= 1930` (US Public Domain)
- Author / editor death year `<= 1955` (EU/UK life+70 Public Domain)
- `license == "Public Domain"` and verified non-restricted HTTP 200 on Internet Archive or Bavarian State Library MDZ

Every OCR engine and weight file is **unconditionally commercial-clean (`Apache-2.0` or `CC-BY-4.0`)**:

| Engine Profile | Primary GPU Model | License | Hybrid / Fallback (`tessdata_best`, Apache-2.0) | Target Queue |
|---|---|---|---|---|
| `kraken-syriac` | `mosul_east_syriac.safetensors` (`10.5281/zenodo.24615674`) | **Apache-2.0** | `syr+eng+grc` (auto-enabled on `bilingual_lexicon` like Jennings 1926) | Queue 1 — Syriac (12 vols) |
| `latin-print` | `catmus-print-fondue-large.mlmodel` (`10.5281/zenodo.10592716`) | **CC-BY-4.0** | `lat+eng` | Queue 2 — Latin Flagships (28 vols) |
| `polytonic-greek` | `cllg_polytonic_greek_v3.safetensors` (`10.5281/zenodo.23999544`) | **CC-BY-4.0** | `grc+lat+eng` | Queue 3 — Polytonic Greek Flagships (20 vols) |

**Explicitly excluded sources & weights:**
- `corpusthomisticum.org` (copyrighted — use Editio Leonina 1888–1906 & Vivès 1871–1880 scans in Queue 2 instead)
- SEDRA / ETCBC / CAL (CC BY-NC / proprietary)
- Surya OCR default model weights (Modified OpenRAIL-M with a $5M revenue/funding commercial cap — excluded from default commercial-clean profiles)
- Post-1930 copyrighted critical editions (e.g., Thomson 1956 Hus, Meyendorff 1959 Palamas)

---

## 4. Operator Runbook (Copy-Paste Commands)

### A. Validate Manifest, Inspect Queues, & Dry-Run (100% Offline, Safe)

```bash
# 1. Run offline unit tests
python3 -I -m unittest discover -s pipelines/cloud-ocr -p 'test_*.py' -v

# 2. Validate strict PD & commercial-clean model rules in manifest.json
python3 -I pipelines/cloud-ocr/colab_orchestrator.py validate

# 3. List queues and estimated Compute Unit (CU) cost
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue syriac
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue latin
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue greek

# 4. Check local checkpoint completeness (offline)
python3 -I pipelines/cloud-ocr/colab_orchestrator.py status --queue syriac

# 5. Preview 2-GPU sharding plan without touching Colab
python3 -I pipelines/cloud-ocr/colab_orchestrator.py run \
  --work-id isaac-nineveh-bedjan-1909 \
  --max-vms 2 \
  --dry-run
```

### B. Run a Book or Priority Queue on Colab GPUs

The orchestrator automatically checks `colab sessions`, respects the 2-VM cap (never touching pre-existing sessions), probes `L4` → `A100` → `T4 --high-mem` → `T4`, shards missing pages across available GPUs, downloads & extracts `.tar.gz` checkpoints into `$OPEN_LIBRARY_CONTENT_DIR/sources/cloud-ocr/<book_id>/pages/`, verifies 100% page completeness, and stops all owned VMs inside a `finally:` block:

```bash
# Run a single work across up to 2 Colab GPUs (resumes automatically if interrupted)
python3 -I pipelines/cloud-ocr/colab_orchestrator.py run \
  --work-id isaac-nineveh-bedjan-1909 \
  --max-vms 2

# Re-OCR Jennings (1926) Syriac Lexicon with Kraken Syriac + Tesseract eng+grc+syr hybrid
python3 -I pipelines/cloud-ocr/colab_orchestrator.py run \
  --work-id jennings-syriac-lexicon-1926 \
  --tesseract-hybrid \
  --max-vms 2

# Run an entire priority queue sequentially (each book sharded across up to 2 GPUs)
python3 -I pipelines/cloud-ocr/colab_orchestrator.py run \
  --queue greek \
  --max-vms 2
```

### C. Running Standalone Mosul Peshitta GPU Script Directly

For direct manual runs of `pipelines/syriac-peshitta/colab_mosul_gpu.py` (producing byte-for-byte `ocr_mosul.py`-compatible checkpoints):

```bash
export PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring

# 1. Check active sessions first (never exceed 2 concurrent GPU VMs)
colab --auth=oauth2 sessions

# 2. Provision a GPU VM (try L4 first, fallback to T4 --high-mem or T4)
colab --auth=oauth2 new -s mosul-vol2 --gpu L4 || \
  colab --auth=oauth2 new -s mosul-vol2 --gpu T4 --high-mem || \
  colab --auth=oauth2 new -s mosul-vol2 --gpu T4

# 3. Upload script & bootstrap with the required safetensors>=0.8.0 fix
colab --auth=oauth2 upload -s mosul-vol2 pipelines/syriac-peshitta/colab_mosul_gpu.py /content/colab_mosul_gpu.py
colab --auth=oauth2 exec -s mosul-vol2 --timeout 0 -f <(cat <<'EOF'
import subprocess
subprocess.run(["bash", "-lc", "apt-get -qq update && apt-get -qq install -y poppler-utils"], check=True)
subprocess.run(["python3", "-m", "pip", "install", "-q", "-U", "safetensors>=0.8.0", "kraken>=7.2.0"], check=True)
subprocess.run(["python3", "/content/colab_mosul_gpu.py", "--volume", "vol2", "--start-page", "13", "--end-page", "691"], check=True)
EOF
)
```

### D. Monitoring Live Page Counts, Pulling Checkpoints, & Tearing Down VMs

```bash
export PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring

# Check active Colab sessions & compute-unit balance
colab --auth=oauth2 sessions
colab --auth=oauth2 usage

# Count completed per-page JSON checkpoints on a live VM
colab --auth=oauth2 ls -s mosul-vol2 /content/mosul-ocr/out/mosul-vol2-ot/pages | wc -l

# Download the packed checkpoint tarball into local content storage
mkdir -p "$OPEN_LIBRARY_CONTENT_DIR/sources/syriac-peshitta/mosul-vol2-ot/pages"
colab --auth=oauth2 download -s mosul-vol2 \
  /content/mosul-vol2-ot_p13_691.tar.gz \
  "$OPEN_LIBRARY_CONTENT_DIR/sources/syriac-peshitta/mosul-vol2-ot_p13_691.tar.gz"

tar -xzf "$OPEN_LIBRARY_CONTENT_DIR/sources/syriac-peshitta/mosul-vol2-ot_p13_691.tar.gz" \
  -C "$OPEN_LIBRARY_CONTENT_DIR/sources/syriac-peshitta/mosul-vol2-ot/pages"

# ALWAYS stop the VM immediately after downloading so zero compute units are leaked!
colab --auth=oauth2 stop -s mosul-vol2
colab --auth=oauth2 sessions
```
