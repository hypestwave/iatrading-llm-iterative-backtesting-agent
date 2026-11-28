import csv
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import herramientas as H
import iatrading_ui as UI


class MetricsTests(unittest.TestCase):
    def test_metrics_report_compounded_return_and_risk(self):
        returns = pd.Series(np.tile([0.01, -0.004], 80))
        metrics = H._metricas(returns)
        self.assertIsNotNone(metrics)
        self.assertGreater(metrics["cagr"], 0)
        self.assertIn("sortino", metrics)
        self.assertIn("cvar_95_diario", metrics)
        self.assertLess(metrics["max_dd"], 0)
        crypto_metrics = H._metricas(returns, periodos=365)
        self.assertNotEqual(metrics["cagr"], crypto_metrics["cagr"])

    def test_walk_forward_keeps_each_out_of_sample_window_and_costs(self):
        old_base = H.BASE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                H.BASE = Path(tmp)
                dates = pd.bdate_range("2018-01-01", periods=1500)
                daily = 0.0004 + 0.012 * np.sin(np.arange(len(dates)) / 11)
                close = pd.Series(100 * np.cumprod(1 + daily), index=dates)
                position = pd.Series(1.0, index=dates)
                result = H._evaluar("backtest_cruce", "TEST", {"corta": 5, "larga": 20},
                                    close, position, 0.0005, 0.5, 0.0007)
                self.assertEqual(result.count("[OOS "), 5)
                self.assertIn("CAGR mediano=", result)
                with (Path(tmp) / "datos" / "experimentos.csv").open(encoding="utf-8", newline="") as f:
                    row = next(csv.DictReader(f))
                self.assertEqual(float(row["slippage"]), 0.0007)
                self.assertEqual(int(row["observaciones"]), 750)
                self.assertEqual(len(__import__("json").loads(row["folds_json"])), 5)
        finally:
            H.BASE = old_base

    def test_legacy_experiment_migration_backs_up_and_deduplicates(self):
        old_base = H.BASE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                H.BASE = Path(tmp)
                data = Path(tmp) / "datos"
                data.mkdir()
                path = data / "experimentos.csv"
                fields = ["fecha", "accion", "ticker", "params", "sharpe_train", "sharpe_test",
                          "sharpe_bh_test", "ret_anual_test", "max_dd_test", "cambios_test", "comision", "split"]
                row = {key: "" for key in fields}
                row.update(fecha="2026-01-01", accion="backtest_cruce", ticker="SPY",
                           params='{"corta": 20, "larga": 100}', sharpe_test="0.5")
                with path.open("w", encoding="utf-8", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=fields)
                    writer.writeheader()
                    writer.writerow(row)
                    writer.writerow(row)
                dropped = H.reparar_experimentos()
                self.assertEqual(dropped, 1)
                self.assertEqual(len(list(data.glob("experimentos_pre_research_*.csv"))), 1)
                with path.open(encoding="utf-8", newline="") as f:
                    records = list(csv.DictReader(f))
                self.assertEqual(len(records), 1)
                self.assertIn("folds_json", records[0])
                self.assertIn("excluido del ranking: 1", H.resumen_experimentos())
        finally:
            H.BASE = old_base

    def test_news_event_uses_first_session_after_premarket_headline(self):
        dates = pd.bdate_range("2024-01-01", periods=100)
        close = pd.Series(100.0 + np.arange(100) * 0.1, index=dates)
        event = H._evento_noticia("TEST", {
            "noticia_id": "article-1", "fecha_utc": "2024-03-22T12:00:00+00:00",
            "sentimiento": 0.1, "titular": "Example headline", "medio": "Test", "url": "https://example.com",
        }, close)
        self.assertIsNotNone(event)
        self.assertNotEqual(event["ret_1d"], "")
        self.assertIn("z_5d", event)

    def test_resource_mode_changes_threads_without_touching_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / "config" / ".env"
            env.parent.mkdir()
            env.write_text("FRED_API_KEY=keep-local\nIATRADING_CPU_THREADS=2\nIATRADING_CPU_THREADS=3\n", encoding="utf-8")
            UI.guardar_hilos_env(4, 8, env)
            values = dict(line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines() if "=" in line)
            self.assertEqual(values["FRED_API_KEY"], "keep-local")
            self.assertEqual(values["IATRADING_CPU_THREADS"], "4")
            self.assertEqual(values["IATRADING_CPU_FRACTION"], "0.500000")
            self.assertEqual(values["IATRADING_GPU_LAYERS"], "-1")
            self.assertEqual(sum(line.startswith("IATRADING_CPU_THREADS=") for line in env.read_text().splitlines()), 1)

    def test_resource_mode_rejects_thread_count_outside_machine_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                UI.guardar_hilos_env(9, 8, Path(tmp) / ".env")

    def test_duplicate_check_uses_ticker_price_series_hash(self):
        old_base = H.BASE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                H.BASE = Path(tmp)
                data = Path(tmp) / "datos"
                data.mkdir()
                dates = pd.bdate_range("2024-01-01", periods=90)
                pd.DataFrame({"SPY": np.linspace(100, 130, len(dates))}, index=dates).to_csv(data / "precios.csv")
                H._registrar({
                    "fecha": "2026-11-28", "accion": "backtest_cruce", "ticker": "SPY",
                    "params": '{"corta": 20, "larga": 100}', "sharpe_train": 0.1,
                    "sharpe_test": 0.2, "sharpe_bh_test": 0.3, "ret_anual_test": 0.04,
                    "max_dd_test": -0.1, "cambios_test": 40, "comision": 0.0005,
                    "split": 0.5, "slippage": 0.0005, "periodo": "2025-01..2026-01",
                    "observaciones": 100, "dataset_hash": H._hash_datos("SPY"),
                    "dataset_hash_scope": "ticker-series-v1", "folds_json": "[]", "protocolo": H.VERSION_PROTOCOLO,
                })
                params = {"ticker": "SPY", "corta": 20, "larga": 100,
                          "comision": 0.0005, "slippage": 0.0005, "split": 0.5}
                self.assertTrue(H.experimento_ya_ejecutado("backtest_cruce", params))
                prices = pd.read_csv(data / "precios.csv", index_col=0, parse_dates=True)
                prices.iloc[-1, 0] += 5
                prices.to_csv(data / "precios.csv")
                self.assertFalse(H.experimento_ya_ejecutado("backtest_cruce", params))
        finally:
            H.BASE = old_base


if __name__ == "__main__":
    unittest.main()
