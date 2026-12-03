#!/usr/bin/env python3
"""Offline unit tests for `pipelines/cloud-ocr/` and `pipelines/syriac-peshitta/colab_mosul_gpu.py`.

Zero network calls and zero live Google Colab invocations.
Run via:
    python3 -I -m unittest discover -s pipelines/cloud-ocr -p 'test_*.py' -v
"""

from __future__ import annotations

import copy
import io
import json
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
SYRIAC_DIR = REPO_ROOT / "pipelines" / "syriac-peshitta"
if str(SYRIAC_DIR) not in sys.path:
    sys.path.insert(0, str(SYRIAC_DIR))

import colab_mosul_gpu as cmg  # noqa: E402
import colab_orchestrator as co  # noqa: E402
import colab_worker as cw  # noqa: E402


SAMPLE_ALTO = """<?xml version="1.0" encoding="UTF-8"?>
<alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
  <Layout>
    <Page ID="P1" WIDTH="2000" HEIGHT="3000">
      <PrintSpace>
        <TextBlock>
          <TextLine HPOS="100" VPOS="100" WIDTH="1800" HEIGHT="40">
            <String CONTENT="HEADER FULL WIDTH"/>
          </TextLine>
          <TextLine HPOS="120" VPOS="300" WIDTH="700" HEIGHT="35">
            <String CONTENT="LEFT LINE 1"/>
          </TextLine>
          <TextLine HPOS="1100" VPOS="310" WIDTH="700" HEIGHT="35">
            <String CONTENT="RIGHT LINE 1"/>
          </TextLine>
          <TextLine HPOS="120" VPOS="360" WIDTH="700" HEIGHT="35">
            <String CONTENT="LEFT LINE 2"/>
          </TextLine>
          <TextLine HPOS="1100" VPOS="370" WIDTH="700" HEIGHT="35">
            <String CONTENT="RIGHT LINE 2"/>
          </TextLine>
        </TextBlock>
      </PrintSpace>
    </Page>
  </Layout>
</alto>
"""


class FakeColabCLI(co.ColabCLI):
    """In-memory mock of ColabCLI to verify VM caps, GPU fallback, sharding, and teardown."""

    def __init__(
        self,
        *,
        initial_sessions: Optional[List[str]] = None,
        failing_tiers: Optional[set] = None,
        fail_on_exec: bool = False,
        pages_by_tar: Optional[Dict[str, List[int]]] = None,
    ) -> None:
        super().__init__(colab_bin="fake-colab")
        self.active_sessions: List[str] = list(initial_sessions or [])
        self.failing_tiers = set(failing_tiers or set())
        self.fail_on_exec = fail_on_exec
        self.pages_by_tar = pages_by_tar or {}
        self.calls: List[tuple] = []

    def list_sessions(self) -> List[str]:
        self.calls.append(("list_sessions",))
        return list(self.active_sessions)

    def new_session(self, session_name: str, tier: co.GpuTier) -> None:
        self.calls.append(("new_session", session_name, tier.label))
        if tier.label in self.failing_tiers:
            raise RuntimeError(f"Simulated capacity unavailable for {tier.label}")
        self.active_sessions.append(session_name)

    def stop_session(self, session_name: str) -> None:
        self.calls.append(("stop_session", session_name))
        if session_name in self.active_sessions:
            self.active_sessions.remove(session_name)

    def upload(self, session_name: str, local_path: Path, remote_path: str) -> None:
        self.calls.append(("upload", session_name, local_path.name, remote_path))

    def exec_file(self, session_name: str, script_path: Path, *, timeout: float = 0.0, stream: bool = True) -> None:
        src = script_path.read_text(encoding="utf-8")
        self.calls.append(("exec_file", session_name, timeout, src))
        if self.fail_on_exec:
            raise RuntimeError("Simulated Colab worker crash")

    def download(self, session_name: str, remote_path: str, local_path: Path) -> None:
        self.calls.append(("download", session_name, remote_path))
        local_path.parent.mkdir(parents=True, exist_ok=True)
        # Parse start/end page from remote_path `/content/<id>_p<s>_<e>.tar.gz`
        pages = self.pages_by_tar.get(remote_path)
        if pages is None:
            stem = Path(remote_path).name.removesuffix(".tar.gz")
            _, p_part = stem.rsplit("_p", 1)
            s_str, e_str = p_part.split("_", 1)
            pages = list(range(int(s_str), int(e_str) + 1))
        with tarfile.open(local_path, "w:gz") as tf:
            for p in pages:
                payload = {
                    "pdf_page": p,
                    "lines": [{"x": 0, "y": 0, "w": 100, "h": 20, "col": "full", "text": f"page {p}"}],
                    "ordered_text": f"page {p}",
                }
                raw = json.dumps(payload).encode("utf-8")
                ti = tarfile.TarInfo(name=f"p{p:04d}.json")
                ti.size = len(raw)
                tf.addfile(ti, io.BytesIO(raw))


class TestManifestValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = cw.load_manifest(co.DEFAULT_MANIFEST)

    def test_committed_manifest_passes_all_rules(self) -> None:
        errors = co.validate_manifest(self.manifest)
        self.assertEqual(errors, [], f"Unexpected manifest errors: {errors}")

    def test_required_priority_queues_and_flagship_works_present(self) -> None:
        by_id = {w["id"]: w for w in self.manifest["works"]}
        queues = {w["queue"] for w in self.manifest["works"]}
        self.assertEqual(queues, {"syriac", "latin", "greek"})
        expected_ids = [
            # Queue 1: Syriac
            "mosul-1887-ot1",
            "mosul-1888-ot2",
            "isaac-nineveh-bedjan-1909",
            "odes-solomon-harris-1911",
            "aphrahat-parisot-1894-v1",
            "aphrahat-parisot-1907-v2",
            "narsai-mingana-1905-v1",
            "aristides-apology-1891",
            "didascalia-gibson-1903",
            "jennings-syriac-lexicon-1926",
            # Queue 2: Latin
            "aquinas-st-leonina-v04",
            "aquinas-scg-vives-1874",
            "bede-he-plummer-1896-v1",
            "anselm-pl158",
            "bernard-pl182",
            "lombard-sentences-quaracchi-1916-v1",
            "bonaventure-opera-v05-quaracchi-1891",
            "isidore-etymologiae-lindsay-1911-v1",
            "hus-de-ecclesia-flacius-1715",
            "calvin-institutes-1559-la",
            # Queue 3: Polytonic Greek
            "cyril-alexandria-pg68",
            "john-climacus-pg88",
            "maximus-confessor-pg90",
            "theodore-studite-pg99",
            "photius-pg102",
            "palamas-cabasilas-pg150",
            "bright-canons-four-councils-1892",
        ]
        for wid in expected_ids:
            self.assertIn(wid, by_id, f"Missing flagship manifest entry: {wid}")

    def test_rejects_post_1930_or_recent_editor_death(self) -> None:
        m = copy.deepcopy(self.manifest)
        m["works"][0]["pub_year"] = 1956
        m["works"][1]["editor_death_year"] = 1967
        errors = co.validate_manifest(m)
        self.assertTrue(any("pub_year" in e for e in errors))
        self.assertTrue(any("editor_death_year" in e for e in errors))

    def test_rejects_non_pd_work_and_openrail_or_nc_model(self) -> None:
        m = copy.deepcopy(self.manifest)
        m["works"][0]["license"] = "CC-BY-NC"
        m["models"]["kraken-catmus-latin"]["license"] = "Modified-OpenRAIL-M"
        errors = co.validate_manifest(m)
        self.assertTrue(any("Public Domain" in e for e in errors))
        self.assertTrue(any("disallowed license" in e for e in errors))

    def test_rejects_banned_corpusthomisticum_and_duplicate_ids(self) -> None:
        m = copy.deepcopy(self.manifest)
        m["works"][0]["url"] = "https://www.corpusthomisticum.org/sth1001.html"
        m["works"].append(copy.deepcopy(m["works"][1]))
        errors = co.validate_manifest(m)
        self.assertTrue(any("corpusthomisticum" in e for e in errors))
        self.assertTrue(any("duplicate id" in e for e in errors))

    def test_rejects_invalid_age_id(self) -> None:
        m = copy.deepcopy(self.manifest)
        m["works"][0]["age_id"] = "medieval-made-up"
        errors = co.validate_manifest(m)
        self.assertTrue(any("invalid age_id" in e for e in errors))


class TestShardingAndResumability(unittest.TestCase):
    def test_compute_shards_balances_across_two_gpus(self) -> None:
        shards = co.compute_shards(list(range(1, 102)), 2)
        self.assertEqual(len(shards), 2)
        self.assertEqual((shards[0].start_page, shards[0].end_page, shards[0].count), (1, 51, 51))
        self.assertEqual((shards[1].start_page, shards[1].end_page, shards[1].count), (52, 101, 50))

    def test_compute_shards_handles_single_page_and_gaps(self) -> None:
        self.assertEqual(len(co.compute_shards([42], 2)), 1)
        gapped = co.compute_shards([3, 5, 8, 9, 12], 2)
        self.assertEqual(gapped[0].missing_pages, (3, 5, 8))
        self.assertEqual(gapped[1].missing_pages, (9, 12))

    def test_resumability_skips_valid_and_requeues_corrupt_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "pages"
            cw.atomic_write_json(pdir / "p0001.json", {"pdf_page": 1, "lines": []})
            (pdir / "p0002.json").write_text("{corrupt json", encoding="utf-8")
            (pdir / "p0003.json").write_text("", encoding="utf-8")
            cw.atomic_write_json(pdir / "p0004.json", {"pdf_page": 4, "lines": [{"text": "ok"}]})

            missing = co.find_missing_pages(pdir, 1, 5)
            self.assertEqual(missing, [2, 3, 5])

            ok, still_missing, done_cnt = co.verify_completeness(pdir, 1, 5)
            self.assertFalse(ok)
            self.assertEqual(still_missing, [2, 3, 5])
            self.assertEqual(done_cnt, 2)

    def test_pack_and_safe_extract_tar_and_reject_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_pages = root / "src_pages"
            dst_pages = root / "dst_pages"
            for p in (1, 2, 3):
                cw.atomic_write_json(src_pages / f"p{p:04d}.json", {"pdf_page": p, "lines": [{"text": f"L{p}"}]})

            tar_path = root / "pack.tar.gz"
            _, packed = cw.pack_checkpoints_tar(src_pages, [1, 2, 3], tar_path)
            self.assertEqual(packed, 3)

            extracted = co.safe_extract_checkpoints_tar(tar_path, dst_pages)
            self.assertEqual(extracted, 3)
            ok, missing, done = co.verify_completeness(dst_pages, 1, 3)
            self.assertTrue(ok)
            self.assertEqual(missing, [])
            self.assertEqual(done, 3)

            # Path traversal refusal
            evil_tar = root / "evil.tar.gz"
            with tarfile.open(evil_tar, "w:gz") as tf:
                raw = b'{"pdf_page": 1, "lines": []}'
                ti = tarfile.TarInfo(name="../p0001.json")
                ti.size = len(raw)
                tf.addfile(ti, io.BytesIO(raw))
            with self.assertRaises(ValueError):
                co.safe_extract_checkpoints_tar(evil_tar, dst_pages)


class TestMultiScriptWorkerHelpers(unittest.TestCase):
    def test_alto_ordering_rtl_vs_ltr_and_single_col(self) -> None:
        rtl = cw.extract_ordered_alto_boxes(SAMPLE_ALTO, reading_order="rtl", columns=2)
        self.assertEqual(
            [b["text"] for b in rtl],
            ["HEADER FULL WIDTH", "RIGHT LINE 1", "RIGHT LINE 2", "LEFT LINE 1", "LEFT LINE 2"],
        )

        ltr = cw.extract_ordered_alto_boxes(SAMPLE_ALTO, reading_order="ltr", columns=2)
        self.assertEqual(
            [b["text"] for b in ltr],
            ["HEADER FULL WIDTH", "LEFT LINE 1", "LEFT LINE 2", "RIGHT LINE 1", "RIGHT LINE 2"],
        )

        single = cw.extract_ordered_alto_boxes(SAMPLE_ALTO, reading_order="ltr", columns=1)
        self.assertEqual(len(single), 5)
        self.assertTrue(all(b["col"] == "full" for b in single))

    def test_script_character_counters(self) -> None:
        self.assertGreater(cw.syriac_char_count("ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ"), 10)
        self.assertGreater(cw.greek_char_count("Ἐν ἀρχῇ ἦν ὁ Λόγος"), 10)
        self.assertGreater(cw.latin_char_count("In principio erat Verbum"), 15)

    def test_vram_gpu_worker_scaling_and_stride_partitioning(self) -> None:
        self.assertEqual(cw.recommend_gpu_workers(15.0, "auto"), 1)
        self.assertEqual(cw.recommend_gpu_workers(24.0, "auto"), 2)
        self.assertEqual(cw.recommend_gpu_workers(40.0, "auto"), 3)
        self.assertEqual(cw.recommend_gpu_workers(80.0, "auto"), 4)
        self.assertEqual(cw.recommend_gpu_workers(15.0, "2"), 2)

        parts = cw.partition_pages_for_workers([1, 2, 3, 4, 5, 6], 3)
        self.assertEqual(parts, [[1, 4], [2, 5], [3, 6]])

    def test_worker_dry_run_all_three_profiles(self) -> None:
        for wid, expected_prof in (
            ("isaac-nineveh-bedjan-1909", "kraken-syriac"),
            ("aquinas-st-leonina-v04", "latin-print"),
            ("maximus-confessor-pg90", "polytonic-greek"),
            ("jennings-syriac-lexicon-1926", "kraken-syriac"),
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cw.main(["--work-id", wid, "--start-page", "1", "--end-page", "10", "--dry-run"])
            self.assertEqual(rc, 0)
            plan = json.loads(buf.getvalue())
            self.assertEqual(plan["engine_profile"], expected_prof)
            if wid == "jennings-syriac-lexicon-1926":
                self.assertTrue(plan["tesseract_hybrid"])

    def test_mosul_standalone_script_pinned_volumes_and_fix_constant(self) -> None:
        self.assertEqual(set(cmg.VOLUMES.keys()), {"vol1", "vol2", "vol3"})
        self.assertIn("safetensors>=0.8.0", cmg.COLAB_BOOTSTRAP_PKGS)
        self.assertEqual(len(cmg.MODEL_SPEC["sha256"]), 64)


class TestOrchestratorVmSafetyAndTeardown(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = cw.load_manifest(co.DEFAULT_MANIFEST)

    def test_parse_colab_sessions_output_variants(self) -> None:
        rich_table = """
╭───────────┬─────┬─────────╮
│ Session   │ GPU │ Status  │
├───────────┼─────┼─────────┤
│ mosul-v2  │ T4  │ Running │
│ mosul-v2b │ T4  │ Running │
╰───────────┴─────┴─────────╯
"""
        self.assertEqual(co.parse_colab_sessions_output(rich_table), ["mosul-v2", "mosul-v2b"])
        self.assertEqual(co.parse_colab_sessions_output("No active sessions."), [])
        self.assertEqual(co.parse_colab_sessions_output("Session GPU\nmosul-v2 T4\n"), ["mosul-v2"])

    def test_respects_2_vm_cap_and_never_touches_mosul_sessions(self) -> None:
        cli = FakeColabCLI(initial_sessions=["mosul-v2", "mosul-v2b"])
        with tempfile.TemporaryDirectory() as td:
            orch = co.ColabOrchestrator(cli, self.manifest, output_root=Path(td), max_vms=2)
            with self.assertRaisesRegex(RuntimeError, "2-VM cap reached"):
                orch.run_work("aristides-apology-1891", start_page=1, end_page=10)
            # Active foreign sessions untouched and zero new/stop calls issued
            self.assertEqual(cli.active_sessions, ["mosul-v2", "mosul-v2b"])
            self.assertFalse(any(c[0] in ("new_session", "stop_session") for c in cli.calls))

    def test_gpu_fallback_ladder_and_foreign_session_preservation(self) -> None:
        cli = FakeColabCLI(
            initial_sessions=["mosul-v2"],
            failing_tiers={"L4", "A100"},
        )
        with tempfile.TemporaryDirectory() as td:
            orch = co.ColabOrchestrator(cli, self.manifest, output_root=Path(td), max_vms=2)
            res = orch.run_work("aristides-apology-1891", start_page=1, end_page=6)
            self.assertEqual(res["status"], "complete")
            self.assertEqual(res["done_pages"], 6)
            self.assertEqual(len(res["sessions_used"]), 1)
            # Verify fallback probed L4 -> A100 -> T4-highmem
            new_tiers = [c[2] for c in cli.calls if c[0] == "new_session"]
            self.assertEqual(new_tiers, ["L4", "A100", "T4-highmem"])
            # Pre-existing mosul-v2 session MUST still be active; owned session MUST be stopped
            self.assertEqual(cli.active_sessions, ["mosul-v2"])
            self.assertEqual(orch.owned_sessions, [])
            stopped = [c[1] for c in cli.calls if c[0] == "stop_session"]
            self.assertEqual(stopped, res["sessions_used"])

    def test_teardown_always_runs_on_worker_failure_across_2_gpus(self) -> None:
        cli = FakeColabCLI(initial_sessions=[], fail_on_exec=True)
        with tempfile.TemporaryDirectory() as td:
            orch = co.ColabOrchestrator(cli, self.manifest, output_root=Path(td), max_vms=2)
            with self.assertRaisesRegex(RuntimeError, "Simulated Colab worker crash"):
                orch.run_work("aristides-apology-1891", start_page=1, end_page=10)
            # Both provisioned VMs must be stopped in finally:
            self.assertEqual(cli.active_sessions, [])
            self.assertEqual(orch.owned_sessions, [])
            created = [c[1] for c in cli.calls if c[0] == "new_session"]
            stopped = [c[1] for c in cli.calls if c[0] == "stop_session"]
            self.assertEqual(len(created), 2)
            self.assertEqual(set(stopped), set(created))

    def test_dry_run_makes_zero_colab_calls(self) -> None:
        cli = FakeColabCLI(initial_sessions=["mosul-v2", "mosul-v2b"])
        with tempfile.TemporaryDirectory() as td:
            orch = co.ColabOrchestrator(cli, self.manifest, output_root=Path(td), max_vms=2)
            buf = io.StringIO()
            with redirect_stdout(buf):
                res = orch.run_work("isaac-nineveh-bedjan-1909", start_page=1, end_page=100, dry_run=True)
            self.assertEqual(res["status"], "dry_run")
            self.assertEqual(len(res["shards"]), 2)
            self.assertEqual(cli.calls, [])

    def test_full_2_gpu_sharded_run_completes_100_percent(self) -> None:
        cli = FakeColabCLI(initial_sessions=[])
        with tempfile.TemporaryDirectory() as td:
            orch = co.ColabOrchestrator(cli, self.manifest, output_root=Path(td), max_vms=2)
            res = orch.run_work("aristides-apology-1891", start_page=1, end_page=10)
            self.assertEqual(res["status"], "complete")
            self.assertEqual(res["done_pages"], 10)
            self.assertEqual(res["missing_pages"], [])
            self.assertEqual(len(res["sessions_used"]), 2)
            self.assertEqual(cli.active_sessions, [])

            # Re-running the same range is a zero-VM resume no-op
            cli.calls.clear()
            res2 = orch.run_work("aristides-apology-1891", start_page=1, end_page=10)
            self.assertEqual(res2["status"], "already_complete")
            self.assertEqual(cli.calls, [])


if __name__ == "__main__":
    unittest.main()
