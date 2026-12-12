"""Resolve long-only holdings into issuer exposures without filling disclosure gaps."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from itertools import combinations_with_replacement
import math
from numbers import Integral, Real


WEIGHT_TOLERANCE = 1e-9
NON_EQUITY_TYPES = {"cash", "bond", "other_non_equity"}
SECURITY_TYPES = NON_EQUITY_TYPES | {
    "equity", "fund", "derivative", "short", "leveraged_fund", "unknown",
}
SECURITY_FIELDS = ("ticker", "security_type", "issuer_id", "issuer_name", "sector", "industry")


@dataclass(frozen=True)
class _Allocation:
    kind: str
    label: str
    weight: float
    path: tuple


def _text(value, label, *, required=False):
    if value is None or value == "":
        if required:
            raise ValueError(f"{label} is required.")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be nonempty text.")
    return value.strip()


def _date(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must use YYYY-MM-DD.")
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError(f"{name} must use YYYY-MM-DD.")
    return result


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a finite number.")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be a finite number.") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    return number


def _merge_metadata(destination, identifier, fields, label):
    record = destination.setdefault(identifier, {})
    for field, value in fields.items():
        if value is not None:
            if field in record and record[field] != value:
                raise ValueError(f"Contradictory {label} {identifier}: {field}.")
            record[field] = value


def _register(securities, issuers, security_id, row):
    fields = {field: _text(row.get(field), field, required=field == "security_type")
              for field in SECURITY_FIELDS}
    for field in ("sector", "industry"):
        if fields[field] and fields[field].casefold() == "unknown":
            fields[field] = None
    if fields["security_type"] not in SECURITY_TYPES:
        raise ValueError(f"Unsupported security type for {security_id}: {fields['security_type']}.")
    _merge_metadata(securities, security_id, fields, "security identifier")
    issuer_id = fields["issuer_id"]
    if issuer_id:
        _merge_metadata(issuers, issuer_id, {
            field: fields[field] for field in ("issuer_name", "sector", "industry")
        }, "issuer identifier")


def _snapshots(holdings):
    snapshots = defaultdict(lambda: defaultdict(list))
    for row in holdings:
        if not isinstance(row, Mapping):
            raise ValueError("Holdings must be rows with named fields.")
        fund = _text(row.get("fund_id"), "Fund identifier", required=True)
        effective = _date(row.get("effective_date"), "Holdings effective date")
        value = row.get("publication_date")
        published = _date(value, "Holdings publication date") if value not in (None, "") else None
        if published is not None and published < effective:
            raise ValueError(f"Publication date precedes effective date for {fund}.")
        snapshots[fund][(effective, published)].append(row)
    return snapshots


def _select_snapshot(snapshots, fund, cutoff, max_age_days, allow_unknown):
    available = snapshots.get(fund, {})
    candidates = [
        (effective, published) for effective, published in available
        if effective <= cutoff and (published <= cutoff if published is not None else allow_unknown)
    ]
    if not candidates:
        reason = "missing_snapshot"
        if available:
            if all(effective > cutoff for effective, _ in available):
                reason = "future_effective_date"
            else:
                reason = "publication_unavailable_as_of"
        return None, None, reason
    effective, published = max(candidates, key=lambda key: (key[0], key[1] or date.min))
    rows = available[effective, published]
    sources = {_text(row.get("source"), "Holdings source", required=True) for row in rows}
    provenance = {_text(row.get("provenance"), "Holdings provenance", required=True) for row in rows}
    tickers = {_text(row.get("fund_ticker"), "Fund ticker", required=True) for row in rows}
    if max(len(sources), len(provenance), len(tickers)) != 1:
        raise ValueError(f"Contradictory snapshot metadata for {fund} on {effective}.")
    age = (cutoff - effective).days
    info = {
        "fund_id": fund,
        "ticker": next(iter(tickers)),
        "effective_date": effective.isoformat(),
        "publication_date": published.isoformat() if published else None,
        "source": next(iter(sources)),
        "provenance": next(iter(provenance)),
        "age_days": age,
        "status": "stale" if age > max_age_days else "selected",
    }
    return rows, info, "stale_snapshot" if age > max_age_days else None


def _holding_weights(rows, fund):
    by_security = {}
    for row in rows:
        security = _text(row.get("security_id"), "Underlying security identifier", required=True)
        if security in by_security:
            raise ValueError(f"Duplicate security identifier {security} in {fund} snapshot.")
        weight = row.get("weight")
        if isinstance(weight, str):
            try:
                weight = float(weight)
            except ValueError as error:
                raise ValueError(f"Holding weight for {security} must be a decimal fraction.") from error
        weight = _number(weight, f"Holding weight for {security}")
        by_security[security] = (weight, row)
    return by_security


def _coverage(equity, non_equity, unresolved):
    identified = math.fsum(equity.values())
    other = math.fsum(non_equity.values())
    missing = math.fsum(row["weight"] for row in unresolved)
    return {
        "identified_equity": identified,
        "non_equity": other,
        "unresolved": missing,
        "total": math.fsum((identified, other, missing)),
    }


def _concentration(weights, *, effective=True):
    ordered = sorted(weights, reverse=True)
    hhi = math.fsum(weight ** 2 for weight in ordered)
    return {
        "largest": ordered[0] if ordered else 0.0,
        "top_five": math.fsum(ordered[:5]),
        "top_ten": math.fsum(ordered[:10]),
        "hhi": hhi,
        "effective_holdings": 1 / hhi if effective and hhi else None,
    }


def _fund_overlaps(funds, fund_details, weights, total_exposure):
    matrix = {fund: {} for fund in funds}
    statuses = {fund: {} for fund in funds}
    pairs = []
    for left, right in combinations_with_replacement(funds, 2):
        left_exposure, right_exposure = funds[left], funds[right]
        shared = [{
            "issuer_id": issuer,
            "left_weight": left_exposure[issuer],
            "right_weight": right_exposure[issuer],
            "shared_weight": min(left_exposure[issuer], right_exposure[issuer]),
            "combined_portfolio_exposure": weights[left] * left_exposure[issuer] + (
                weights[right] * right_exposure[issuer] if right != left else 0.0
            ),
            "total_portfolio_exposure": total_exposure[issuer],
        } for issuer in sorted(left_exposure.keys() & right_exposure.keys())]
        shared.sort(key=lambda row: (-row["shared_weight"], row["issuer_id"]))
        incomplete = any(fund_details[fund]["unresolved"] > WEIGHT_TOLERANCE for fund in (left, right))
        unavailable = any(fund_details[fund]["unresolved"] >= 1 - WEIGHT_TOLERANCE for fund in (left, right))
        status = "unavailable" if unavailable else "observed_lower_bound" if incomplete else "exact"
        overlap = None if unavailable else math.fsum(row["shared_weight"] for row in shared)
        matrix[left][right] = matrix[right][left] = overlap
        statuses[left][right] = statuses[right][left] = status
        if left != right:
            pairs.append({"left": left, "right": right, "overlap": overlap,
                          "status": status, "shared_issuers": shared})
    return pairs, matrix, statuses


def analyze_exposure(
    weights, securities, holdings, *, as_of, max_depth=4, max_age_days=90,
    allow_unknown_publication=False,
):
    """Calculate issuer exposures for a dated, fully invested portfolio."""
    cutoff = _date(as_of, "Analysis as-of date")
    if (isinstance(max_depth, bool) or not isinstance(max_depth, Integral) or not 1 <= max_depth <= 32):
        raise ValueError("Maximum fund depth must be an integer from 1 to 32.")
    if isinstance(max_age_days, bool) or not isinstance(max_age_days, Integral) or max_age_days < 0:
        raise ValueError("Maximum snapshot age must be a non-negative integer.")
    if not isinstance(allow_unknown_publication, bool):
        raise ValueError("allow_unknown_publication must be a boolean.")
    if not isinstance(weights, Mapping) or not weights or not isinstance(securities, Mapping):
        raise ValueError("Provide portfolio weights and a security directory.")
    if any(not isinstance(key, str) or not key.strip() for key in (*weights, *securities)):
        raise ValueError("Portfolio security identifiers must be nonempty strings.")
    positions = {key: _number(weights[key], f"Portfolio weight for {key}") for key in sorted(weights)}
    if any(weight < 0 or weight > 1 for weight in positions.values()) or not math.isclose(
        math.fsum(positions.values()), 1, abs_tol=WEIGHT_TOLERANCE, rel_tol=0,
    ):
        raise ValueError("Portfolio weights must be non-negative decimal fractions summing to 1.")
    if set(positions) - set(securities):
        raise ValueError("Each portfolio position must have a security definition.")

    catalog, issuer_catalog = {}, {}
    for security, row in sorted(securities.items()):
        if not isinstance(row, Mapping):
            raise ValueError(f"Security {security} must have named metadata fields.")
        _register(catalog, issuer_catalog, security, row)
    if not isinstance(holdings, (list, tuple)):
        raise ValueError("Holdings must be a list of snapshot rows.")
    snapshots = _snapshots(holdings)
    selected = {}

    def expand(security, weight, path, used):
        kind = catalog[security]["security_type"]
        current = (*path, security)
        if kind == "equity":
            return [_Allocation("equity", security, weight, current)]
        if kind in NON_EQUITY_TYPES:
            return [_Allocation("non_equity", kind, weight, current)]
        if kind != "fund":
            return [_Allocation("unresolved", f"unsupported_{kind}", weight, current)]
        if security in path:
            return [_Allocation("unresolved", "fund_cycle", weight, current)]
        if len(path) >= max_depth:
            return [_Allocation("unresolved", "max_depth", weight, current)]
        if security not in selected:
            selected[security] = _select_snapshot(snapshots, security, cutoff, max_age_days,
                                                  allow_unknown_publication)
        rows, info, reason = selected[security]
        if info:
            used[security] = info
        if reason:
            return [_Allocation("unresolved", reason, weight, current)]
        _merge_metadata(catalog, security, {"ticker": info["ticker"]}, "security identifier")
        children = _holding_weights(rows, security)
        if any(child_weight < 0 for child_weight, _ in children.values()):
            return [_Allocation("unresolved", "signed_or_short_fund", weight, current)]
        if any(child_weight > 1 for child_weight, _ in children.values()):
            raise ValueError(f"An individual holding weight for {security} cannot exceed 100%.")
        disclosed = math.fsum(child_weight for child_weight, _ in children.values())
        if disclosed > 1 + WEIGHT_TOLERANCE:
            raise ValueError(f"Holdings weights for {security} exceed 100%; use a valid snapshot or declare a leveraged fund.")
        output = []
        for child, (child_weight, row) in sorted(children.items()):
            _register(catalog, issuer_catalog, child, row)
            if child_weight:
                output.extend(expand(child, weight * child_weight, current, used))
        if disclosed < 1:
            output.append(_Allocation("unresolved", "undisclosed_weight", weight * (1 - disclosed), current))
        return output

    # Keep unit-weight leaves until known security metadata from all selected
    # snapshots can be reconciled. A reliable mapping from another held fund
    # may identify an otherwise unlabeled share class of the same security.
    roots = {}
    for security, weight in positions.items():
        if weight:
            used = {}
            roots[security] = (expand(security, 1.0, (), used), used)

    direct, indirect, by_fund, fund_details = defaultdict(float), defaultdict(float), {}, {}
    non_equity, unresolved = defaultdict(float), []
    actual_unknown_publication = False
    for root, (parts, used) in roots.items():
        is_fund = catalog[root]["security_type"] in {"fund", "leveraged_fund"}
        identified, other, unknown = defaultdict(float), defaultdict(float), []
        for part in parts:
            if part.kind == "non_equity":
                other[part.label] += part.weight
            else:
                issuer = catalog[part.label].get("issuer_id") if part.kind == "equity" else None
                if issuer:
                    identified[issuer] += part.weight
                else:
                    reason = "unknown_issuer" if part.kind == "equity" else part.label
                    unknown.append({"fund_id": root if is_fund else None, "reason": reason,
                                    "weight": part.weight, "path": list(part.path)})
        if not math.isclose(_coverage(identified, other, unknown)["total"], 1,
                            abs_tol=WEIGHT_TOLERANCE, rel_tol=0):
            raise ValueError(f"Exposure failed to reconcile for {root}.")
        weight = positions[root]
        for issuer, fraction in sorted(identified.items()):
            (indirect if is_fund else direct)[issuer] += weight * fraction
        for kind, fraction in other.items():
            non_equity[kind] += fraction * weight
        unresolved.extend({**row, "weight": row["weight"] * weight} for row in unknown)
        if is_fund:
            by_fund[root] = dict(identified)
            coverage = _coverage(identified, other, unknown)
            fund_details[root] = {
                "fund_id": root,
                "ticker": catalog[root].get("ticker"),
                "portfolio_weight": weight,
                **coverage,
                "status": "unavailable" if coverage["unresolved"] >= 1 - WEIGHT_TOLERANCE
                else "partial" if coverage["unresolved"] > WEIGHT_TOLERANCE else "complete",
                "snapshots": [used[key] for key in sorted(used)],
            }
            actual_unknown_publication |= any(
                info["publication_date"] is None and info["status"] == "selected" for info in used.values()
            )

    totals = {issuer: direct.get(issuer, 0) + indirect.get(issuer, 0) for issuer in sorted(direct.keys() | indirect.keys())}
    coverage = _coverage(totals, non_equity, unresolved)
    if not math.isclose(coverage["total"], math.fsum(positions.values()), abs_tol=WEIGHT_TOLERANCE, rel_tol=0):
        raise ValueError("Identified, unresolved and non-equity weights failed to reconcile.")
    issuer_rows, sectors, industries = [], defaultdict(float), defaultdict(float)
    for issuer, total in sorted(totals.items(), key=lambda item: (-item[1], item[0])):
        meta = issuer_catalog.get(issuer, {})
        sector, industry = meta.get("sector"), meta.get("industry")
        sectors[sector or "Unknown"] += total
        industries[industry or "Unknown"] += total
        issuer_rows.append({
            "issuer_id": issuer, "issuer_name": meta.get("issuer_name"), "sector": sector, "industry": industry,
            "direct": direct.get(issuer, 0.0), "indirect": indirect.get(issuer, 0.0), "total": total,
            "fund_contributions": {fund: positions[fund] * assets[issuer]
                                   for fund, assets in by_fund.items() if issuer in assets},
        })
    pairs, matrix, statuses = _fund_overlaps(by_fund, fund_details, positions, totals)
    complete_equity = math.isclose(coverage["identified_equity"], 1, abs_tol=WEIGHT_TOLERANCE, rel_tol=0)
    return {
        "as_of": as_of,
        "point_in_time": not actual_unknown_publication,
        "positions": [{"security_id": key, "ticker": catalog[key].get("ticker"), "weight": value}
                      for key, value in positions.items()],
        "coverage": coverage,
        "issuers": issuer_rows,
        "fund_coverage": list(fund_details.values()),
        "unresolved": unresolved,
        "non_equity": [{"security_type": kind, "weight": weight} for kind, weight in sorted(non_equity.items())],
        "sectors": dict(sorted(sectors.items())),
        "industries": dict(sorted(industries.items())),
        "ticker_concentration": _concentration(positions.values()),
        "issuer_concentration": _concentration(totals.values(), effective=complete_equity) | {
            "status": "exact" if coverage["unresolved"] <= WEIGHT_TOLERANCE else "lower_bound",
        },
        "fund_overlap": pairs,
        "overlap_matrix": matrix,
        "overlap_status_matrix": statuses,
        "direct_fund_overlap": [
            {"fund_id": fund, "issuer_id": issuer, "direct": direct[issuer],
             "indirect": positions[fund] * assets[issuer], "total": direct[issuer] + positions[fund] * assets[issuer],
             "total_portfolio_exposure": totals[issuer]}
            for fund, assets in by_fund.items() for issuer in sorted(assets.keys() & direct.keys())
        ],
    }


def apply_exposure_shock(
    report, *, initial_capital, issuer_shocks=None, sector_shocks=None, min_known_coverage=0.9,
):
    """Apply one simple equity return shock per issuer, leaving unknowns unmodeled."""
    capital = _number(initial_capital, "Initial capital")
    minimum = _number(min_known_coverage, "Minimum known coverage")
    if capital <= 0 or not 0 <= minimum <= 1:
        raise ValueError("Initial capital must be positive and minimum known coverage must be between 0 and 1.")
    issuers = report["issuers"]

    def shocks_for(shocks, known, label):
        if shocks is None:
            return {}
        if not isinstance(shocks, Mapping) or set(shocks) - known:
            raise ValueError(f"{label} shocks must specify known, identified targets.")
        normalized = {key: _number(value, f"{label} shock for {key}") for key, value in shocks.items()}
        if any(value < -1 for value in normalized.values()):
            raise ValueError(f"{label} equity return shocks cannot imply losses below -100%.")
        return normalized

    issuer_shocks = shocks_for(issuer_shocks, {row["issuer_id"] for row in issuers}, "Issuer")
    sector_shocks = shocks_for(sector_shocks, {row["sector"] for row in issuers if row["sector"]}, "Sector")
    unclassified = math.fsum(
        row["total"] for row in issuers if sector_shocks and not row["sector"] and row["issuer_id"] not in issuer_shocks
    )
    unknown = report["coverage"]["unresolved"] + unclassified
    known = report["coverage"]["total"] - unknown
    if known + WEIGHT_TOLERANCE < minimum:
        raise ValueError("Insufficient known coverage for requested equity shock.")
    impacts, detail = {}, []
    for row in issuers:
        issuer, sector = row["issuer_id"], row["sector"]
        if issuer in issuer_shocks:
            rate = issuer_shocks[issuer]
            source = "issuer"
        elif sector in sector_shocks:
            rate = sector_shocks[sector]
            source = "sector"
        else:
            continue
        direct_pnl = capital * row["direct"] * rate
        indirect_pnl = capital * row["indirect"] * rate
        impacts[issuer] = direct_pnl + indirect_pnl
        detail.append({
            "issuer_id": issuer, "weight": row["total"], "shock_source": source, "return_shock": rate,
            "direct_pnl": direct_pnl, "indirect_pnl": indirect_pnl, "pnl": impacts[issuer],
        })
    pnl = math.fsum(impacts.values())
    ending_value = capital + pnl
    if not math.isfinite(pnl) or not math.isfinite(ending_value):
        raise ValueError("Scenario P&L exceeds supported numerical precision.")
    return {
        "initial_capital": capital,
        "issuer_pnl": impacts,
        "issuer_impacts": detail,
        "pnl_on_identified_exposures": pnl,
        "portfolio_pnl": None if unknown > WEIGHT_TOLERANCE else pnl,
        "ending_value": None if unknown > WEIGHT_TOLERANCE else ending_value,
        "known_coverage": known,
        "identified_equity_coverage": report["coverage"]["identified_equity"] - unclassified,
        "unmodeled_weight": unknown,
    }
