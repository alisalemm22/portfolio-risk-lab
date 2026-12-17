"""Bounded offline dashboard imports, validation and report exports."""

from collections.abc import Mapping
import csv
import io
import json
import math
from pathlib import Path
import re
import unicodedata

from pydantic import TypeAdapter, ValidationError

from ..api.advanced import ETFExposureRequest, ETFShockRequest, FactorRequest, Holding, ReverseRequest
from ..api.advanced_demos import advanced_demos
from ..api.errors import MAX_JSON_DEPTH
from ..api.ingestion import canonical_bytes
from ..api.market import AttributionRequest, HistoricalStressRequest, PortfolioRequest, market_demos
from ..api.schemas import Calendar, DailyTable, MAX_CALENDAR_SESSIONS, MAX_OBSERVATIONS, MAX_SERIES
from ..api.settings import MAX_BODY_BYTES
from ..api.strategies import (
    BacktestRequest,
    DevelopmentRequest,
    HoldoutRequest,
    strategy_demos,
    strategy_holdout_demo_prices,
)
from ..etf_research import HOLDINGS_FIELDS, read_holdings_snapshot
from ..research_inputs import decode_json


MAX_UPLOAD_BYTES = MAX_BODY_BYTES
MAX_HOLDINGS_ROWS = 5000
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
REQUEST_MODELS = {
    "/portfolio": PortfolioRequest,
    "/strategy/backtest": BacktestRequest,
    "/strategy/walk-forward/development": DevelopmentRequest,
    "/strategy/walk-forward/holdout": HoldoutRequest,
    "/risk/attribution": AttributionRequest,
    "/stress/historical": HistoricalStressRequest,
    "/stress/factors": FactorRequest,
    "/stress/reverse": ReverseRequest,
    "/etf/exposure": ETFExposureRequest,
    "/etf/shocks": ETFShockRequest,
}


def _csv_rows(data, *, rows_limit, columns_limit):
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if (not header or len(header) > columns_limit or len(set(header)) != len(header)
            or any(not field.strip() for field in header)):
        raise ValueError("CSV headers must be present, unique and within the column limit.")
    rows = []
    for row in reader:
        if len(rows) >= rows_limit:
            raise ValueError("The CSV exceeds its row limit.")
        if len(row) != len(header):
            raise ValueError("Each CSV row must have exactly one value per header.")
        rows.append(row)
    if not rows:
        raise ValueError("The CSV must include at least one data row.")
    return header, rows


def _numeric_cell(value):
    if not value.strip():
        return None
    try:
        number = float(value)
    except ValueError as error:
        raise ValueError("CSV observation cells must be finite numbers or blank.") from error
    if not math.isfinite(number):
        raise ValueError("CSV observation cells must be finite numbers or blank.")
    return number


def _table(data):
    header, rows = _csv_rows(data, rows_limit=MAX_OBSERVATIONS, columns_limit=MAX_SERIES + 1)
    if header[0] != "Date" or len(header) < 2:
        raise ValueError("A table CSV needs a Date column followed by named numeric columns.")
    columns = {name: [] for name in header[1:]}
    dates = []
    for row in rows:
        dates.append(row[0])
        for name, value in zip(columns, row[1:], strict=True):
            columns[name].append(_numeric_cell(value))
    return DailyTable.model_validate({"dates": dates, "columns": columns}).model_dump(mode="json")


def _calendar(data):
    header, rows = _csv_rows(data, rows_limit=MAX_CALENDAR_SESSIONS, columns_limit=1)
    if header != ["Date"]:
        raise ValueError("A session calendar needs one column with the Date header.")
    return TypeAdapter(Calendar).validate_python([row[0] for row in rows], strict=True)


def _holdings(data):
    _csv_rows(data, rows_limit=MAX_HOLDINGS_ROWS, columns_limit=len(HOLDINGS_FIELDS))
    optional = ("ticker", "issuer_id", "issuer_name", "sector", "industry", "publication_date")
    rows = [row | {key: row[key] or None for key in optional} for row in read_holdings_snapshot(data)]
    return _holding_records(rows)


def _holding_records(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_HOLDINGS_ROWS:
        raise ValueError("Provide a nonempty holdings list within the row limit.")
    positions, observed = [], set()
    for row in rows:
        record = Holding.model_validate(row).model_dump(mode="json")
        key = tuple(record[name] for name in ("fund_id", "effective_date", "publication_date", "security_id"))
        if key in observed:
            raise ValueError("A holding security is duplicated within a fund snapshot.")
        observed.add(key)
        positions.append(record)
    return positions


def _json_upload(data):
    try:
        value = decode_json(data.decode("utf-8-sig"))
    except (ValueError, RecursionError) as error:
        raise ValueError("Use valid UTF-8 JSON with unique fields and finite numbers.") from error
    stack = [(iter((value,)), 0)]
    while stack:
        children, depth = stack[-1]
        for item in children:
            if isinstance(item, (dict, list)):
                if depth >= MAX_JSON_DEPTH:
                    raise ValueError("The JSON request exceeds the nesting limit.")
                stack.append((iter(item.values() if isinstance(item, dict) else item), depth + 1))
                break
        else:
            stack.pop()
    return value


def _request_json(data):
    request = _json_upload(data)
    if not isinstance(request, dict):
        raise ValueError("An uploaded JSON request must be an object.")
    return request


def _table_json(data):
    return DailyTable.model_validate(_json_upload(data)).model_dump(mode="json")


def _json_list(data, field):
    value = _json_upload(data)
    return value[field] if isinstance(value, dict) and set(value) == {field} else value


def _calendar_json(data):
    return TypeAdapter(Calendar).validate_python(_json_list(data, "dates"), strict=True)


def _holdings_json(data):
    return _holding_records(_json_list(data, "holdings"))


def read_upload(data: bytes, kind: str):
    """Read one upload in memory. Blank numeric and metadata cells stay null."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Upload a nonempty UTF-8 file within the size limit.")
    parsers = {
        "table": _table, "calendar": _calendar, "holdings": _holdings, "request_json": _request_json,
        "table_json": _table_json, "calendar_json": _calendar_json, "holdings_json": _holdings_json,
    }
    if not isinstance(kind, str) or kind not in parsers:
        raise ValueError("This upload type is unsupported.")
    try:
        return parsers[kind](data)
    except UnicodeDecodeError as error:
        raise ValueError("Uploads must be UTF-8.") from error
    except csv.Error as error:
        raise ValueError("The uploaded CSV has invalid syntax.") from error
    except ValidationError as error:
        raise ValueError("Data did not pass validation. Check identifiers, dates, missing fields and row limits.") from error


def validate_request(path, data):
    """Apply the same strict request model the API uses, without running analysis."""
    if not isinstance(path, str) or path not in REQUEST_MODELS:
        raise ValueError("This analysis endpoint is unavailable.")
    if not isinstance(data, dict):
        raise ValueError("An analysis request must be a JSON object.")
    model = REQUEST_MODELS[path]
    try:
        checked = model.model_validate(data).model_dump(mode="json")
        if len(canonical_bytes(checked)) > MAX_BODY_BYTES:
            raise ValueError("The validated request exceeds the allowed size.")
    except ValidationError as error:
        location = error.errors(include_input=False)[0]["loc"]
        field = f" near {location[0]}" if location and location[0] in model.model_fields else ""
        raise ValueError(f"Check the request fields{field}.") from error
    return checked


_SENSITIVE_FIELDS = {
    "authorization", "apikey", "accesstoken", "authtoken", "bearertoken", "clientsecret",
    "freezetoken", "holdoutsigningkey", "password", "privatekey", "refreshtoken",
    "secret", "secretkey", "signingkey", "token",
}
_FREEZE_TOKEN = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}\.[0-9a-fA-F]{64}(?![0-9a-fA-F])")
_BEARER_TOKEN = re.compile(r"(?i)(?<=\bbearer )[0-9A-Za-z._~+/=\-]+")


def _sensitive_key(key):
    return re.sub(r"[^a-z0-9]", "", str(key).lower()) in _SENSITIVE_FIELDS


def _redact(report):
    known = set()

    def collect(value, sensitive=False):
        if isinstance(value, Mapping):
            for key, item in value.items():
                collect(item, sensitive or _sensitive_key(key))
        elif isinstance(value, (list, tuple)):
            for item in value:
                collect(item, sensitive)
        elif sensitive and isinstance(value, str) and value:
            known.add(value)

    def text_without_tokens(value):
        for token in tokens:
            if value == token or len(token) >= 8:
                value = value.replace(token, "[redacted]")
        return _BEARER_TOKEN.sub("[redacted]", _FREEZE_TOKEN.sub("[redacted]", value))

    def redact(value):
        if isinstance(value, Mapping):
            return {text_without_tokens(str(key)): redact(item)
                    for key, item in value.items() if not _sensitive_key(key)}
        if isinstance(value, (list, tuple)):
            return [redact(item) for item in value]
        return text_without_tokens(value) if isinstance(value, str) else value

    collect(report)
    tokens = sorted(known, key=lambda name: (-len(name), name))
    return redact(report)


def _spreadsheet_text(value):
    for character in unicodedata.normalize("NFKC", value):
        if character in "=+-@\t\r\n":
            return "'" + value
        if not character.isspace() and unicodedata.category(character) not in ("Cc", "Cf"):
            break
    return value


def csv_bytes(rows):
    """Export rows without interpreting untrusted text as a spreadsheet formula."""
    records = _redact(list(rows))
    columns = list(dict.fromkeys(key for row in records for key in row))
    if not columns:
        return b""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([_spreadsheet_text(key) for key in columns])
    for row in records:
        cells = []
        for key in columns:
            value = row.get(key)
            if isinstance(value, (dict, list)):
                value = canonical_bytes(value).decode("utf-8")
            cells.append(_spreadsheet_text(value) if isinstance(value, str) else value)
        writer.writerow(cells)
    return output.getvalue().encode("utf-8")


def report_json(report):
    """Export report data while excluding signing tokens and credential fields."""
    return (json.dumps(_redact(report), indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def template_bytes(kind, path="/portfolio"):
    """Supply a small, inspectable template based on the trusted examples."""
    if kind == "table":
        return b"Date,AAA,BBB\n2024-01-02,100,100\n2024-01-03,101,99\n"
    if kind == "calendar":
        return b"Date\n2024-01-02\n2024-01-03\n"
    if kind == "holdings":
        return (FIXTURES / "etf_v1_holdings.csv").read_bytes()
    if kind in ("table_json", "calendar_json", "holdings_json"):
        csv_kind = kind.removesuffix("_json")
        return report_json(read_upload(template_bytes(csv_kind), csv_kind))
    if kind != "request_json" or not isinstance(path, str) or path not in REQUEST_MODELS:
        raise ValueError("This template is unavailable.")
    demos = market_demos(FIXTURES) + strategy_demos(FIXTURES) + advanced_demos(FIXTURES)
    by_path = {endpoint: request for _, endpoint, request in demos}
    if path == "/strategy/walk-forward/holdout":
        by_path[path] = {
            "development": by_path["/strategy/walk-forward/development"],
            "holdout_prices": strategy_holdout_demo_prices(FIXTURES),
        }
    return report_json(by_path[path])
