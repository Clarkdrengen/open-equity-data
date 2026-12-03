# SEC XBRL frames panel

Purpose: a free, survivorship-free company-year panel of US filers (fiscal 2009 onward) for cross-sectional research, first use the
calibration of a firm-specific fade of returns on capital (how fast excess returns decay).

Source: SEC XBRL frames API, `data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json`. One request returns one concept for
every filer in one calendar-aligned period: `CY{year}` for annual duration facts, `CY{year}Q4I` for fiscal-year-end balances. Companies
that later delisted stay in the frames for the years they filed.

Layers:
- `bronze.sec_xbrl_frame` (one row per taxonomy, tag, unit, frame, CIK) and `bronze.sec_xbrl_frame_request` (HTTP status and row count
  per request), loaded by `python -m open_equity_data.load_sec_frames --db <file.duckdb>`. Raw responses are cached gzip-compressed under
  `data/external/sec/frames/` (gitignored), so reruns are offline.
- `silver.sec_fundamentals_annual` (`sql/silver/create_sec_fundamentals_annual.sql`): one row per CIK and fiscal year; alternative tags
  resolved by stated precedence (revenue, gross profit, long-term debt) with the chosen revenue tag kept; nothing imputed.

Requirements: `SEC_USER_AGENT` set to a name and contact (SEC fair-access policy); throttled to about 6.7 requests a second.

Known limits: US filers only; XBRL from 2009 (smaller filers from 2011); frames carry SEC's calendar alignment of fiscal years; tags vary
by filer and era (ASC 606 revenue tags from 2018, lease ROU assets from 2019); values are as SEC stores them (latest filed for the period,
which can include restatements), so this is not an as-first-reported dataset.
