#!/usr/bin/env bash
# Exercise the public research CLIs on bundled data only.
set -euo pipefail

if [[ $# -ne 1 || -e $1 ]]; then
    printf 'Usage: bash scripts/reproduce_offline.sh NEW_REPORT_DIRECTORY\n' >&2
    exit 2
fi

mkdir -p "$1"
reports=$(cd "$1" && pwd)
fixtures=tests/fixtures
export MPLBACKEND=Agg
python -m src.research "$fixtures/portfolio_v1.json" > "$reports/portfolio.json"
python -m src.strategy_research "$fixtures/strategy_v1.json" > "$reports/strategy.json"
python -m src.reliability_research development "$fixtures/reliability_v1.json" --output "$reports/development.json"
python -m src.reliability_research holdout "$fixtures/reliability_v1.json" \
    "$reports/development.json" "$fixtures/reliability_v1_holdout.csv" --output "$reports/holdout.json"
python -m src.attribution_research "$fixtures/attribution_v1.json" --output "$reports/attribution.json"
python -m src.stress_research "$fixtures/stress_v1.json" --output "$reports/stress.json"
python -m src.factor_research "$fixtures/factor_v1.json" --output "$reports/factors.json"
python -m src.reverse_stress_research "$fixtures/reverse_stress_v1.json" --output "$reports/reverse.json"
python -m src.etf_research "$fixtures/etf_v1.json" --output "$reports/etf.json"
printf 'Reproduced nine JSON reports in %s\n' "$reports"
