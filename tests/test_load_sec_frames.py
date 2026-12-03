from pathlib import Path

import duckdb

from open_equity_data.load_sec_frames import DDL, Concept, frame_name, parse_frame


SILVER_SQL = Path(__file__).resolve().parents[1] / "sql" / "silver" / "create_sec_fundamentals_annual.sql"


def test_frame_name():
    assert frame_name(2019, False) == "CY2019"
    assert frame_name(2019, True) == "CY2019Q4I"


def test_parse_frame():
    payload = {"data": [{"accn": "0000320193-19-000119", "cik": 320193, "entityName": "Apple Inc.", "loc": "US-CA",
                         "start": "2018-09-30", "end": "2019-09-28", "val": 260174000000}]}
    rows = parse_frame(payload, Concept("Revenues", False), "CY2019")
    assert rows == [("us-gaap", "Revenues", "USD", "CY2019", 320193, "Apple Inc.", "US-CA", "0000320193-19-000119",
                     "2018-09-30", "2019-09-28", 260174000000.0)]


def _insert(con, rows):
    con.executemany(
        "insert into bronze.sec_xbrl_frame (taxonomy, tag, unit, frame, cik, entity_name, loc, accn, period_start, period_end, val) "
        "values (?,?,?,?,?,?,?,?,?,?,?)", rows)


def test_silver_precedence_and_debt():
    con = duckdb.connect()
    con.execute(DDL)
    _insert(con, [
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax", "USD", "CY2020", 1, "A", None, "x", "2020-01-01", "2020-12-31", 100.0),
        ("us-gaap", "CostOfRevenue", "USD", "CY2020", 1, "A", None, "x", "2020-01-01", "2020-12-31", 40.0),
        ("us-gaap", "LongTermDebtNoncurrent", "USD", "CY2020Q4I", 1, "A", None, "x", None, "2020-12-31", 30.0),
        ("us-gaap", "Revenues", "USD", "CY2020", 2, "B", None, "y", "2020-01-01", "2020-12-31", 50.0),
        ("us-gaap", "Revenues", "USD", "CY2021", 2, "B", None, "y", "2021-01-01", "2021-12-31", 55.0),
    ])
    con.execute(SILVER_SQL.read_text())
    got = con.execute("select cik, fiscal_year, revenue, revenue_tag, gross_profit, long_term_debt from silver.sec_fundamentals_annual order by cik, fiscal_year").fetchall()
    assert got == [
        (1, 2020, 100.0, "RevenueFromContractWithCustomerExcludingAssessedTax", 60.0, 30.0),
        (2, 2020, 50.0, "Revenues", None, None),
        (2, 2021, 55.0, "Revenues", None, None),
    ]
