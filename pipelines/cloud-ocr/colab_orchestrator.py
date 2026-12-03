#!/usr/bin/env python3
"""Local coordinator for multi-script Google Colab GPU OCR (`pipelines/cloud-ocr/`).

Wraps the official `google-colab-cli` (`colab --auth=oauth2` with
`PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring`) to:
  1. Validate the strict Dual-Jurisdiction Worldwide-PD scan manifest (`manifest.json`).
  2. Discover existing active Colab sessions (`colab sessions`) and strictly enforce
     Colab's 2-concurrent-GPU-VM cap without EVER touching or stopping pre-existing
     sessions owned by other runs (e.g. `mosul-v2`, `mosul-v2b`).
  3. Auto-probe the best available GPU tier in order:
     `L4` -> `A100` -> `T4 --high-mem` -> `T4`.
  4. Shard remaining (uncheckpointed) pages across 1 or 2 Colab GPUs automatically,
     bootstrap `safetensors>=0.8.0` + `kraken>=7.2.0`, stream progress live, download
     `.tar.gz` checkpoint bundles into `$OPEN_LIBRARY_CONTENT_DIR/sources/cloud-ocr/<book_id>/pages/`,
     and verify 100% page completeness.
  5. Guarantee zero leaked compute units by stopping EVERY session created by this run
     in a `finally:` block (and on SIGINT/SIGTERM).

Usage:
    python3 -I pipelines/cloud-ocr/colab_orchestrator.py validate
    python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue syriac
    python3 -I pipelines/cloud-ocr/colab_orchestrator.py run --work-id isaac-nineveh-bedjan-1909 --dry-run
    python3 -I pipelines/cloud-ocr/colab_orchestrator.py run --work-id isaac-nineveh-bedjan-1909 --max-vms 2
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import colab_worker as cw  # noqa: E402

DEFAULT_MANIFEST = HERE / "manifest.json"
DEFAULT_MAX_VMS = 2
PAGES_PER_CU_ESTIMATE = 190.0  # Measured live on Colab T4 (~14s/page at 1.32 CU/hr)

VALID_AGE_IDS = frozenset(
    {
        "pre-nicaea",
        "post-nicaea",
        "dark-ages",
        "reformation",
        "awakenings",
        "pentecostal",
    }
)
VALID_QUEUES = frozenset({"syriac", "latin", "greek"})
VALID_LANGUAGES = frozenset({"syr", "grc", "la", "en"})
ALLOWED_MODEL_LICENSES = frozenset({"Apache-2.0", "CC-BY-4.0"})
BANNED_SUBSTRINGS = (
    "corpusthomisticum",
    "sedra.bethmardutho",
    "github.com/etcbc",
    "cc-by-nc",
    "noncommercial",
    "openrail",
)

# Default GPU fallback ladder: L4 -> A100 -> T4 --high-mem -> T4
DEFAULT_GPU_LADDER: Tuple[Tuple[str, bool], ...] = (
    ("L4", False),
    ("A100", False),
    ("T4", True),
    ("T4", False),
)


@dataclasses.dataclass(frozen=True)
class GpuTier:
    gpu: str
    high_mem: bool

    @property
    def label(self) -> str:
        return f"{self.gpu}-highmem" if self.high_mem else self.gpu

    @property
    def recommended_workers(self) -> int:
        if self.gpu == "A100":
            return 3
        if self.gpu == "L4":
            return 2
        return 1

    @property
    def recommended_batch_size(self) -> int:
        if self.gpu == "A100":
            return 64
        if self.gpu == "L4":
            return 48
        return 32


@dataclasses.dataclass(frozen=True)
class PageShard:
    index: int
    start_page: int
    end_page: int
    missing_pages: Tuple[int, ...]

    @property
    def count(self) -> int:
        return len(self.missing_pages)


def parse_gpu_ladder(spec: str) -> List[GpuTier]:
    tiers: List[GpuTier] = []
    for raw in spec.split(","):
        tok = raw.strip()
        if not tok:
            continue
        lower = tok.lower()
        if lower.endswith("-highmem") or lower.endswith("--high-mem"):
            gpu = tok.split("-", 1)[0].upper()
            tiers.append(GpuTier(gpu=gpu, high_mem=True))
        else:
            tiers.append(GpuTier(gpu=tok.upper(), high_mem=False))
    if not tiers:
        raise ValueError("GPU fallback ladder cannot be empty")
    return tiers


def default_content_root() -> Path:
    env = os.environ.get("OPEN_LIBRARY_CONTENT_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "data" / "andcross-content"


def default_output_root() -> Path:
    return default_content_root() / "sources" / "cloud-ocr"


def resolve_colab_bin(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env_bin = os.environ.get("COLAB_CLI_BIN")
    if env_bin:
        return env_bin
    found = shutil.which("colab")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "colab"
    if local_bin.is_file():
        return str(local_bin)
    return "colab"


# ---------------------------------------------------------------------------
# Strict Dual-Jurisdiction Worldwide-PD & License Manifest Validation
# ---------------------------------------------------------------------------


def validate_manifest(manifest: Dict[str, Any]) -> List[str]:
    """Validate manifest schema, dual-jurisdiction PD rules, and commercial-clean model licenses.

    Returns a list of error strings (empty list means 100% valid).
    """
    errors: List[str] = []
    policy = manifest.get("policy", {})
    max_pub_year = int(policy.get("max_pub_year", 1930))
    max_death_year = int(policy.get("max_editor_death_year", 1955))

    if max_pub_year > 1930:
        errors.append(f"policy.max_pub_year={max_pub_year} exceeds US PD ceiling 1930")
    if max_death_year > 1955:
        errors.append(f"policy.max_editor_death_year={max_death_year} exceeds life+70 ceiling 1955")

    models = manifest.get("models", {})
    if not isinstance(models, dict) or not models:
        errors.append("manifest.models must be a non-empty object")
    else:
        for mid, m in models.items():
            lic = m.get("license")
            if lic not in ALLOWED_MODEL_LICENSES:
                errors.append(f"model {mid}: disallowed license {lic!r} (allowed: {sorted(ALLOWED_MODEL_LICENSES)})")
            url = str(m.get("url", ""))
            if not url.startswith("https://"):
                errors.append(f"model {mid}: url must use https://")
            low = json.dumps(m).lower()
            for banned in BANNED_SUBSTRINGS:
                if banned in low:
                    errors.append(f"model {mid}: contains banned token {banned!r}")

    profiles = manifest.get("engine_profiles", {})
    if not isinstance(profiles, dict) or not profiles:
        errors.append("manifest.engine_profiles must be a non-empty object")
    else:
        for pname, prof in profiles.items():
            pm = prof.get("primary_model")
            if pm not in models:
                errors.append(f"engine_profile {pname}: primary_model {pm!r} not in models")
            for lang in prof.get("hybrid_tesseract_langs", []):
                if f"tessdata-best-{lang}" not in models:
                    errors.append(f"engine_profile {pname}: missing tessdata-best-{lang} in models")

    works = manifest.get("works", [])
    if not isinstance(works, list) or not works:
        errors.append("manifest.works must be a non-empty list")
        return errors

    seen_ids = set()
    required_fields = (
        "id",
        "queue",
        "archive_id",
        "source_provider",
        "url",
        "title",
        "author",
        "century",
        "age_id",
        "language",
        "edition",
        "pub_year",
        "editor_death_year",
        "license",
        "engine_profile",
    )

    for idx, w in enumerate(works):
        wid = w.get("id", f"<index {idx}>")
        if wid in seen_ids:
            errors.append(f"work {wid}: duplicate id")
        seen_ids.add(wid)

        for field in required_fields:
            if w.get(field) in (None, ""):
                errors.append(f"work {wid}: missing required field {field!r}")

        if w.get("queue") not in VALID_QUEUES:
            errors.append(f"work {wid}: invalid queue {w.get('queue')!r}")
        if w.get("language") not in VALID_LANGUAGES:
            errors.append(f"work {wid}: invalid language {w.get('language')!r}")
        if w.get("age_id") not in VALID_AGE_IDS:
            errors.append(f"work {wid}: invalid age_id {w.get('age_id')!r}")
        if w.get("license") != "Public Domain":
            errors.append(f"work {wid}: license must be 'Public Domain', got {w.get('license')!r}")
        if w.get("engine_profile") not in profiles:
            errors.append(f"work {wid}: unknown engine_profile {w.get('engine_profile')!r}")

        pub_year = w.get("pub_year")
        if not isinstance(pub_year, int) or pub_year > max_pub_year:
            errors.append(f"work {wid}: pub_year={pub_year!r} exceeds strict US PD cap ({max_pub_year})")
        death_year = w.get("editor_death_year")
        if not isinstance(death_year, int) or death_year > max_death_year:
            errors.append(
                f"work {wid}: editor_death_year={death_year!r} exceeds strict EU/UK life+70 cap ({max_death_year})"
            )

        url = str(w.get("url", ""))
        provider = w.get("source_provider")
        if provider == "internet_archive":
            if not url.startswith("https://archive.org/download/"):
                errors.append(f"work {wid}: internet_archive url must start with https://archive.org/download/")
            if not w.get("pdf_file"):
                errors.append(f"work {wid}: internet_archive work requires pdf_file")
        elif provider == "mdz_iiif":
            if not url.startswith("https://api.digitale-sammlungen.de/iiif/"):
                errors.append(f"work {wid}: mdz_iiif url must be an MDZ IIIF manifest URL")
        else:
            errors.append(f"work {wid}: unsupported source_provider {provider!r}")

        # Check URL and metadata fields (excluding prose notes) for banned sources
        check_blob = json.dumps(
            {k: v for k, v in w.items() if k != "notes"}
        ).lower()
        for banned in BANNED_SUBSTRINGS:
            if banned in check_blob:
                errors.append(f"work {wid}: references banned source {banned!r}")

    return errors


# ---------------------------------------------------------------------------
# Sharding, Resumability, Extraction & Completeness Verification
# ---------------------------------------------------------------------------


def find_missing_pages(pages_dir: Path, start_page: int, end_page: int) -> List[int]:
    if end_page < start_page:
        return []
    return [
        p
        for p in range(start_page, end_page + 1)
        if not cw.is_valid_checkpoint(pages_dir / f"p{p:04d}.json")
    ]


def compute_shards(missing_pages: Sequence[int], num_shards: int) -> List[PageShard]:
    """Split missing pages into 1..N balanced contiguous page ranges for Colab GPU VMs."""
    ordered = sorted(set(missing_pages))
    if not ordered or num_shards <= 0:
        return []
    k = min(num_shards, len(ordered))
    shards: List[PageShard] = []
    n = len(ordered)
    base, rem = divmod(n, k)
    offset = 0
    for idx in range(k):
        size = base + (1 if idx < rem else 0)
        chunk = tuple(ordered[offset : offset + size])
        offset += size
        shards.append(
            PageShard(
                index=idx,
                start_page=chunk[0],
                end_page=chunk[-1],
                missing_pages=chunk,
            )
        )
    return shards


def safe_extract_checkpoints_tar(tar_path: Path, dest_pages_dir: Path) -> int:
    """Safely extract `pNNNN.json` checkpoints atomically, refusing path traversal."""
    dest_pages_dir.mkdir(parents=True, exist_ok=True)
    extracted = 0
    page_re = re.compile(r"^p\d{4}\.json$")
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if not page_re.match(name) or ".." in Path(member.name).parts:
                raise ValueError(f"Refusing unexpected archive entry: {member.name!r}")
            fobj = tf.extractfile(member)
            if fobj is None:
                continue
            raw = fobj.read()
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("lines"), list):
                raise ValueError(f"Corrupt checkpoint JSON inside archive: {name}")
            cw.atomic_write_json(dest_pages_dir / name, payload)
            extracted += 1
    return extracted


def verify_completeness(pages_dir: Path, start_page: int, end_page: int) -> Tuple[bool, List[int], int]:
    total = max(0, end_page - start_page + 1)
    missing = find_missing_pages(pages_dir, start_page, end_page)
    return (len(missing) == 0, missing, total - len(missing))


# ---------------------------------------------------------------------------
# Colab CLI Wrapper (strictly respects pre-existing sessions & 2-VM cap)
# ---------------------------------------------------------------------------


def parse_colab_sessions_output(stdout: str) -> List[str]:
    """Parse active session names from `colab sessions` output (Rich table or plain text)."""
    text = stdout.strip()
    if not text or re.search(r"\bno active sessions\b", text, re.I):
        return []
    sessions: List[str] = []
    # Strip ANSI escape codes if any
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    for line in clean.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Skip box-drawing borders and table headers
        if all(ch in "─━═┌┐└┘├┤┬┴┼╭╮╰╯┃│+-= " for ch in stripped):
            continue
        if stripped.startswith(("│", "┃", "|")):
            cells = [c.strip() for c in re.split(r"[│┃|]", stripped) if c.strip()]
            if not cells:
                continue
            first = cells[0]
            if first.lower() in ("session", "name", "id", "status"):
                continue
            if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", first):
                sessions.append(first)
        else:
            parts = stripped.split()
            if not parts:
                continue
            first = parts[0]
            if first.lower() in ("session", "sessions", "name", "active", "no", "id", "status"):
                continue
            if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", first):
                sessions.append(first)
    # Deduplicate preserving order
    return list(dict.fromkeys(sessions))


class ColabCLI:
    """Thin wrapper around `google-colab-cli` with headless Linux plaintext keyring env."""

    def __init__(
        self,
        colab_bin: Optional[str] = None,
        *,
        runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    ) -> None:
        self.colab_bin = resolve_colab_bin(colab_bin)
        self._runner = runner or subprocess.run

    def _env(self) -> Dict[str, str]:
        env = dict(os.environ)
        env["PYTHON_KEYRING_BACKEND"] = "keyrings.alt.file.PlaintextKeyring"
        return env

    def _base_cmd(self) -> List[str]:
        return [self.colab_bin, "--auth=oauth2"]

    def _exec(
        self,
        args: Sequence[str],
        *,
        check: bool = True,
        capture: bool = True,
        stream: bool = False,
    ) -> subprocess.CompletedProcess:
        cmd = [*self._base_cmd(), *args]
        if stream:
            return self._runner(cmd, env=self._env(), check=check)
        return self._runner(
            cmd,
            env=self._env(),
            check=check,
            capture_output=capture,
            text=True,
        )

    def list_sessions(self) -> List[str]:
        res = self._exec(["sessions"], check=True, capture=True)
        return parse_colab_sessions_output(res.stdout or "")

    def new_session(self, session_name: str, tier: GpuTier) -> None:
        args = ["new", "-s", session_name, "--gpu", tier.gpu]
        if tier.high_mem and tier.gpu != "L4":
            args.append("--high-mem")
        self._exec(args, check=True, capture=True)

    def stop_session(self, session_name: str) -> None:
        self._exec(["stop", "-s", session_name], check=True, capture=True)

    def upload(self, session_name: str, local_path: Path, remote_path: str) -> None:
        self._exec(["upload", "-s", session_name, str(local_path), remote_path], check=True, capture=True)

    def download(self, session_name: str, remote_path: str, local_path: Path) -> None:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        self._exec(["download", "-s", session_name, remote_path, str(local_path)], check=True, capture=True)

    def exec_file(self, session_name: str, script_path: Path, *, timeout: float = 0.0, stream: bool = True) -> None:
        self._exec(
            ["exec", "-s", session_name, "--timeout", str(timeout), "-f", str(script_path)],
            check=True,
            capture=not stream,
            stream=stream,
        )

    def ls(self, session_name: str, remote_path: str = "content") -> str:
        res = self._exec(["ls", "-s", session_name, remote_path], check=True, capture=True)
        return res.stdout or ""


# ---------------------------------------------------------------------------
# Orchestrator with Auto-Fallback, 2-VM Cap, Sharding, & Leak-Proof Teardown
# ---------------------------------------------------------------------------


class ColabOrchestrator:
    def __init__(
        self,
        cli: ColabCLI,
        manifest: Dict[str, Any],
        *,
        output_root: Path,
        max_vms: int = DEFAULT_MAX_VMS,
        gpu_ladder: Sequence[GpuTier] = tuple(GpuTier(g, hm) for g, hm in DEFAULT_GPU_LADDER),
        manifest_path: Path = DEFAULT_MANIFEST,
        worker_path: Path = HERE / "colab_worker.py",
    ) -> None:
        self.cli = cli
        self.manifest = manifest
        self.output_root = output_root
        self.max_vms = max_vms
        self.gpu_ladder = list(gpu_ladder)
        self.manifest_path = manifest_path
        self.worker_path = worker_path
        self.owned_sessions: List[str] = []

    def available_slots(self) -> Tuple[int, List[str]]:
        active = self.cli.list_sessions()
        free = max(0, self.max_vms - len(active))
        return free, active

    def allocate_session_with_fallback(self, session_name: str) -> GpuTier:
        """Probe GPU tiers in priority order (L4 -> A100 -> T4 --high-mem -> T4)."""
        last_err: Optional[Exception] = None
        for tier in self.gpu_ladder:
            try:
                print(f"[colab] requesting session={session_name} tier={tier.label} ...", flush=True)
                self.cli.new_session(session_name, tier)
                self.owned_sessions.append(session_name)
                print(
                    f"[colab] allocated session={session_name} tier={tier.label} "
                    f"(gpu_workers={tier.recommended_workers}, batch={tier.recommended_batch_size})",
                    flush=True,
                )
                return tier
            except Exception as exc:
                last_err = exc
                print(f"[colab] tier {tier.label} unavailable ({exc}); trying next ...", flush=True)
        raise RuntimeError(f"All GPU tiers failed for session {session_name}: {last_err}")

    def teardown_owned_sessions(self) -> List[str]:
        """Stop ONLY sessions created by this orchestrator instance (never foreign sessions)."""
        stopped: List[str] = []
        for session_name in list(self.owned_sessions):
            try:
                print(f"[teardown] stopping owned Colab session {session_name} ...", flush=True)
                self.cli.stop_session(session_name)
                stopped.append(session_name)
            except Exception as exc:
                print(f"[teardown] WARNING: failed to stop {session_name}: {exc}", file=sys.stderr, flush=True)
            finally:
                if session_name in self.owned_sessions:
                    self.owned_sessions.remove(session_name)
        return stopped

    def build_remote_driver_script(
        self,
        *,
        work_id: str,
        shard: PageShard,
        tier: GpuTier,
        remote_tar: str,
        engine_profile: Optional[str] = None,
        tesseract_hybrid: bool = False,
        tesseract_only: bool = False,
    ) -> str:
        cmd_parts = [
            "python3",
            "/content/colab_worker.py",
            "--manifest",
            "/content/manifest.json",
            "--work-id",
            work_id,
            "--start-page",
            str(shard.start_page),
            "--end-page",
            str(shard.end_page),
            "--batch-size",
            str(tier.recommended_batch_size),
            "--gpu-workers",
            str(tier.recommended_workers),
            "--out-tar",
            remote_tar,
            "--bootstrap",
        ]
        if engine_profile:
            cmd_parts.extend(["--engine-profile", engine_profile])
        if tesseract_hybrid:
            cmd_parts.append("--tesseract-hybrid")
        if tesseract_only:
            cmd_parts.append("--tesseract-only")

        return (
            "import subprocess, sys\n"
            f"cmd = {cmd_parts!r}\n"
            "print('[driver] running:', ' '.join(cmd), flush=True)\n"
            "res = subprocess.run(cmd)\n"
            "if res.returncode != 0:\n"
            "    sys.exit(res.returncode)\n"
        )

    def run_work(
        self,
        work_id: str,
        *,
        start_page: int = 1,
        end_page: Optional[int] = None,
        engine_profile: Optional[str] = None,
        tesseract_hybrid: bool = False,
        tesseract_only: bool = False,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        work = cw.find_work(self.manifest, work_id)
        total_pages = end_page if end_page is not None else int(work.get("pages") or 0)
        if total_pages <= 0:
            raise ValueError(f"Work {work_id} has unknown page count; pass --end-page explicitly")

        pages_dir = self.output_root / work_id / "pages"
        missing = find_missing_pages(pages_dir, start_page, total_pages)
        if not missing:
            print(f"[resume] {work_id} pp. {start_page}..{total_pages} already 100% complete!", flush=True)
            return {
                "work_id": work_id,
                "status": "already_complete",
                "total_pages": total_pages - start_page + 1,
                "missing_pages": 0,
                "shards": [],
            }

        if dry_run:
            shards = compute_shards(missing, self.max_vms)
            plan = {
                "work_id": work_id,
                "status": "dry_run",
                "queue": work["queue"],
                "engine_profile": engine_profile or work["engine_profile"],
                "output_pages_dir": str(pages_dir),
                "total_pages": total_pages - start_page + 1,
                "missing_pages": len(missing),
                "est_compute_units": round(len(missing) / PAGES_PER_CU_ESTIMATE, 2),
                "gpu_ladder": [t.label for t in self.gpu_ladder],
                "max_vms": self.max_vms,
                "shards": [
                    {
                        "index": s.index,
                        "start_page": s.start_page,
                        "end_page": s.end_page,
                        "remaining_pages": s.count,
                    }
                    for s in shards
                ],
            }
            print(json.dumps(plan, indent=2))
            return plan

        free_slots, active_sessions = self.available_slots()
        if free_slots <= 0:
            raise RuntimeError(
                f"Colab 2-VM cap reached: {len(active_sessions)} active session(s) already running "
                f"({', '.join(active_sessions)}). Refusing to stomp existing sessions."
            )

        num_shards = min(free_slots, 2 if len(missing) >= 2 else 1)
        shards = compute_shards(missing, num_shards)
        run_tag = int(time.time()) % 100000
        safe_prefix = re.sub(r"[^a-z0-9]+", "-", work_id.lower()).strip("-")[:14]

        prev_sigint = signal.getsignal(signal.SIGINT)
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _handle_signal(signum: int, _frame: Any) -> None:
            print(f"\n[signal] received signal {signum}; tearing down owned Colab VMs ...", flush=True)
            self.teardown_owned_sessions()
            raise SystemExit(128 + signum)

        try:
            signal.signal(signal.SIGINT, _handle_signal)
            signal.signal(signal.SIGTERM, _handle_signal)
        except ValueError:
            # Non-main thread (e.g. unit test runner)
            pass

        allocations: List[Tuple[str, GpuTier, PageShard]] = []
        try:
            for shard in shards:
                sname = f"ocr-{safe_prefix}-s{shard.index}-{run_tag}"
                tier = self.allocate_session_with_fallback(sname)
                allocations.append((sname, tier, shard))

            def _execute_shard(item: Tuple[str, GpuTier, PageShard]) -> int:
                sname, tier, shard = item
                remote_tar = f"/content/{work_id}_p{shard.start_page}_{shard.end_page}.tar.gz"
                self.cli.upload(sname, self.worker_path, "/content/colab_worker.py")
                self.cli.upload(sname, self.manifest_path, "/content/manifest.json")

                driver_src = self.build_remote_driver_script(
                    work_id=work_id,
                    shard=shard,
                    tier=tier,
                    remote_tar=remote_tar,
                    engine_profile=engine_profile,
                    tesseract_hybrid=tesseract_hybrid,
                    tesseract_only=tesseract_only,
                )
                with tempfile.TemporaryDirectory(prefix="cloud-ocr-driver-") as td:
                    td_path = Path(td)
                    driver_file = td_path / f"run_{sname}.py"
                    driver_file.write_text(driver_src, encoding="utf-8")
                    self.cli.exec_file(sname, driver_file, timeout=0.0, stream=True)

                    local_tar = td_path / f"{work_id}_s{shard.index}.tar.gz"
                    self.cli.download(sname, remote_tar, local_tar)
                    return safe_extract_checkpoints_tar(local_tar, pages_dir)

            extracted_total = 0
            if len(allocations) == 1:
                extracted_total = _execute_shard(allocations[0])
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(allocations)) as pool:
                    futs = [pool.submit(_execute_shard, item) for item in allocations]
                    for fut in concurrent.futures.as_completed(futs):
                        extracted_total += fut.result()

            complete, still_missing, done_count = verify_completeness(pages_dir, start_page, total_pages)
            return {
                "work_id": work_id,
                "status": "complete" if complete else "incomplete",
                "extracted_pages": extracted_total,
                "done_pages": done_count,
                "total_pages": total_pages - start_page + 1,
                "missing_pages": still_missing,
                "sessions_used": [a[0] for a in allocations],
                "active_foreign_sessions_preserved": active_sessions,
            }
        finally:
            self.teardown_owned_sessions()
            try:
                signal.signal(signal.SIGINT, prev_sigint)
                signal.signal(signal.SIGTERM, prev_sigterm)
            except (ValueError, TypeError):
                pass


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def cmd_validate(manifest: Dict[str, Any]) -> int:
    errors = validate_manifest(manifest)
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        print(f"\nManifest validation FAILED ({len(errors)} error(s))", file=sys.stderr)
        return 1
    works = manifest["works"]
    by_q = {q: sum(1 for w in works if w["queue"] == q) for q in ("syriac", "latin", "greek")}
    total_pages = sum(int(w.get("pages") or 0) for w in works)
    est_cu = total_pages / PAGES_PER_CU_ESTIMATE
    print(
        f"Manifest validation PASSED: {len(works)} works "
        f"(syriac={by_q['syriac']}, latin={by_q['latin']}, greek={by_q['greek']}), "
        f"{len(manifest['models'])} commercial-clean models, "
        f"~{total_pages:,} total pages (~{est_cu:.0f} CU @ {PAGES_PER_CU_ESTIMATE:.0f} pp/CU)."
    )
    return 0


def cmd_list(manifest: Dict[str, Any], queue: Optional[str]) -> int:
    works = [w for w in manifest["works"] if queue is None or w["queue"] == queue]
    print(f"{'ID':38s} {'QUEUE':7s} {'LANG':4s} {'PUB':4s} {'DTH':4s} {'PAGES':5s} {'EST_CU':6s}  TITLE")
    print("-" * 110)
    tot_pages = 0
    for w in works:
        pp = int(w.get("pages") or 0)
        tot_pages += pp
        cu = pp / PAGES_PER_CU_ESTIMATE if pp else 0.0
        print(
            f"{w['id']:38s} {w['queue']:7s} {w['language']:4s} {w['pub_year']:4d} "
            f"{w['editor_death_year']:4d} {pp:5d} {cu:6.2f}  {w['title'][:48]}"
        )
    print("-" * 110)
    print(f"Total: {len(works)} works, {tot_pages:,} pages, est. {tot_pages / PAGES_PER_CU_ESTIMATE:.1f} CU")
    return 0


def cmd_status(manifest: Dict[str, Any], output_root: Path, work_id: Optional[str], queue: Optional[str]) -> int:
    works = [
        w
        for w in manifest["works"]
        if (work_id is None or w["id"] == work_id) and (queue is None or w["queue"] == queue)
    ]
    for w in works:
        pp = int(w.get("pages") or 0)
        pdir = output_root / w["id"] / "pages"
        done = (
            sum(1 for p in range(1, pp + 1) if cw.is_valid_checkpoint(pdir / f"p{p:04d}.json"))
            if pdir.is_dir() and pp > 0
            else 0
        )
        pct = (100.0 * done / pp) if pp else 0.0
        print(f"{w['id']:38s} {done:4d}/{pp:4d} ({pct:5.1f}%)  {pdir}")
    return 0


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(description="Multi-Script Google Colab GPU OCR Orchestrator")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--output-root", type=Path, default=None)
    ap.add_argument("--colab-bin", type=str, default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate", help="Validate manifest schema and strict Worldwide-PD/model licenses")

    p_list = sub.add_parser("list", help="List verified scan queue entries and estimated CU costs")
    p_list.add_argument("--queue", choices=sorted(VALID_QUEUES), default=None)

    p_stat = sub.add_parser("status", help="Inspect local checkpoint progress (offline)")
    p_stat.add_argument("--work-id", default=None)
    p_stat.add_argument("--queue", choices=sorted(VALID_QUEUES), default=None)

    p_run = sub.add_parser("run", help="Run GPU OCR on 1 or 2 Colab VMs with guaranteed teardown")
    target = p_run.add_mutually_exclusive_group(required=True)
    target.add_argument("--work-id", help="Single work ID from manifest.json")
    target.add_argument("--queue", choices=sorted(VALID_QUEUES), help="Run all works in a priority queue")
    p_run.add_argument("--start-page", type=int, default=1)
    p_run.add_argument("--end-page", type=int, default=None)
    p_run.add_argument("--engine-profile", default=None)
    p_run.add_argument("--max-vms", type=int, default=DEFAULT_MAX_VMS)
    p_run.add_argument("--gpu-order", default="L4,A100,T4-highmem,T4")
    p_run.add_argument("--tesseract-hybrid", action="store_true")
    p_run.add_argument("--tesseract-only", action="store_true")
    p_run.add_argument("--dry-run", action="store_true", help="Print sharding/GPU plan without calling Colab")

    args = ap.parse_args(argv)
    manifest = cw.load_manifest(args.manifest)
    output_root = args.output_root or default_output_root()

    if args.cmd == "validate":
        return cmd_validate(manifest)
    if args.cmd == "list":
        return cmd_list(manifest, args.queue)
    if args.cmd == "status":
        return cmd_status(manifest, output_root, args.work_id, args.queue)

    # Always validate manifest before running
    errors = validate_manifest(manifest)
    if errors:
        for err in errors:
            print(f"MANIFEST ERROR: {err}", file=sys.stderr)
        return 1

    ladder = parse_gpu_ladder(args.gpu_order)
    cli = ColabCLI(args.colab_bin)
    orch = ColabOrchestrator(
        cli,
        manifest,
        output_root=output_root,
        max_vms=args.max_vms,
        gpu_ladder=ladder,
        manifest_path=args.manifest,
    )

    work_ids = (
        [args.work_id]
        if args.work_id
        else [
            w["id"]
            for w in sorted(
                (x for x in manifest["works"] if x["queue"] == args.queue),
                key=lambda x: (int(x.get("priority", 9)), x["id"]),
            )
        ]
    )
    for wid in work_ids:
        res = orch.run_work(
            wid,
            start_page=args.start_page,
            end_page=args.end_page,
            engine_profile=args.engine_profile,
            tesseract_hybrid=args.tesseract_hybrid,
            tesseract_only=args.tesseract_only,
            dry_run=args.dry_run,
        )
        if not args.dry_run and res.get("status") == "incomplete":
            print(f"[warn] {wid} finished with missing pages: {res['missing_pages']}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
