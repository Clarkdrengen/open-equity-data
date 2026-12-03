"""Bronze loader for SEC XBRL frames: one concept, one calendar period, every filer.

The frames API (data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json) returns, for each
reporting entity, the single fact SEC aligns to a calendar period: annual duration facts as CY{year},
balance-sheet (instant) facts as CY{year}Q4I. Every filer that reported the concept in that period is
included, delisted companies too, so a panel built from frames has no survivorship filter.

Requests identify themselves with SEC_USER_AGENT (SEC fair-access policy) and are throttled well under
SEC's ten requests a second. Responses are cached as gzip JSON under data/external/sec/frames/, so a rerun
is offline. A 404 means SEC holds no fact for that concept and period; it is recorded, not retried.

Usage:
    SEC_USER_AGENT='...' python -m open_equity_data.load_sec_frames --db path/to/panel.duckdb \
        --first-year 2009 --last-year 2025
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb
import httpx
import pandas as pd

from open_equity_data.sec import _headers


FRAMES_BASE_URL = "https://data.sec.gov/api/xbrl/frames"
FRAMES_CACHE_DIR = Path("data/external/sec/frames")
MIN_INTERVAL_S = 0.15  # about 6.7 requests a second, under SEC's limit of 10


@dataclass(frozen=True)
class Concept:
    tag: str
    instant: bool
    unit: str = "USD"
    taxonomy: str = "us-gaap"


# Concepts needed for returns on invested capital, margins, reinvestment and durability signals.
# Several revenue and debt tags are listed because filers use different ones; the silver layer picks by precedence.
CONCEPTS: tuple[Concept, ...] = (
    # income statement and cash flow (annual duration)
    Concept("Revenues", False),
    Concept("RevenueFromContractWithCustomerExcludingAssessedTax", False),
    Concept("RevenueFromContractWithCustomerIncludingAssessedTax", False),
    Concept("SalesRevenueNet", False),
    Concept("CostOfRevenue", False),
    Concept("CostOfGoodsAndServicesSold", False),
    Concept("GrossProfit", False),
    Concept("OperatingIncomeLoss", False),
    Concept("ResearchAndDevelopmentExpense", False),
    Concept("SellingGeneralAndAdministrativeExpense", False),
    Concept("SellingAndMarketingExpense", False),
    Concept("AdvertisingExpense", False),
    Concept("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", False),
    Concept("IncomeTaxExpenseBenefit", False),
    Concept("DepreciationDepletionAndAmortization", False),
    Concept("DepreciationAndAmortization", False),
    Concept("ShareBasedCompensation", False),
    Concept("PaymentsToAcquirePropertyPlantAndEquipment", False),
    Concept("PaymentsToAcquireBusinessesNetOfCashAcquired", False),
    Concept("GoodwillImpairmentLoss", False),
    # balance sheet (instant, fiscal year end)
    Concept("Assets", True),
    Concept("AssetsCurrent", True),
    Concept("LiabilitiesCurrent", True),
    Concept("CashAndCashEquivalentsAtCarryingValue", True),
    Concept("ShortTermInvestments", True),
    Concept("MarketableSecuritiesCurrent", True),
    Concept("AccountsReceivableNetCurrent", True),
    Concept("InventoryNet", True),
    Concept("AccountsPayableCurrent", True),
    Concept("PropertyPlantAndEquipmentNet", True),
    Concept("OperatingLeaseRightOfUseAsset", True),
    Concept("Goodwill", True),
    Concept("IntangibleAssetsNetExcludingGoodwill", True),
    Concept("StockholdersEquity", True),
    Concept("LongTermDebt", True),
    Concept("LongTermDebtNoncurrent", True),
    Concept("LongTermDebtCurrent", True),
    Concept("ShortTermBorrowings", True),
    Concept("OperatingLeaseLiability", True),
)


COLS = ["taxonomy", "tag", "unit", "frame", "cik", "entity_name", "loc", "accn", "period_start", "period_end", "val"]


DDL = """
create schema if not exists bronze;
create table if not exists bronze.sec_xbrl_frame (
    taxonomy varchar not null,
    tag varchar not null,
    unit varchar not null,
    frame varchar not null,
    cik integer not null,
    entity_name varchar,
    loc varchar,
    accn varchar,
    period_start date,
    period_end date,
    val double,
    loaded_at timestamp default current_timestamp,
    primary key (taxonomy, tag, unit, frame, cik)
);
create table if not exists bronze.sec_xbrl_frame_request (
    taxonomy varchar not null,
    tag varchar not null,
    unit varchar not null,
    frame varchar not null,
    http_status integer not null,
    n_rows integer not null,
    requested_at timestamp default current_timestamp,
    primary key (taxonomy, tag, unit, frame)
);
"""


def frame_name(year: int, instant: bool) -> str:
    return f"CY{year}Q4I" if instant else f"CY{year}"


def cache_path(c: Concept, frame: str) -> Path:
    return FRAMES_CACHE_DIR / c.taxonomy / c.tag / c.unit / f"{frame}.json.gz"


def parse_frame(payload: dict, c: Concept, frame: str) -> list[tuple]:
    """Rows for bronze.sec_xbrl_frame from one frames response."""
    rows = []
    for d in payload.get("data", []):
        rows.append((
            c.taxonomy, c.tag, c.unit, frame,
            int(d["cik"]), d.get("entityName"), d.get("loc"), d.get("accn"),
            d.get("start"), d.get("end"), float(d["val"]) if d.get("val") is not None else None,
        ))
    return rows


class _Throttle:
    def __init__(self, interval: float):
        self.interval, self.last = interval, 0.0

    def wait(self):
        dt = time.monotonic() - self.last
        if dt < self.interval:
            time.sleep(self.interval - dt)
        self.last = time.monotonic()


def fetch_frame(client: httpx.Client, throttle: _Throttle, c: Concept, frame: str, refresh: bool = False) -> tuple[int, dict | None]:
    """(http_status, payload). Cached responses count as 200; a cached 404 marker as 404."""
    p = cache_path(c, frame)
    miss = p.with_suffix(".404")
    if not refresh:
        if p.exists():
            return 200, json.loads(gzip.decompress(p.read_bytes()))
        if miss.exists():
            return 404, None
    url = f"{FRAMES_BASE_URL}/{c.taxonomy}/{c.tag}/{c.unit}/{frame}.json"
    for attempt in range(5):
        throttle.wait()
        r = client.get(url)
        if r.status_code == 200:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(gzip.compress(r.content))
            return 200, r.json()
        if r.status_code == 404:
            miss.parent.mkdir(parents=True, exist_ok=True)
            miss.write_text("")
            return 404, None
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
    raise RuntimeError(f"giving up on {url}")


def load(db: str, first_year: int, last_year: int, refresh: bool = False, concepts=CONCEPTS) -> dict:
    con = duckdb.connect(db)
    con.execute(DDL)
    throttle = _Throttle(MIN_INTERVAL_S)
    stats = dict(requests=0, rows=0, missing=0)
    with httpx.Client(headers=_headers(), timeout=60.0, follow_redirects=True) as client:
        for c in concepts:
            for y in range(first_year, last_year + 1):
                fr = frame_name(y, c.instant)
                status, payload = fetch_frame(client, throttle, c, fr, refresh)
                rows = parse_frame(payload, c, fr) if payload else []
                con.execute("delete from bronze.sec_xbrl_frame where taxonomy=? and tag=? and unit=? and frame=?", [c.taxonomy, c.tag, c.unit, fr])
                if rows:
                    df = pd.DataFrame(rows, columns=COLS)  # one bulk insert; executemany is row by row in DuckDB
                    con.register("frame_rows", df)
                    con.execute(f"insert into bronze.sec_xbrl_frame ({', '.join(COLS)}) select {', '.join(COLS)} from frame_rows")
                    con.unregister("frame_rows")
                con.execute("insert or replace into bronze.sec_xbrl_frame_request (taxonomy, tag, unit, frame, http_status, n_rows) values (?,?,?,?,?,?)", [c.taxonomy, c.tag, c.unit, fr, status, len(rows)])
                stats["requests"] += 1; stats["rows"] += len(rows); stats["missing"] += status == 404
    con.close()
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True)
    ap.add_argument("--first-year", type=int, default=2009)
    ap.add_argument("--last-year", type=int, default=2025)
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    print(load(a.db, a.first_year, a.last_year, a.refresh))


if __name__ == "__main__":
    main()
