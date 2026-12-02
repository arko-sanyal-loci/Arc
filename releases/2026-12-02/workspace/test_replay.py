import json
import subprocess
import sys
import unittest
import replay

class TestReplay(unittest.TestCase):
    def test_cli_output_and_no_promotion(self):
        r=subprocess.check_output([sys.executable,"replay.py"])
        self.assertEqual(json.loads(r),replay.run_replay())
        for k in ("apply","writes_live","updates_weights"):
            self.assertFalse(json.loads(r)[k])
    def test_future_receipt_excluded_and_bad_review_rejected(self):
        _,_,counts,_=replay.fit_routing_scores(replay.calibration())
        self.assertEqual(counts["admitted_outcomes"],28)
        self.assertGreaterEqual(counts["rejected_unbound_receipt"],4)
        self.assertGreaterEqual(counts["rejected_scope_receipt"],4)
        self.assertGreaterEqual(counts["awaiting_outcome"],36)
    def test_holdout_disjoint_from_calibration(self):
        self.assertEqual(len(replay.holdout()),48)
        self.assertEqual(len({r[0] for r in replay.holdout()}),48)
        self.assertTrue(all(row[0].startswith("holdout-") for row in replay.holdout()))
    def test_replay_exposes_shifted_window_cost_and_abstention_miss(self):
        d=replay.run_replay()["arms"]
        no=d["verified_no_links"]; yes=d["verified_with_links"]
        self.assertGreater(yes["similar-regime"]["correct"],no["similar-regime"]["correct"])
        self.assertEqual(yes["shifted-regime"]["correct"],no["shifted-regime"]["correct"])
        self.assertGreater(yes["shifted-regime"]["modeled_cost_units"],no["shifted-regime"]["modeled_cost_units"])
        self.assertEqual(yes["shifted-regime"]["needed_abstention_but_answered"],8)

if __name__=="__main__":
    unittest.main()
