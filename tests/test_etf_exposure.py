import json
import unittest

from src.etf_exposure import analyze_exposure, apply_exposure_shock


AS_OF = "2024-04-15"
SECURITIES = {
    "ALPHA-A": {"ticker": "ALPHA", "security_type": "equity", "issuer_id": "I-ALPHA",
                "issuer_name": "Alpha Company", "sector": "Technology", "industry": "Software"},
    "ALPHA-B": {"ticker": "ALPHB", "security_type": "equity", "issuer_id": "I-ALPHA",
                "issuer_name": "Alpha Company", "sector": "Technology", "industry": "Software"},
    "BETA": {"ticker": "BETA", "security_type": "equity", "issuer_id": "I-BETA",
             "issuer_name": "Beta Company", "sector": "Health Care", "industry": "Devices"},
    "GAMMA": {"ticker": "GAMMA", "security_type": "equity", "issuer_id": "I-GAMMA",
              "issuer_name": "Gamma Company", "sector": "Utilities", "industry": "Power"},
    "F1": {"ticker": "BROAD", "security_type": "fund"},
    "F2": {"ticker": "GROWTH", "security_type": "fund"},
    "NEST": {"ticker": "NESTED", "security_type": "fund"},
    "CASH": {"ticker": "CASH", "security_type": "cash"},
    "BOND": {"ticker": "BOND", "security_type": "bond"},
    "SWAP": {"ticker": "SWAP", "security_type": "derivative"},
    "SHORT": {"ticker": "SHORT", "security_type": "short"},
    "LEVERAGED": {"ticker": "LEV", "security_type": "leveraged_fund"},
}


def holding(fund, security, weight, *, effective="2024-04-01", published="2024-04-03"):
    return {
        "fund_id": fund,
        "fund_ticker": SECURITIES[fund]["ticker"],
        "security_id": security,
        **SECURITIES[security],
        "weight": weight,
        "effective_date": effective,
        "publication_date": published,
        "source": "Synthetic fixture",
        "provenance": "Manually constructed for tests",
    }


def issuer_map(result):
    return {entry["issuer_id"]: entry for entry in result["issuers"]}


class ExposureTests(unittest.TestCase):
    def setUp(self):
        self.weights = {"ALPHA-A": 0.2, "F1": 0.5, "F2": 0.3}
        self.holdings = [
            holding("F1", "ALPHA-B", 0.4), holding("F1", "BETA", 0.4), holding("F1", "CASH", 0.1),
            holding("F2", "ALPHA-A", 0.2), holding("F2", "BETA", 0.3), holding("F2", "NEST", 0.5),
            holding("NEST", "ALPHA-B", 0.4), holding("NEST", "GAMMA", 0.6),
        ]

    def analyze(self, weights=None, holdings=None, securities=None, **options):
        settings = {"as_of": AS_OF} | options
        return analyze_exposure(
            self.weights if weights is None else weights,
            SECURITIES if securities is None else securities,
            self.holdings if holdings is None else holdings,
            **settings,
        )

    def test_direct_only_aggregates_share_classes_and_reconciles(self):
        result = self.analyze({"ALPHA-A": 0.4, "ALPHA-B": 0.3, "BETA": 0.3}, [])
        issuers = issuer_map(result)
        self.assertEqual(set(issuers), {"I-ALPHA", "I-BETA"})
        self.assertAlmostEqual(issuers["I-ALPHA"]["direct"], 0.7)
        self.assertAlmostEqual(issuers["I-ALPHA"]["indirect"], 0)
        self.assertAlmostEqual(issuers["I-ALPHA"]["total"], 0.7)
        self.assertEqual(issuers["I-ALPHA"]["fund_contributions"], {})
        self.assertEqual(result["fund_overlap"], [])
        self.assertEqual(result["issuer_concentration"]["status"], "exact")
        self.assertAlmostEqual(result["issuer_concentration"]["hhi"], 0.7**2 + 0.3**2)
        self.assertAlmostEqual(result["issuer_concentration"]["effective_holdings"], 1 / 0.58)
        self.assertAlmostEqual(result["ticker_concentration"]["hhi"], 0.4**2 + 0.3**2 + 0.3**2)

    def test_nested_funds_and_direct_stock_reconcile_without_normalizing_incomplete_holdings(self):
        result = self.analyze()
        issuers = issuer_map(result)
        alpha = issuers["I-ALPHA"]
        self.assertAlmostEqual(alpha["direct"], 0.20)
        self.assertAlmostEqual(alpha["indirect"], 0.32)
        self.assertAlmostEqual(alpha["total"], 0.52)
        self.assertAlmostEqual(alpha["fund_contributions"]["F1"], 0.20)
        self.assertAlmostEqual(alpha["fund_contributions"]["F2"], 0.12)
        self.assertAlmostEqual(issuers["I-BETA"]["total"], 0.29)
        self.assertAlmostEqual(issuers["I-GAMMA"]["total"], 0.09)
        coverage = result["coverage"]
        self.assertAlmostEqual(sum(issuer["total"] for issuer in issuers.values()), 0.90)
        self.assertAlmostEqual(coverage["identified_equity"], 0.90)
        self.assertAlmostEqual(coverage["non_equity"], 0.05)
        self.assertAlmostEqual(coverage["unresolved"], 0.05)
        self.assertAlmostEqual(sum(item["weight"] for item in result["unresolved"]), 0.05)
        self.assertAlmostEqual(coverage["total"], 1)
        self.assertAlmostEqual(result["sectors"]["Technology"], 0.52)
        self.assertAlmostEqual(result["industries"]["Software"], 0.52)
        self.assertAlmostEqual(result["ticker_concentration"]["largest"], 0.50)
        concentration = result["issuer_concentration"]
        self.assertAlmostEqual(concentration["largest"], 0.52)
        self.assertAlmostEqual(concentration["top_five"], 0.90)
        self.assertAlmostEqual(concentration["top_ten"], 0.90)
        self.assertAlmostEqual(concentration["hhi"], 0.52**2 + 0.29**2 + 0.09**2)
        self.assertEqual(concentration["status"], "lower_bound")
        self.assertIsNone(concentration["effective_holdings"])
        direct_overlaps = {row["fund_id"]: row for row in result["direct_fund_overlap"]}
        self.assertEqual(set(direct_overlaps), {"F1", "F2"})
        self.assertAlmostEqual(direct_overlaps["F1"]["direct"], 0.20)
        self.assertAlmostEqual(direct_overlaps["F1"]["indirect"], 0.20)
        self.assertAlmostEqual(direct_overlaps["F2"]["indirect"], 0.12)

    def test_overlap_is_sum_of_minimum_fund_weights_and_marks_partial_coverage(self):
        result = self.analyze()
        pair, = result["fund_overlap"]
        self.assertEqual((pair["left"], pair["right"]), ("F1", "F2"))
        self.assertEqual(pair["status"], "observed_lower_bound")
        self.assertAlmostEqual(pair["overlap"], 0.7)
        self.assertEqual([item["issuer_id"] for item in pair["shared_issuers"]], ["I-ALPHA", "I-BETA"])
        shared = {item["issuer_id"]: item for item in pair["shared_issuers"]}
        self.assertEqual(set(shared), {"I-ALPHA", "I-BETA"})
        self.assertAlmostEqual(shared["I-ALPHA"]["left_weight"], 0.4)
        self.assertAlmostEqual(shared["I-ALPHA"]["right_weight"], 0.4)
        self.assertAlmostEqual(shared["I-ALPHA"]["shared_weight"], 0.4)
        self.assertAlmostEqual(shared["I-BETA"]["shared_weight"], 0.3)
        self.assertAlmostEqual(shared["I-ALPHA"]["combined_portfolio_exposure"], 0.32)
        self.assertAlmostEqual(shared["I-ALPHA"]["total_portfolio_exposure"], 0.52)
        self.assertAlmostEqual(sum(item["shared_weight"] for item in shared.values()), pair["overlap"])
        self.assertAlmostEqual(result["overlap_matrix"]["F1"]["F2"], 0.7)
        self.assertAlmostEqual(result["overlap_matrix"]["F2"]["F1"], 0.7)
        self.assertEqual(result["overlap_status_matrix"]["F2"]["F1"], "observed_lower_bound")

    def test_identical_disjoint_and_unavailable_holdings_remain_distinct(self):
        for second, overlap, status in (("ALPHA-B", 1, "exact"), ("BETA", 0, "exact"),
                                        (None, None, "unavailable")):
            with self.subTest(second=second):
                holdings = [holding("F1", "ALPHA-A", 1)]
                if second is not None:
                    holdings.append(holding("F2", second, 1))
                result = self.analyze({"F1": 0.5, "F2": 0.5}, holdings)
                pair, = result["fund_overlap"]
                self.assertEqual(pair["overlap"], overlap)
                self.assertEqual(pair["status"], status)

    def test_unsupported_assets_do_not_masquerade_as_cash_or_equity(self):
        holdings = [holding("F1", ticker, 0.2)
                    for ticker in ("CASH", "BOND", "SWAP", "SHORT", "LEVERAGED")]
        result = self.analyze({"F1": 1}, holdings)
        self.assertEqual(result["issuers"], [])
        self.assertAlmostEqual(result["coverage"]["non_equity"], 0.4)
        self.assertAlmostEqual(result["coverage"]["unresolved"], 0.6)
        self.assertAlmostEqual(result["coverage"]["total"], 1)
        self.assertAlmostEqual(sum(item["weight"] for item in result["unresolved"]), 0.6)
        self.assertEqual({item["reason"] for item in result["unresolved"]},
                         {"unsupported_derivative", "unsupported_short", "unsupported_leveraged_fund"})

    def test_negative_fund_weight_makes_the_snapshot_unsupported_as_a_whole(self):
        for weights in ((0.9, 0.2, -0.1), (1.2, 0, -0.2)):
            holdings = [holding("F1", security, weight)
                        for security, weight in zip(("ALPHA-A", "GAMMA", "BETA"), weights)]
            with self.subTest(weights=weights):
                result = self.analyze({"F1": 1}, holdings)
                self.assertEqual(result["issuers"], [])
                self.assertAlmostEqual(result["coverage"]["unresolved"], 1)
                self.assertAlmostEqual(result["coverage"]["total"], 1)
                self.assertEqual(result["unresolved"][0]["reason"], "signed_or_short_fund")

    def test_same_ticker_with_different_identifiers_does_not_merge_distinct_issuers(self):
        securities = SECURITIES | {"BETA": SECURITIES["BETA"] | {"ticker": SECURITIES["ALPHA-A"]["ticker"]}}
        result = self.analyze({"ALPHA-A": 0.5, "BETA": 0.5}, [], securities)
        self.assertEqual(set(issuer_map(result)), {"I-ALPHA", "I-BETA"})

    def test_duplicate_positions_and_contradictory_stable_ids_are_rejected(self):
        row = holding("F1", "ALPHA-A", 0.5)
        with self.assertRaisesRegex(ValueError, "Duplicate security identifier"):
            self.analyze({"F1": 1}, [row, row.copy()])
        with self.assertRaisesRegex(ValueError, "Contradictory security identifier"):
            self.analyze({"F1": 1}, [row | {"issuer_id": "I-BETA"}])
        securities = {key: value for key, value in SECURITIES.items() if key != "ALPHA-A"}
        with self.assertRaisesRegex(ValueError, "Contradictory issuer identifier"):
            self.analyze({"F1": 1}, [row | {"issuer_name": "Conflicting Company"}], securities)

    def test_only_eligible_snapshots_can_fill_stable_security_metadata(self):
        securities = {key: value for key, value in SECURITIES.items() if key != "ALPHA-B"}
        unlabeled = holding("F1", "ALPHA-B", 1) | {
            "issuer_id": None, "issuer_name": None, "sector": None, "industry": None,
        }
        second = holding("F2", "ALPHA-B", 1, published="2024-05-01")
        weights = {"ALPHA-A": 0.2, "F1": 0.4, "F2": 0.4}
        before = self.analyze(weights, [unlabeled, second], securities)
        after = self.analyze(weights, [unlabeled, second], securities, as_of="2024-05-01")
        self.assertAlmostEqual(issuer_map(before)["I-ALPHA"]["direct"], 0.2)
        self.assertAlmostEqual(issuer_map(before)["I-ALPHA"]["indirect"], 0)
        self.assertAlmostEqual(before["coverage"]["unresolved"], 0.8)
        self.assertAlmostEqual(issuer_map(after)["I-ALPHA"]["direct"], 0.2)
        self.assertAlmostEqual(issuer_map(after)["I-ALPHA"]["indirect"], 0.8)
        self.assertAlmostEqual(issuer_map(after)["I-ALPHA"]["fund_contributions"]["F1"], 0.4)
        self.assertAlmostEqual(issuer_map(after)["I-ALPHA"]["fund_contributions"]["F2"], 0.4)
        self.assertAlmostEqual(after["coverage"]["unresolved"], 0)

    def test_cycle_and_depth_limit_retain_unresolved_path_weight(self):
        holdings = [
            holding("F1", "ALPHA-A", 0.6), holding("F1", "F2", 0.4),
            holding("F2", "F1", 0.5), holding("F2", "BETA", 0.5),
        ]
        result = self.analyze({"F1": 1}, holdings)
        self.assertAlmostEqual(issuer_map(result)["I-ALPHA"]["total"], 0.6)
        self.assertAlmostEqual(issuer_map(result)["I-BETA"]["total"], 0.2)
        self.assertAlmostEqual(result["coverage"]["unresolved"], 0.2)
        cycle, = result["unresolved"]
        self.assertIn("cycle", cycle["reason"])
        self.assertEqual(cycle["path"], ["F1", "F2", "F1"])

        capped = self.analyze({"F1": 1}, holdings, max_depth=1)
        self.assertAlmostEqual(capped["coverage"]["identified_equity"], 0.6)
        self.assertAlmostEqual(capped["coverage"]["unresolved"], 0.4)
        self.assertIn("depth", capped["unresolved"][0]["reason"])

    def test_point_in_time_selects_latest_available_release_as_whole_snapshot(self):
        holdings = [
            holding("F1", "ALPHA-A", 1, effective="2024-02-01", published="2024-02-02"),
            holding("F1", "BETA", 1, effective="2024-03-01", published="2024-03-02"),
            holding("F1", "ALPHA-B", 1, effective="2024-03-01", published="2024-04-01"),
            holding("F1", "GAMMA", 1, effective="2024-04-01", published="2024-05-01"),
        ]
        march = self.analyze({"F1": 1}, holdings, as_of="2024-03-15")
        april = self.analyze({"F1": 1}, holdings)
        self.assertEqual(set(issuer_map(march)), {"I-BETA"})
        self.assertEqual(set(issuer_map(april)), {"I-ALPHA"})
        self.assertTrue(march["point_in_time"])
        self.assertTrue(april["point_in_time"])

    def test_stale_and_unknown_publication_snapshots_are_not_silently_used(self):
        old = [holding("F1", "BETA", 1, effective="2024-02-01", published="2024-04-10")]
        stale = self.analyze({"F1": 1}, old, max_age_days=30)
        self.assertAlmostEqual(stale["coverage"]["unresolved"], 1)
        self.assertIn("stale", stale["unresolved"][0]["reason"])
        unknown = [holding("F1", "ALPHA-A", 1, published=None)]
        strict = self.analyze({"F1": 1}, unknown)
        self.assertAlmostEqual(strict["coverage"]["unresolved"], 1)
        allowed = self.analyze({"F1": 1}, unknown, allow_unknown_publication=True)
        self.assertAlmostEqual(allowed["coverage"]["identified_equity"], 1)
        self.assertFalse(allowed["point_in_time"])

    def test_invalid_portfolio_allocations_and_missing_holding_weights_fail(self):
        for weights in ({}, {"MISSING": 1}, {"F1": 0.8}, {"F1": True},
                        {"F1": 1.1, "F2": -0.1}, {"F1": float("nan"), "F2": 1}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                self.analyze(weights)
        row = holding("F1", "ALPHA-A", 1)
        del row["weight"]
        with self.assertRaises(ValueError):
            self.analyze({"F1": 1}, [row])

    def test_input_reordering_gives_identical_strict_json(self):
        original = self.analyze()
        reordered = self.analyze(
            dict(reversed(list(self.weights.items()))), list(reversed(self.holdings)),
            dict(reversed(list(SECURITIES.items()))),
        )
        self.assertEqual(json.dumps(original, sort_keys=True, allow_nan=False),
                         json.dumps(reordered, sort_keys=True, allow_nan=False))

    def test_shock_uses_issuer_override_once_and_reconciles_complete_pnl(self):
        complete = [holding("F1", "ALPHA-B", 0.4), holding("F1", "BETA", 0.6)] + self.holdings[3:]
        result = self.analyze(holdings=complete)
        shock = apply_exposure_shock(result, initial_capital=10_000, issuer_shocks={"I-ALPHA": -0.20},
                                     sector_shocks={"Technology": -0.50, "Health Care": 0.10})
        self.assertAlmostEqual(shock["known_coverage"], 1)
        self.assertAlmostEqual(shock["unmodeled_weight"], 0)
        self.assertAlmostEqual(shock["pnl_on_identified_exposures"], -650)
        self.assertAlmostEqual(sum(shock["issuer_pnl"].values()), -650)
        self.assertAlmostEqual(shock["portfolio_pnl"], -650)
        self.assertAlmostEqual(shock["ending_value"], 9_350)

    def test_partial_shock_keeps_unknown_allocation_out_of_full_portfolio_pnl(self):
        result = self.analyze()
        shock = apply_exposure_shock(result, initial_capital=10_000, issuer_shocks={"I-ALPHA": -0.20},
                                     min_known_coverage=0.8)
        self.assertAlmostEqual(shock["known_coverage"], 0.95)
        self.assertAlmostEqual(shock["identified_equity_coverage"], 0.9)
        self.assertAlmostEqual(shock["unmodeled_weight"], 0.05)
        self.assertAlmostEqual(shock["pnl_on_identified_exposures"], -1_040)
        self.assertIsNone(shock["portfolio_pnl"])
        self.assertIsNone(shock["ending_value"])
        with self.assertRaisesRegex(ValueError, "Insufficient known coverage"):
            apply_exposure_shock(result, initial_capital=10_000, issuer_shocks={"I-ALPHA": -0.20},
                                 min_known_coverage=0.96)

    def test_sector_shock_flags_unclassified_issuers_unless_target_is_explicit(self):
        securities = SECURITIES | {"BETA": SECURITIES["BETA"] | {"sector": None}}
        result = self.analyze({"ALPHA-A": 0.6, "BETA": 0.4}, [], securities)
        partial = apply_exposure_shock(result, initial_capital=10_000, sector_shocks={"Technology": -0.20},
                                       min_known_coverage=0.5)
        self.assertAlmostEqual(partial["known_coverage"], 0.6)
        self.assertAlmostEqual(partial["identified_equity_coverage"], 0.6)
        self.assertAlmostEqual(partial["unmodeled_weight"], 0.4)
        self.assertAlmostEqual(partial["pnl_on_identified_exposures"], -1_200)
        self.assertIsNone(partial["portfolio_pnl"])
        full = apply_exposure_shock(result, initial_capital=10_000, sector_shocks={"Technology": -0.20},
                                    issuer_shocks={"I-BETA": 0})
        self.assertAlmostEqual(full["portfolio_pnl"], -1_200)
        self.assertAlmostEqual(full["unmodeled_weight"], 0)

    def test_known_non_equity_is_held_flat_in_equity_scenario(self):
        result = self.analyze({"ALPHA-A": 0.8, "CASH": 0.2}, [])
        shock = apply_exposure_shock(result, initial_capital=10_000, issuer_shocks={"I-ALPHA": -0.20})
        self.assertAlmostEqual(shock["known_coverage"], 1)
        self.assertAlmostEqual(shock["identified_equity_coverage"], 0.8)
        self.assertAlmostEqual(shock["portfolio_pnl"], -1_600)
        self.assertAlmostEqual(shock["ending_value"], 8_400)
