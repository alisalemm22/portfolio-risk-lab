"""In-memory factor stress and ETF analysis services."""

from collections import defaultdict
from typing import Annotated, Literal

import pandas as pd
from pydantic import Field, model_validator

from ..etf_exposure import WEIGHT_TOLERANCE, analyze_exposure, apply_exposure_shock
from ..factor_research import _beta_stability, _scenario_results
from ..factors import apply_factor_shock, fit_factor_model
from ..reverse_stress_research import _compare_variants, _run_variant
from .advanced_demos import advanced_demos
from .ingestion import frame, session_coverage
from .schemas import (
    Analysis,
    AnalysisRequest,
    DailyTable,
    FiniteNumber,
    Identifier,
    PositiveCapital,
    SessionDate,
    StrictModel,
    TimeSeriesRequest,
    Weights,
)


FactorUnit = Literal["decimal_return", "basis_points_change"]
CovarianceMode = Literal["correlated", "independent"]
SecurityType = Literal[
    "equity", "fund", "cash", "bond", "other_non_equity", "derivative",
    "short", "leveraged_fund", "unknown",
]
Label = Annotated[str, Field(min_length=1, max_length=160)]
SourceText = Annotated[str, Field(min_length=1, max_length=300)]
EstimationWindow = Annotated[int, Field(ge=3, le=1000)]
SensitivityWindows = Annotated[list[EstimationWindow], Field(max_length=3)]
WeightFraction = Annotated[FiniteNumber, Field(ge=0, le=1)]
EquityShock = Annotated[FiniteNumber, Field(ge=-1)]
MAX_ETF_GRAPH_WORK = 25_000
MAX_ETF_OVERLAP_WORK = 200_000


class FactorShock(StrictModel):
    value: FiniteNumber
    unit: FactorUnit


class FactorScenario(StrictModel):
    name: Label
    shocks: dict[Identifier, FactorShock] = Field(max_length=8)


class FactorModelRequest(TimeSeriesRequest):
    asset_returns: DailyTable
    factor_observations: DailyTable
    weights: Weights
    factor_units: dict[Identifier, FactorUnit] = Field(min_length=1, max_length=8)
    as_of: SessionDate
    estimation_window: EstimationWindow
    initial_capital: PositiveCapital
    sensitivity_windows: SensitivityWindows = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_factor_design(self):
        if set(self.asset_returns.columns) != set(self.weights):
            raise ValueError("Asset return columns must match portfolio weights exactly.")
        if set(self.factor_observations.columns) != set(self.factor_units):
            raise ValueError("Factor observation columns must match factor units exactly.")
        windows = [self.estimation_window, *self.sensitivity_windows]
        if len(set(windows)) != len(windows):
            raise ValueError("Estimation and sensitivity windows must be distinct.")
        minimum = len(self.factor_units) + 2
        if min(windows) < minimum:
            raise ValueError(f"Each fit requires at least {minimum} observations.")
        return self


def _unique_names(scenarios):
    names = [scenario.name for scenario in scenarios]
    if any(not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("Scenario names must be nonempty and unique.")


class FactorRequest(FactorModelRequest):
    scenarios: list[FactorScenario] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_shocks(self):
        _unique_names(self.scenarios)
        for scenario in self.scenarios:
            for factor, shock in scenario.shocks.items():
                if self.factor_units.get(factor) != shock.unit:
                    raise ValueError(f"Shock {factor} must use the unit declared for that factor.")
        return self


class FactorBound(StrictModel):
    unit: FactorUnit
    min: FiniteNumber | None = None
    max: FiniteNumber | None = None
    fixed: FiniteNumber | None = None
    direction: Literal["both", "nonpositive", "nonnegative", "unchanged"] = "both"
    kind: Literal["absolute_return", "relative_spread", "rate_change"] | None = None


FactorBounds = Annotated[dict[Identifier, FactorBound], Field(max_length=8)]


class BoundScenario(StrictModel):
    name: Label
    factor_bounds: FactorBounds


class TargetLoss(StrictModel):
    value: PositiveCapital
    unit: Literal["fraction", "currency"]


class ReverseRequest(FactorModelRequest):
    target_losses: list[TargetLoss] = Field(min_length=1, max_length=8)
    factor_bounds: FactorBounds = Field(default_factory=dict)
    covariance_assumption: CovarianceMode = "correlated"
    bound_scenarios: list[BoundScenario] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def validate_reverse_design(self):
        _unique_names(self.bound_scenarios)
        for specification in [self.factor_bounds, *(case.factor_bounds for case in self.bound_scenarios)]:
            for factor, bounds in specification.items():
                if self.factor_units.get(factor) != bounds.unit:
                    raise ValueError(f"Bounds for {factor} must use the unit declared for that factor.")
        for target in self.target_losses:
            limit = self.initial_capital if target.unit == "currency" else 1
            if target.value > limit:
                raise ValueError("Target loss cannot exceed the initial capital.")
        return self


class SecurityDefinition(StrictModel):
    ticker: Identifier | None = None
    security_type: SecurityType
    issuer_id: Identifier | None = None
    issuer_name: Label | None = None
    sector: Label | None = None
    industry: Label | None = None


class Holding(SecurityDefinition):
    fund_id: Identifier
    fund_ticker: Identifier
    security_id: Identifier
    weight: FiniteNumber
    effective_date: SessionDate
    publication_date: SessionDate | None = None
    source: SourceText
    provenance: SourceText


class ETFExposureRequest(AnalysisRequest):
    weights: Weights
    securities: dict[Identifier, SecurityDefinition] = Field(min_length=1, max_length=5000)
    holdings: list[Holding] = Field(default_factory=list, max_length=5000)
    as_of: SessionDate
    max_depth: int = Field(default=4, ge=1, le=5)
    max_age_days: int = Field(default=90, ge=0, le=3650)
    allow_unknown_publication: bool = False

    @model_validator(mode="after")
    def validate_positions(self):
        if set(self.weights) - set(self.securities):
            raise ValueError("Each portfolio position needs security metadata.")
        return self


class ETFShockScenario(StrictModel):
    name: Label
    initial_capital: PositiveCapital
    issuer_shocks: dict[Identifier, EquityShock] = Field(default_factory=dict, max_length=24)
    sector_shocks: dict[Label, EquityShock] = Field(default_factory=dict, max_length=24)
    min_known_coverage: WeightFraction = 0.9


class ETFShockRequest(ETFExposureRequest):
    scenarios: list[ETFShockScenario] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_scenarios(self):
        _unique_names(self.scenarios)
        return self


FACTOR_ASSUMPTIONS = {
    "estimator": "daily_ordinary_least_squares_with_intercept",
    "asset_returns": "daily_close_to_close_simple_decimal_returns",
    "factor_availability": "inputs_assumed_available_by_their_labeled_session_close",
    "shock_horizon": "single_period_incremental_linear_impact",
    "baseline_intercept_and_residual_excluded_from_shock": True,
    "currency_conversion": False,
}
FACTOR_SOURCES = ("api/advanced.py", "factor_research.py", "factors.py", "portfolio.py", "strategy.py")
ETF_ASSUMPTIONS = {
    "exposure_basis": "absolute_weights_of_portfolio_capital",
    "partial_snapshot_weights_are_not_normalized": True,
    "overlap": "sum_of_minimum_shared_equity_issuer_weights",
    "publication_cutoff": "through_the_as_of_calendar_date",
    "weight_reconciliation_absolute_tolerance": WEIGHT_TOLERANCE,
    "currency_conversion": False,
}


def _fit_models(request):
    assets, observations = frame(request.asset_returns), frame(request.factor_observations)
    cutoff = pd.Timestamp(request.as_of)
    coverage = {
        label: session_coverage(table.index[table.index <= cutoff], request.session_calendar, end=request.as_of)
        for label, table in (("asset_returns", assets), ("factor_observations", observations))
    }
    model_by_window = {
        window: fit_factor_model(
            assets, observations, request.weights, factor_units=request.factor_units,
            as_of=request.as_of, estimation_window=window,
        )
        for window in [request.estimation_window, *request.sensitivity_windows]
    }
    coverage["estimation"] = model_by_window[request.estimation_window]["estimation"]
    return model_by_window, coverage


def _factor_warnings(models, coverage):
    warnings = ["Linear single-period factor impacts are conditional scenarios."]
    if any(model["diagnostics"]["high_multicollinearity"] for model in models.values()):
        warnings.append("One or more fits have high factor multicollinearity.")
    if any(coverage[label]["status"] == "unverified" for label in ("asset_returns", "factor_observations")):
        warnings.append("Expected trading-session coverage was not verified.")
    return warnings


def factors(request: FactorRequest) -> Analysis:
    models, coverage = _fit_models(request)
    model = models[request.estimation_window]
    scenarios = [scenario.model_dump() for scenario in request.scenarios]
    results = _scenario_results(model, scenarios, request.initial_capital)
    other_windows = [{
        "estimation_window": window,
        "estimation": models[window]["estimation"],
        "portfolio_betas": models[window]["portfolio_betas"],
        "asset_betas": {ticker: fit["betas"] for ticker, fit in models[window]["asset_models"].items()},
        "scenario_impacts": _scenario_results(models[window], scenarios, request.initial_capital),
    } for window in request.sensitivity_windows]
    warnings = _factor_warnings(models, coverage)
    all_scenarios = results + [case for window in other_windows for case in window["scenario_impacts"]]
    if any(scenario["domain_flags"] for scenario in all_scenarios):
        warnings.append("Some forward shocks extrapolate beyond the fitted range or the modeled return domain.")
    return Analysis(
        results={
            "model": model,
            "scenarios": results,
            "sensitivity": {
                "windows": other_windows,
                "portfolio_beta_stability": _beta_stability([fit["portfolio_betas"] for fit in models.values()]),
                "asset_beta_stability": {
                    ticker: _beta_stability([fit["asset_models"][ticker]["betas"] for fit in models.values()])
                    for ticker in model["asset_models"]
                },
            },
        },
        assumptions=FACTOR_ASSUMPTIONS.copy(),
        coverage=coverage,
        warnings=warnings,
        sources=FACTOR_SOURCES,
    )


def reverse(request: ReverseRequest) -> Analysis:
    models, coverage = _fit_models(request)
    model = models[request.estimation_window]
    config = {"initial_capital": request.initial_capital,
              "target_losses": [target.model_dump() for target in request.target_losses]}

    def variant(window, bounds, name, kind, covariance):
        return _run_variant(
            config, models[window], window,
            {key: bound.model_dump(exclude_none=True, exclude_defaults=True) for key, bound in bounds.items()},
            name=name, kind=kind, covariance_assumption=covariance,
        )

    primary = request.covariance_assumption
    alternative = "independent" if primary == "correlated" else "correlated"
    variants = [
        variant(request.estimation_window, request.factor_bounds, "Primary", "primary", primary),
        variant(request.estimation_window, request.factor_bounds, f"{alternative.title()} covariance",
                f"{alternative}_covariance", alternative),
    ]
    for window in request.sensitivity_windows:
        variants.append(variant(window, request.factor_bounds, f"Window: {window} sessions", "estimation_window", primary))
    for bounds in request.bound_scenarios:
        variants.append(variant(request.estimation_window, bounds.factor_bounds,
                                f"Bounds: {bounds.name}", "bounds", primary))
    warnings = _factor_warnings(models, coverage)
    if any(outcome["status"] != "success" for item in variants for outcome in item["outcomes"]):
        warnings.append("One or more thresholds are infeasible or encountered numerical solver failures.")
    if any(outcome["solution"] and outcome["solution"]["forward"]["domain_flags"]
           for item in variants for outcome in item["outcomes"]):
        warnings.append("One or more fitted shocks extrapolate beyond the estimation data.")
    return Analysis(
        results={"model": model, "variants": variants, "sensitivity": _compare_variants(variants, model)},
        assumptions=FACTOR_ASSUMPTIONS | {
            "shock_magnitude": "mahalanobis_distance_not_a_probability",
            "asset_return_floor": -1,
            "sensitivity_design": "one_input_axis_at_a_time_relative_to_primary",
        },
        coverage=coverage,
        warnings=warnings,
        sources=(*FACTOR_SOURCES, "reverse_stress.py", "reverse_stress_research.py"),
    )


def _limit_expansion(request):
    # Count a conservative expansion bound over all potentially eligible edges.
    # The full walk is capped even when a dense DAG revisits the same fund.
    children = defaultdict(set)
    for row in request.holdings:
        published = row.publication_date
        if (row.effective_date <= request.as_of
                and (published <= request.as_of if published is not None else request.allow_unknown_publication)):
            children[row.fund_id].add(row.security_id)
    counts = {}
    for _ in range(request.max_depth):
        counts = {
            fund: min(MAX_ETF_GRAPH_WORK + 1, 1 + sum(counts.get(child, 1) for child in holdings))
            for fund, holdings in children.items()
        }
    roots = [security for security, weight in request.weights.items() if weight]
    expansion = sum(counts.get(root, 1) for root in roots)
    fund_count = sum(request.securities[root].security_type in ("fund", "leveraged_fund") for root in roots)
    if expansion > MAX_ETF_GRAPH_WORK or expansion * fund_count > MAX_ETF_OVERLAP_WORK:
        raise ValueError("ETF holdings graph exceeds the analysis work limit. Submit a smaller fund graph.")


def _exposure(request):
    _limit_expansion(request)
    exposure = analyze_exposure(
        request.weights, {key: value.model_dump() for key, value in request.securities.items()},
        [row.model_dump() for row in request.holdings], as_of=request.as_of,
        max_depth=request.max_depth, max_age_days=request.max_age_days,
        allow_unknown_publication=request.allow_unknown_publication,
    )
    coverage = exposure["coverage"] | {
        "as_of": request.as_of,
        "fund_coverage": exposure["fund_coverage"],
        "publication_date_rule_satisfied": exposure["point_in_time"],
        "historical_security_mapping_verified": False,
    }
    warnings = ["Security metadata and historical issuer mapping are taken from the submitted data."]
    if coverage["unresolved"] > WEIGHT_TOLERANCE:
        warnings.append("Unresolved allocation remains. Incomplete overlap is a lower bound or unavailable.")
    if not coverage["publication_date_rule_satisfied"]:
        warnings.append("Some selected holdings have unverified publication dates.")
    return exposure, coverage, warnings


def etf_exposure(request: ETFExposureRequest) -> Analysis:
    exposure, coverage, warnings = _exposure(request)
    return Analysis(
        results={"exposure": exposure},
        assumptions=ETF_ASSUMPTIONS.copy(),
        coverage=coverage,
        warnings=warnings,
        sources=("api/advanced.py", "etf_exposure.py"),
    )


def etf_shocks(request: ETFShockRequest) -> Analysis:
    exposure, coverage, warnings = _exposure(request)
    scenarios = [{
        "name": scenario.name,
        **apply_exposure_shock(exposure, **scenario.model_dump(exclude={"name"})),
    } for scenario in request.scenarios]
    if any(scenario["portfolio_pnl"] is None for scenario in scenarios):
        warnings.append("Full portfolio P&L is unavailable where exposures remain unmodeled.")
    return Analysis(
        results={"exposure": exposure, "scenarios": scenarios},
        assumptions=ETF_ASSUMPTIONS | {
            "shock_returns": "single_period_simple_decimal_returns",
            "shock_precedence": "issuer_overrides_sector",
            "known_non_equity_shock": "held_unchanged_in_equity_only_scenarios",
        },
        coverage=coverage,
        warnings=warnings,
        sources=("api/advanced.py", "etf_exposure.py"),
    )
