"""Dashboard views for portfolio, trading, attribution, and historical replay."""

import plotly.graph_objects as go
import streamlit as st

from .visuals import PALETTE, money, number, percent, plot, table


LOSS_COLOR = "#F17F96"
RECOVERY_LABELS = {
    "recovered": "Recovered",
    "unrecovered": "Unrecovered",
    "no_drawdown": "No drawdown",
}
POLICY_LABELS = {
    "buy_and_hold": "Buy and hold",
    "daily_rebalanced": "Daily rebalanced",
}


def _metrics(items):
    for column, (label, value) in zip(st.columns(len(items)), items, strict=True):
        column.metric(label, value)


def _currency(report):
    return report.get("assumptions", {}).get("currency") or "USD"


def _timeline(rows, key, *, name, color, value_format, fill=None):
    return go.Scatter(
        x=[row["date"] for row in rows],
        y=[row.get(key) for row in rows],
        mode="lines+markers" if len(rows) < 8 else "lines",
        name=name,
        line={"color": color, "width": 2.5},
        marker={"size": 5},
        fill=fill,
        connectgaps=False,
        hovertemplate=f"%{{x|%b %d, %Y}}<br>%{{y:{value_format}}}<extra>{name}</extra>",
    )


def _series(key, series, *, tickformat, y_title=None, fill=None):
    figure = go.Figure()
    for index, (name, values) in enumerate(series):
        if values:
            figure.add_trace(_timeline(
                values, key, name=name, color=PALETTE[index % len(PALETTE)],
                value_format=tickformat, fill=fill if index == 0 else None,
            ))
    figure.update_layout(
        xaxis_type="date",
        yaxis_tickformat=tickformat,
        yaxis_title=y_title,
        hovermode="x unified",
        showlegend=len(series) > 1,
    )
    return figure


def _summary_rows(metrics):
    return [{"metric": key, "value": value} for key, value in metrics.items()]


def render_portfolio(report):
    """Render the API portfolio curve, risk metrics, and declared allocation."""
    result = report["results"]
    daily = result.get("daily_returns") or {}
    cumulative = result.get("cumulative_returns") or {}
    rows = [
        {"date": date, "daily_return": daily.get(date), "cumulative_return": cumulative.get(date)}
        for date in sorted(daily.keys() | cumulative.keys())
    ]
    weights = report.get("experiment", {}).get("weights") or {}
    allocation = [
        {"ticker": ticker, "target_weight": weight}
        for ticker, weight in sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    ]
    evaluation = report.get("coverage", {}).get("evaluation", {})
    _metrics([
        ("Total return", percent(result.get("cumulative_return"))),
        ("Annualized volatility", percent(result.get("annualized_volatility"))),
        ("Sharpe ratio", number(result.get("sharpe_ratio"))),
        ("Maximum drawdown", percent(result.get("max_drawdown"))),
    ])

    curve_column, allocation_column = st.columns([2.4, 1])
    with curve_column, st.container(border=True):
        st.subheader("Portfolio performance" if cumulative else "Daily portfolio return")
        if evaluation.get("first_return_date") and evaluation.get("last_return_date"):
            st.caption(
                f"{evaluation['first_return_date']} – {evaluation['last_return_date']}"
                f" · {evaluation['observations']:,} sessions"
            )
        if rows and cumulative:
            figure = _series(
                "cumulative_return", [("Cumulative return", rows)],
                tickformat=".2%", fill="tozeroy",
            )
            plot(figure, key="portfolio-return-curve", height=315)
        elif rows:
            figure = go.Figure(go.Bar(
                x=[row["date"] for row in rows],
                y=[row["daily_return"] for row in rows],
                marker_color=[
                    LOSS_COLOR if row["daily_return"] is not None and row["daily_return"] < 0 else PALETTE[0]
                    for row in rows
                ],
                hovertemplate="%{x|%b %d, %Y}<br>%{y:.2%}<extra>Daily return</extra>",
            ))
            figure.update_layout(xaxis_type="date", yaxis_tickformat=".2%")
            plot(figure, key="portfolio-daily-returns", height=315)
        else:
            st.info("No portfolio return observations were reported.")

    with allocation_column, st.container(border=True):
        st.subheader("Target allocation")
        st.caption("Weights used for daily rebalancing")
        if allocation:
            figure = go.Figure(go.Pie(
                labels=[row["ticker"] for row in allocation],
                values=[row["target_weight"] for row in allocation],
                hole=0.70,
                sort=False,
                direction="clockwise",
                textinfo="none",
                hovertemplate="%{label}<br>%{value:.2%} target weight<extra></extra>",
                marker={"colors": [PALETTE[i % len(PALETTE)] for i in range(len(allocation))]},
            ))
            figure.add_annotation(
                x=0.5, y=0.5, text=f"<b>{len(allocation)}</b><br>holdings", showarrow=False,
            )
            figure.update_layout(
                legend={"orientation": "h", "x": 0.5, "xanchor": "center", "y": -0.03, "yanchor": "top"},
            )
            plot(figure, key="portfolio-target-allocation", height=315)
        else:
            st.info("No target weights were reported.")

    return {
        "portfolio-returns": rows,
        "portfolio-allocation": allocation,
        "portfolio-metrics": _summary_rows({
            key: result.get(key) for key in
            ("cumulative_return", "annualized_volatility", "sharpe_ratio", "max_drawdown")
        }),
    }


def render_backtest(report):
    """Display strategy and benchmark ledgers, signals, and costs."""
    result = report["results"]
    currency = _currency(report)
    accounts = [("Strategy", result.get("strategy") or {}), ("Buy and hold", result.get("benchmark") or {})]
    strategy = accounts[0][1].get("metrics") or {}
    benchmark = accounts[1][1].get("metrics") or {}
    _metrics([
        ("Strategy net return", percent(strategy.get("net_return"))),
        ("Buy and hold net return", percent(benchmark.get("net_return"))),
        ("Strategy drawdown", percent(strategy.get("max_drawdown"))),
        ("Strategy trades", number(strategy.get("trade_count"), digits=0)),
    ])
    equity_series = [(label, account.get("daily") or []) for label, account in accounts]
    daily = [dict(row, account=label) for label, rows in equity_series for row in rows]
    trades = [dict(row, account=label) for label, account in accounts for row in account.get("trades", [])]
    metrics = [dict(account.get("metrics") or {}, account=label) for label, account in accounts]

    with st.container(border=True):
        st.subheader("Strategy equity")
        if daily:
            figure = _series("equity", equity_series, tickformat=",.2f", y_title=f"Equity ({currency})")
            plot(figure, key="backtest-equity", height=325)
        else:
            st.info("No equity observations were reported.")

    signals = result.get("signals") or []
    signal_tab, trades_tab, metrics_tab = st.tabs(["Moving averages", "Trade ledger", "Account metrics"])
    with signal_tab:
        figure = go.Figure()
        for index, (name, key) in enumerate((("Short average", "short_sma"), ("Long average", "long_sma"))):
            if any(row.get(key) is not None for row in signals):
                figure.add_trace(_timeline(
                    signals, key, name=name, color=PALETTE[index], value_format=",.2f",
                ))
        if figure.data:
            figure.update_layout(xaxis_type="date", yaxis_title=f"Closing price ({currency})", hovermode="x unified")
            plot(figure, key="backtest-moving-averages", height=250)
        else:
            st.info("No moving-average observations were reported.")
    with trades_tab:
        if trades:
            table(trades, key="backtest-trades-table", currency=currency,
                  money_columns=("open_price", "fill_price", "fee", "slippage_cost"))
        else:
            st.info("There are no trades for the selected period.")
    with metrics_tab:
        table(metrics, key="backtest-metrics-table", currency=currency,
              percent_columns=("gross_return", "net_return", "max_drawdown", "annualized_volatility", "turnover"),
              money_columns=("total_trading_costs",))

    return {
        "backtest-equity": daily,
        "backtest-signals": signals,
        "backtest-trades": trades,
        "backtest-metrics": metrics,
    }


def _matrix_rows(matrix, value_key):
    return [
        {"ticker": ticker, "related_ticker": related_ticker, value_key: value}
        for ticker, row in matrix.items()
        for related_ticker, value in row.items()
    ]


def render_attribution(report):
    """Display signed risk contributions, correlations, and rolling estimates."""
    result = report["results"]
    concentration = result.get("concentration") or {}
    _metrics([
        ("Portfolio volatility", percent(result.get("annualized_portfolio_volatility"))),
        ("Largest allocation", percent(concentration.get("largest_weight"))),
        ("Allocation HHI", number(concentration.get("hhi"), digits=3)),
        ("Effective holdings", number(concentration.get("effective_holdings"))),
    ])
    contributions = result.get("contributions") or []
    correlation = result.get("correlation") or {}
    pairwise = result.get("pairwise_correlations") or []
    highlighted = result.get("highly_correlated_pairs") or []

    left, right = st.columns([1.35, 1])
    with left, st.container(border=True):
        st.subheader("Allocation vs. risk contribution")
        if contributions:
            tickers = [row["ticker"] for row in contributions]
            figure = go.Figure(go.Bar(
                x=tickers, y=[row["weight"] for row in contributions], name="Allocation",
                marker_color=PALETTE[1], hovertemplate="%{x}<br>%{y:.2%}<extra>Allocation</extra>",
            ))
            values = [row.get("percentage_contribution") for row in contributions]
            if any(value is not None for value in values):
                figure.add_bar(
                    x=tickers, y=values, name="Risk contribution",
                    marker_color=[LOSS_COLOR if value is not None and value < 0 else PALETTE[0] for value in values],
                    hovertemplate="%{x}<br>%{y:.2%}<extra>Risk contribution</extra>",
                )
            else:
                st.caption("The API did not report defined percentage risk contributions.")
            figure.update_layout(barmode="group", yaxis_tickformat=".0%")
            plot(figure, key="attribution-risk-contribution", height=315)
        else:
            st.info("No allocation or contribution observations were reported.")
    with right, st.container(border=True):
        st.subheader("Return correlations")
        if correlation:
            tickers = list(correlation)
            values = [[correlation[ticker].get(related) for related in tickers] for ticker in tickers]
            figure = go.Figure(go.Heatmap(
                x=tickers, y=tickers, z=values, zmin=-1, zmax=1,
                colorscale=[[0, LOSS_COLOR], [0.5, "#26364D"], [1, PALETTE[0]]],
                colorbar={"thickness": 10, "tickvals": [-1, 0, 1]},
                hoverongaps=False,
                hovertemplate="%{y} / %{x}<br>%{z:.3f}<extra>Correlation</extra>",
                texttemplate="%{z:.2f}" if len(tickers) <= 8 else None,
                xgap=2,
                ygap=2,
            ))
            figure.update_yaxes(autorange="reversed")
            plot(figure, key="attribution-correlation", height=315)
        else:
            st.info("No correlation matrix was reported.")

    rolling = result.get("rolling") or []
    rolling_volatility = [
        {"date": row["end"], "window_start": row["start"],
         "annualized_portfolio_volatility": row.get("annualized_portfolio_volatility")}
        for row in rolling
    ]
    rolling_correlations = [
        {**pair, "date": row["end"], "window_start": row["start"]}
        for row in rolling for pair in row.get("pairwise_correlations", [])
    ]
    rolling_tab, details_tab = st.tabs(["Rolling risk", "Contribution details"])
    with rolling_tab:
        if rolling_volatility:
            figure = _series(
                "annualized_portfolio_volatility",
                [("Annualized volatility", rolling_volatility)], tickformat=".0%",
            )
            plot(figure, key="attribution-rolling-volatility", height=235)
        else:
            st.info("No rolling volatility estimates were reported.")
        pairs = sorted({(row["left"], row["right"]) for row in rolling_correlations})
        if pairs:
            pair = st.selectbox(
                "Rolling correlation pair", pairs, format_func=lambda item: f"{item[0]} / {item[1]}",
                key="attribution-rolling-pair", width=300,
            )
            history = [row for row in rolling_correlations if (row["left"], row["right"]) == pair]
            figure = _series("correlation", [("Correlation", history)], tickformat=".2f")
            figure.update_yaxes(range=[-1, 1])
            plot(figure, key="attribution-rolling-correlation", height=220)
    with details_tab:
        if contributions:
            table(contributions, key="attribution-contribution-table",
                  percent_columns=("weight", "marginal_volatility", "component_volatility", "percentage_contribution"))
        if highlighted:
            st.subheader("Highly correlated pairs")
            table(highlighted, key="attribution-high-correlation-table")

    return {
        "risk-contributions": contributions,
        "risk-concentration": _summary_rows(concentration),
        "risk-covariance": _matrix_rows(result.get("covariance") or {}, "covariance"),
        "risk-correlations": _matrix_rows(correlation, "correlation"),
        "risk-highlighted-pairs": highlighted,
        "risk-pairwise-correlations": pairwise,
        "risk-rolling-volatility": rolling_volatility,
        "risk-rolling-correlations": rolling_correlations,
    }


def _stress_rows(scenarios):
    summary, observations, contributions, allocations = [], [], [], []
    for scenario in scenarios:
        for run in scenario.get("runs") or []:
            for account_name in ("portfolio", "benchmark"):
                account = run.get(account_name)
                if account is None:
                    continue
                context = {"scenario": scenario["name"], "policy": run["policy"], "account": account_name}
                summary.append(context | {
                    key: account.get(key) for key in (
                        "cumulative_return", "max_drawdown", "pnl", "starting_value", "ending_value",
                        "worst_daily_return", "worst_daily_return_date", "peak_date", "trough_date",
                        "recovery_date", "recovery_status", "peak_to_recovery_sessions", "trough_to_recovery_sessions",
                    )
                })
                observations.extend(context | row for row in account.get("daily", []))
                contributions.extend(
                    context | {"ticker": ticker, "pnl": pnl}
                    for ticker, pnl in account.get("asset_pnl", {}).items()
                )
                allocations.extend(
                    context | {"ticker": ticker, "ending_weight": weight}
                    for ticker, weight in account.get("ending_weights", {}).items()
                )
    return {
        "historical-scenario-summary": summary,
        "historical-equity-and-drawdown": observations,
        "historical-asset-pnl": contributions,
        "historical-ending-allocation": allocations,
    }


def render_historical(report):
    """Render selected historical replay and exports for all scenario results."""
    scenarios = [scenario for scenario in report["results"].get("scenarios", []) if scenario.get("runs")]
    if not scenarios:
        st.info("No historical scenario results were reported.")
        return {}
    currency = _currency(report)
    report_rows = _stress_rows(scenarios)
    by_name = {item["name"]: item for item in scenarios}
    scenario_column, policy_column = st.columns([2, 1])
    with scenario_column:
        name = st.selectbox("Scenario", list(by_name), key="historical-scenario")
    scenario = by_name[name]
    by_policy = {item["policy"]: item for item in scenario["runs"]}
    with policy_column:
        policy = st.selectbox(
            "Portfolio policy", list(by_policy), format_func=lambda item: POLICY_LABELS.get(item, item),
            key="historical-policy",
        )
    run = by_policy[policy]
    if scenario.get("description"):
        st.caption(scenario["description"])
    portfolio = run["portfolio"]
    benchmark = run.get("benchmark")
    recovery = RECOVERY_LABELS.get(portfolio.get("recovery_status"), "Unavailable")
    _metrics([
        ("Scenario return", percent(portfolio.get("cumulative_return"))),
        ("Scenario P&L", money(portfolio.get("pnl"), currency)),
        ("Maximum drawdown", percent(portfolio.get("max_drawdown"))),
        ("Recovery", recovery),
    ])

    series = [("Portfolio", portfolio.get("daily") or [])]
    if benchmark is not None:
        benchmark_ticker = report.get("experiment", {}).get("benchmark")
        label = f"Benchmark · {benchmark_ticker}" if benchmark_ticker else "Benchmark"
        series.append((label, benchmark.get("daily") or []))
    equity_column, drawdown_column = st.columns(2)
    with equity_column, st.container(border=True):
        st.subheader("Scenario equity")
        figure = _series("equity", series, tickformat=",.2f", y_title=f"Equity ({currency})")
        plot(figure, key="historical-equity-curve", height=275)
    with drawdown_column, st.container(border=True):
        st.subheader("Drawdown")
        figure = _series("drawdown", series, tickformat=".1%")
        plot(figure, key="historical-drawdown", height=275)

    asset_tab, account_tab, comparison_tab = st.tabs(["Asset P&L", "Recovery details", "All scenarios"])
    with asset_tab:
        asset_pnl = sorted((portfolio.get("asset_pnl") or {}).items(), key=lambda item: (item[1], item[0]))
        if asset_pnl:
            figure = go.Figure(go.Bar(
                x=[value for _, value in asset_pnl],
                y=[ticker for ticker, _ in asset_pnl],
                orientation="h",
                marker_color=[LOSS_COLOR if value < 0 else PALETTE[0] for _, value in asset_pnl],
                hovertemplate=f"%{{y}}<br>%{{x:,.2f}} {currency}<extra>Asset P&L</extra>",
            ))
            figure.update_layout(xaxis_tickformat=",.2f", xaxis_title=f"P&L ({currency})")
            figure.update_yaxes(autorange="reversed")
            plot(figure, key="historical-asset-pnl-chart", height=235)
        else:
            st.info("No individual asset P&L was reported.")
    with account_tab:
        rows = []
        for name, account in (("Portfolio", portfolio), ("Benchmark", benchmark)):
            if account is not None:
                rows.append({"account": name, **{
                    key: account.get(key) for key in (
                        "worst_daily_return", "worst_daily_return_date", "peak_date", "trough_date",
                        "recovery_date", "recovery_status", "peak_to_recovery_sessions", "trough_to_recovery_sessions",
                    )
                }})
        table(rows, key="historical-recovery-table", percent_columns=("worst_daily_return",))
    with comparison_tab:
        comparisons = [
            {key: row.get(key) for key in (
                "scenario", "policy", "account", "cumulative_return", "max_drawdown", "pnl", "recovery_status",
            )}
            for row in report_rows["historical-scenario-summary"]
        ]
        table(comparisons, key="historical-summary-table", percent_columns=("cumulative_return", "max_drawdown"),
              money_columns=("pnl",), currency=currency)

    return report_rows
