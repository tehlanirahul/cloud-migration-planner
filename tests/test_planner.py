import tempfile
import unittest
from pathlib import Path

from cloud_migration_planner.cli import main
from cloud_migration_planner.planner import (
    Server,
    classify,
    classify_all,
    load_inventory,
    plan_waves,
    render_plan,
    suggest_instance,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class InventoryTests(unittest.TestCase):
    def test_loads_example_inventory(self):
        servers = load_inventory(EXAMPLES / "inventory.csv")
        self.assertEqual(len(servers), 10)
        app = next(s for s in servers if s.hostname == "app-orders-01")
        self.assertEqual(app.dependencies, ["db-orders-01"])

    def test_missing_optional_columns_are_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inv.csv"
            path.write_text("hostname\nsolo-01\n", encoding="utf-8")
            servers = load_inventory(path)
        self.assertEqual(servers[0].hostname, "solo-01")
        self.assertEqual(servers[0].vcpus, 0.0)

    def test_missing_hostname_column_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inv.csv"
            path.write_text("os,vcpus\nUbuntu,4\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_inventory(path)


class ClassificationTests(unittest.TestCase):
    def test_database_replatforms(self):
        strategy, _ = classify(Server("db-1", application="PostgreSQL database"))
        self.assertEqual(strategy, "replatform")

    def test_commodity_app_repurchased(self):
        strategy, _ = classify(Server("mail-1", application="Exchange email server"))
        self.assertEqual(strategy, "repurchase")

    def test_low_criticality_legacy_retires(self):
        strategy, _ = classify(
            Server("old-1", application="Legacy reporting archive", criticality="low")
        )
        self.assertEqual(strategy, "retire")

    def test_plain_server_rehosts(self):
        strategy, _ = classify(Server("app-1", os="Ubuntu 22.04", application="Billing"))
        self.assertEqual(strategy, "rehost")

    def test_memory_heavy_gets_r_family(self):
        suggestion = suggest_instance(Server("db-1", os="RHEL 8", vcpus=16, ram_gb=256))
        self.assertTrue(suggestion.startswith("r7g."))


class WaveTests(unittest.TestCase):
    def test_dependencies_migrate_first(self):
        classified = classify_all(load_inventory(EXAMPLES / "inventory.csv"))
        waves, cycle = plan_waves(classified)
        wave_of = {c.server.hostname: i for i, wave in enumerate(waves) for c in wave}
        self.assertLess(wave_of["db-orders-01"], wave_of["app-orders-01"])
        self.assertLess(wave_of["app-orders-01"], wave_of["web-storefront-01"])
        self.assertLess(wave_of["sap-db-01"], wave_of["sap-app-01"])
        self.assertEqual(cycle, [])

    def test_retire_and_repurchase_excluded_from_waves(self):
        classified = classify_all(load_inventory(EXAMPLES / "inventory.csv"))
        waves, _ = plan_waves(classified)
        in_waves = {c.server.hostname for wave in waves for c in wave}
        self.assertNotIn("legacy-reports-01", in_waves)  # retire
        # repurchase still appears in a wave (it is a migration action)
        self.assertIn("mail-01", in_waves)

    def test_cycle_is_reported_and_grouped(self):
        servers = [
            Server("a-01", application="Billing", dependencies=["b-01"]),
            Server("b-01", application="Billing", dependencies=["a-01"]),
        ]
        waves, cycle = plan_waves(classify_all(servers))
        self.assertEqual(cycle, ["a-01", "b-01"])
        self.assertEqual(len(waves), 1)

    def test_render_plan_has_summary_and_waves(self):
        plan = render_plan(classify_all(load_inventory(EXAMPLES / "inventory.csv")))
        self.assertIn("Strategy summary", plan)
        self.assertIn("Wave 1", plan)
        self.assertIn("Not migrating in this plan", plan)


class CliTests(unittest.TestCase):
    def test_cli_writes_plan_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "wave-plan.md"
            code = main([
                "plan",
                "--inventory", str(EXAMPLES / "inventory.csv"),
                "--output", str(out),
            ])
            self.assertEqual(code, 0)
            self.assertIn("Migration Wave Plan", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
