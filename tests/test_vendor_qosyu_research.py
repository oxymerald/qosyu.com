"""The vendored research model is byte-identical to the locked Stage 4 archive
and still reproduces the archived result of method P."""
import json
import shutil
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

import vendor

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "qosyu_research"
GOLDEN = "exact-small__N6__MULTI_CLUSTER__rep0__CAPACITY_STRESS_HIGH__WINDOWS_WIDE"


class VendoredManifestTests(unittest.TestCase):
    def test_every_vendored_file_matches_the_archive_manifest(self):
        self.assertEqual(vendor.manifest_problems(FIXTURES), [])

    def test_manifest_covers_the_whole_package_lock_and_fixtures(self):
        entries = vendor.manifest_entries()
        self.assertEqual(sum(p.startswith("src/qosyu_research/") for p in entries), 37)
        self.assertIn("configs/parameter_lock.json", entries)
        self.assertIn("configs/parameter_lock.sha256", entries)
        self.assertIn(f"runs/exact-small/{GOLDEN}/P/routes.json", entries)

    def test_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "vendor"
            shutil.copytree(vendor.VENDOR_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
            self.assertEqual(vendor.manifest_problems(vendor_dir=copy), [])
            target = copy / "qosyu_research" / "algorithms" / "insertion.py"
            target.write_bytes(target.read_bytes() + b"\n")
            (copy / "qosyu_research" / "algorithms" / "unlisted.py").write_text("")
            (copy / "configs" / "parameter_lock.json").unlink()
            problems = vendor.manifest_problems(vendor_dir=copy)
        self.assertEqual(problems, [
            "missing: configs/parameter_lock.json",
            "modified: src/qosyu_research/algorithms/insertion.py",
            "not in archive: src/qosyu_research/algorithms/unlisted.py",
        ])


class GoldenModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vendor.enable_qosyu_research()

    def test_parameter_lock_is_intact_and_selects_one_tenth(self):
        from qosyu_research.experiments.locking import load_lock

        self.assertEqual(load_lock(vendor.PARAMETER_LOCK)["epsilon_star"], "1/10")

    def test_method_p_reproduces_the_archived_exact_small_result(self):
        from qosyu_research.algorithms import run_method
        from qosyu_research.experiments.locking import locked_p_config
        from qosyu_research.io import instance_digest, load_instance
        from qosyu_research.models import MethodStatus, TerminationReason

        instance = load_instance(FIXTURES / "datasets" / "exact-small" / GOLDEN / "instance.json")
        archived_dir = FIXTURES / "runs" / "exact-small" / GOLDEN / "P"
        metrics = json.loads((archived_dir / "metrics.json").read_text(encoding="utf-8"))
        archived = json.loads((archived_dir / "routes.json").read_text(encoding="utf-8"))

        config = locked_p_config("exact-small", lock_path=vendor.PARAMETER_LOCK)
        self.assertEqual(instance_digest(instance), metrics["instance_hash"])
        self.assertEqual(config.config_hash, metrics["config_hash"])

        result = run_method(instance, config, 10.0, parameter_lock_path=vendor.PARAMETER_LOCK)
        self.assertEqual(result.status, MethodStatus.FEASIBLE)
        self.assertEqual(result.termination_reason, TerminationReason.LOCAL_OPTIMUM)
        self.assertEqual(result.diagnostics.get("independent_validation"), "VALID")
        # Example of § 2.5 of the research work: two routes, 24.607 km, 80 kg.
        self.assertEqual(result.solution.total_distance_m, 24607)
        self.assertEqual(result.solution.total_load_g, 80000)
        self.assertEqual(json.loads(json.dumps(asdict(result.solution))), archived)

    def test_production_methods_need_no_ortools(self):
        from qosyu_research.algorithms import run_method  # noqa: F401
        from qosyu_research.algorithms import baselines, insertion, local_search  # noqa: F401

        self.assertNotIn("ortools", sys.modules)


if __name__ == "__main__":
    unittest.main()
