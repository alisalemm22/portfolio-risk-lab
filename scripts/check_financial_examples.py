"""Compare reproduced CLI reports with independent arithmetic on the versioned fixtures."""

import argparse
import json
import math
from pathlib import Path
from statistics import stdev


def compare(label, actual, expected):
    if isinstance(expected, float):
        match = actual is not None and math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10)
    else:
        match = actual == expected
    if not match:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def verify(directory):
    def report(name):
        return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))

    portfolio = report("portfolio")["results"]
    compare("portfolio return", portfolio["cumulative_return"], 0.95 * 1.05 - 1)
    compare("portfolio drawdown", portfolio["max_drawdown"], 0.95 - 1)
    compare("portfolio volatility", portfolio["annualized_volatility"], stdev([-.05, .05]) * math.sqrt(252))
    compare("portfolio Sharpe", portfolio["sharpe_ratio"], 0.0)

    execution = report("strategy")
    strategy, benchmark = execution["strategy"], execution["benchmark"]
    buy, sell = strategy["trades"]
    compare("sell session after signal", (sell["signal_date"], sell["execution_date"]), ("2024-01-05", "2024-01-08"))
    compare("buy open after signal", (buy["signal_date"], buy["execution_date"]), ("2024-01-04", "2024-01-05"))
    capital = 10 * 120 * 1.01 * 1.01
    exit_wealth = 10 * 80 * .99 * .99
    compare("affordable shares", buy["shares"], 10.0)
    compare("net strategy return", strategy["metrics"]["net_return"], exit_wealth / capital - 1)
    compare("benchmark mark", benchmark["metrics"]["net_return"], 1400 / capital - 1)
    slippage = 10 * .01 * (120 + 80)
    fees = 10 * .01 * (120 * 1.01 + 80 * .99)
    compare("fees and slippage", strategy["metrics"]["total_trading_costs"], fees + slippage)

    development, holdout = report("development"), report("holdout")
    last_evaluation_end = ""
    for fold in development["folds"]:
        evaluation_start = fold["evaluation"]["start"]
        if max(fold["training"]["end"], last_evaluation_end) >= evaluation_start:
            raise ValueError("Development dates overlap or cross a fold's evaluation boundary.")
        last_evaluation_end = fold["evaluation"]["end"]
    if last_evaluation_end >= holdout["evaluation"]["start"]:
        raise ValueError("Development evaluation crosses the holdout boundary.")
    compare("candidate attempts", development["diagnostics"]["total_candidate_attempts"], 4 * 8)
    compare("folds outperforming benchmark", development["diagnostics"]["folds_outperforming_benchmark"], 1)
    compare("frozen choice", holdout["selected"]["parameters"], {"short_window": 2, "long_window": 3})
    if not holdout["strategy"]["net_return"] < 0 < holdout["benchmark"]["net_return"]:
        raise ValueError("Expected the fitted synthetic rule to lose against its holdout benchmark.")

    attribution = report("attribution")["results"]
    volatility = stdev([.025, -.025, .025, -.025]) * math.sqrt(252)
    compare("attributed volatility", attribution["annualized_portfolio_volatility"], volatility)
    components = {row["ticker"]: row["component_volatility"] for row in attribution["contributions"]}
    for ticker, sign in (("AAA", 1), ("BBB", -1), ("CCC", 1)):
        compare(f"{ticker} component volatility", components[ticker], sign * volatility)
    compare("component reconciliation", sum(components.values()), volatility)

    initial = 10000
    trough = 6000 * .8 + 4000 * 1.1
    expected_wealth = {"buy_and_hold": float(initial), "daily_rebalanced": trough * (.6 / .8 + .4 / 1.1)}
    for run in report("stress")["results"][0]["runs"]:
        account = run["portfolio"]
        compare("stress ending wealth", account["ending_value"], expected_wealth[run["policy"]])
        compare("stress drawdown", account["max_drawdown"], trough / initial - 1)
        compare("stress P&L reconciliation", sum(account["asset_pnl"].values()), expected_wealth[run["policy"]] - initial)
        compare("stress recovery sessions", account["trough_to_recovery_sessions"], 1)

    betas = {"MKT": .6 * 1.2 + .4 * .4, "RATE": .6 * -.0002 + .4 * .0001, "TECH": .6 * .5 + .4 * -.25}
    shock = {"MKT": -.08, "RATE": 25, "TECH": -.12}
    scenario = report("factors")["results"]["scenarios"][-1]
    factor_pnl = 100000 * sum(betas[key] * shock[key] for key in shock)
    compare("factor scenario P&L", scenario["pnl"], factor_pnl)
    compare("factor asset P&L reconciliation", sum(scenario["asset_pnl"].values()), factor_pnl)
    compare("factor P&L reconciliation", sum(scenario["factor_pnl"].values()), factor_pnl)

    frontier = report("reverse")["results"]["variants"][0]["outcomes"]
    feasible, infeasible = frontier[0], frontier[-1]
    compare("reverse 5% status", feasible["status"], "success")
    compare("reverse 30% status", infeasible["status"], "infeasible")
    worst_loss = .08 * betas["MKT"] + .70 * betas["TECH"] - 50 * betas["RATE"]
    compare("reverse maximum reachable loss", infeasible["maximum_loss_fraction"], worst_loss)
    shocks = feasible["solution"]["factor_shocks"]
    repriced = 100000 * sum(betas[key] * shocks[key]["value"] for key in betas)
    compare("reverse target repricing", repriced, -5000.0)

    etf = report("etf")["results"]
    alpha = next(row for row in etf["exposure"]["issuers"] if row["issuer_id"] == "ISS-A")
    alpha_weight = .2 + .4 * .5 + .3 * .2
    compare("Alpha issuer look-through", alpha["total"], alpha_weight)
    coverage = etf["exposure"]["coverage"]
    compare("ETF unresolved", coverage["unresolved"], 1 - .79 - .14)
    compare("ETF modeled shock", etf["scenarios"][0]["pnl_on_identified_exposures"], -100000 * (.20 * alpha_weight + .10 * .19))
    compare("ETF whole-portfolio P&L", etf["scenarios"][0]["portfolio_pnl"], None)
    print("Independent checks passed across nine offline research reports.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, help="Directory from scripts/reproduce_offline.sh")
    verify(parser.parse_args().reports)
