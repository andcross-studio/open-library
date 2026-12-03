"""Council helpers: answers normalized, the precision sample drawn in a fixed order."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import council as C  # noqa: E402


class Council(unittest.TestCase):
    def test_answers(self):
        self.assertEqual(C._norm_answer({"answer": ["ls:verbum", " ls:sermo "]}), ("ls:verbum", "ls:sermo"))
        self.assertEqual(C._norm_answer({"answer": "None"}), "none")
        self.assertEqual(C._norm_answer({"answer": "maybe"}), "unsure")
        self.assertEqual(C._norm_answer({"answer": []}), "unsure")
        self.assertEqual(C._norm_answer(None), "missing")

    def test_sample_is_stable_and_per_stage(self):
        current = {f"G{n}": [{"stage": "aligned" if n % 2 else "aligned-rare", "ls": f"ls:x{n}", "lila": "", "ls_headword": "x", "lila_label": ""}]
                   for n in range(1, 200)}
        current["G500"] = [{"stage": "override", "ls": "ls:y", "lila": "", "ls_headword": "y", "lila_label": ""}]
        a, b = C.sample(current), C.sample(dict(reversed(list(current.items()))))
        self.assertEqual(a, b)
        self.assertEqual(len(a), 2 * C.SAMPLE_PER_STAGE)  # overrides are never sampled
        self.assertTrue(all("precision sample" in why for _, why in a))


if __name__ == "__main__":
    unittest.main()
