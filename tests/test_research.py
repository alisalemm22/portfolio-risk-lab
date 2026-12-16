import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from src.data import get_daily_returns, load_data
from src.portfolio import calculate_cumulative, calculate_metrics, calculate_portfolio_returns
from src.research import read_snapshot, run_experiment


FIXTURE = Path(__file__).parent / "fixtures" / "portfolio_v1.json"


class DataContractTests(unittest.TestCase):
    @patch("src.data.yf.download")
    def test_single_ticker_flat_and_multilevel(self, download):
        close = pd.DataFrame({"AAA": [100, 90, 99]})
        for payload in (close.rename(columns={"AAA": "Close"}), pd.concat({"Close": close}, axis=1)):
            with self.subTest(columns=payload.columns):
                download.return_value = payload
                pd.testing.assert_frame_equal(load_data("AAA", "2024-01-01", "2024-01-08"), close)
                self.assertAlmostEqual(get_daily_returns(close).iloc[0, 0], -0.1)
        self.assertIs(download.call_args.kwargs["auto_adjust"], True)
        self.assertEqual(download.call_args.kwargs["interval"], "1d")

    @patch("src.data.yf.download")
    def test_multiple_tickers_by_symbol(self, download):
        close = pd.DataFrame({"BBB": [100, 100], "AAA": [100, 90]})
        download.return_value = pd.concat({"Close": close}, axis=1)
        pd.testing.assert_frame_equal(
            load_data(["AAA", "BBB"], "2024-01-01", "2024-01-08"), close[["AAA", "BBB"]],
        )
        download.return_value = close[["AAA"]].rename(columns={"AAA": "Close"})
        with self.assertRaisesRegex(ValueError, "unlabeled closes"):
            load_data(["AAA", "BBB"], "2024-01-01", "2024-01-08")

    def test_bad_timestamps_fail_before_returns_or_drawdown(self):
        for dates in (["2024-01-03", "2024-01-02"], ["2024-01-02", "2024-01-02"],
                      ["2024-01-02", None]):
            index = pd.to_datetime(dates)
            with self.subTest(dates=dates):
                with self.assertRaisesRegex(ValueError, "timestamps"):
                    get_daily_returns(pd.Series([100, 90], index=index))
                with self.assertRaisesRegex(ValueError, "timestamps"):
                    calculate_metrics(pd.Series([-0.1, 0.1], index=index))

    def test_invalid_snapshot_rows(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            read_snapshot(b"Date,AAA,AAA\n2024-01-02,100,90\n")
        with self.assertRaisesRegex(ValueError, "one field"):
            read_snapshot(b"Date,AAA,BBB\n2024-01-02,100\n")
        with self.assertRaises(ValueError):
            get_daily_returns(pd.Series([100, "invalid"]))
        with self.assertRaises(ValueError):
            get_daily_returns(pd.Series([100, 90 + 3j]))

    def test_rounded_total_loss_and_overflow_are_explicit(self):
        with self.assertRaisesRegex(ValueError, "-100%"):
            get_daily_returns(pd.Series([1.0, 1e-30, 1.0]))
        unrepresentable_growth = pd.Series([1e180, 1e180])
        for calculate in (calculate_cumulative, calculate_metrics):
            with self.subTest(calculate=calculate.__name__), self.assertRaisesRegex(ValueError, "precision"):
                calculate(unrepresentable_growth)

    def test_invalid_ticker_keys_and_weights_fail_clearly(self):
        returns = pd.DataFrame({"AAA": [0.1, -0.1]})
        for weights, message in (({1: 1}, "ticker symbols"), ({"AAA": True}, "numeric fractions"),
                                 ({"AAA": 1 + 1j}, "numeric fractions")):
            with self.subTest(weights=weights), self.assertRaisesRegex(ValueError, message):
                calculate_portfolio_returns(returns, weights)


class ResearchRunTests(unittest.TestCase):
    def test_outside_window_prices_do_not_change_results(self):
        reference = run_experiment(FIXTURE)
        header, *scored = FIXTURE.with_suffix(".csv").read_text().splitlines()
        with tempfile.TemporaryDirectory() as folder:
            snapshot = Path(folder) / "window.csv"
            snapshot.write_text("\n".join([header, "2023-12-29,,100", *scored, "2024-01-05,,100"]) + "\n")
            config = Path(folder) / "window.json"
            config.write_text(json.dumps(reference["experiment"] | {"snapshot": snapshot.name}))
            observed = run_experiment(config)
        self.assertEqual(observed["results"], reference["results"])
        self.assertEqual(observed["session_coverage"], reference["session_coverage"])
        self.assertNotEqual(observed["snapshot_sha256"], reference["snapshot_sha256"])

    @patch("src.data.yf.download", side_effect=AssertionError("Offline runner called Yahoo"))
    def test_fixture_matches_hand_calculation_and_repeats(self, _download):
        first = run_experiment(FIXTURE)
        second = run_experiment(FIXTURE)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        result = first["results"]
        self.assertAlmostEqual(result["daily_returns"]["2024-01-03"], -0.05)
        self.assertAlmostEqual(result["daily_returns"]["2024-01-04"], 0.05)
        self.assertAlmostEqual(result["cumulative_return"], -0.0025)
        self.assertAlmostEqual(result["max_drawdown"], -0.05)
        self.assertAlmostEqual(result["annualized_volatility"], math.sqrt(1.26))
        self.assertAlmostEqual(result["sharpe_ratio"], 0)
        self.assertEqual(first["evaluation"], {
            "first_return_date": "2024-01-03", "last_return_date": "2024-01-04", "observations": 2,
        })
        self.assertEqual(first["assumptions"]["annual_risk_free_rate"], 0)
        self.assertEqual(first["assumptions"]["rebalancing"], "daily_to_target_weights")
        self.assertEqual(first["experiment"], json.loads(FIXTURE.read_text()))
        self.assertEqual(first["snapshot_sha256"],
                         hashlib.sha256(FIXTURE.with_suffix(".csv").read_bytes()).hexdigest())
        self.assertIn("portfolio.py", first["code"]["source_sha256"])
        self.assertEqual(set(first["dependencies"]), {"python", "numpy", "pandas", "yfinance"})

    def test_bounds_and_currency_are_validated(self):
        config = json.loads(FIXTURE.read_text())
        config["snapshot"] = str(FIXTURE.with_suffix(".csv"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.json"
            for change, message in (
                ({"end": "2024-01-05"}, "cover the end"),
                ({"start": "2024-01-02"}, "before start"),
                ({"currency": "usd"}, "currency code"),
                ({"price_adjustment": "raw"}, "Price adjustment"),
            ):
                with self.subTest(change=change):
                    path.write_text(json.dumps(config | change))
                    with self.assertRaisesRegex(ValueError, message):
                        run_experiment(path)
