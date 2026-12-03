-- Company-year fundamentals from SEC XBRL frames (bronze.sec_xbrl_frame), one row per CIK and calendar-aligned fiscal year.
-- Duration concepts come from frame CY{year}; balance-sheet concepts from CY{year}Q4I. Where filers use alternative tags,
-- the first non-null in the listed order is taken and the chosen tag is kept for provenance. No values are imputed.
create schema if not exists silver;

create or replace table silver.sec_fundamentals_annual as
with f as (
    select
        cik,
        cast(substr(frame, 3, 4) as integer) as fiscal_year,
        tag,
        val,
        period_end,
        entity_name,
        accn
    from bronze.sec_xbrl_frame
    where unit = 'USD'
),
p as (
    select
        cik,
        fiscal_year,
        any_value(entity_name) as entity_name,
        max(period_end) filter (where tag in ('Assets', 'Revenues', 'OperatingIncomeLoss')) as period_end,
        max(val) filter (where tag = 'Revenues') as revenues,
        max(val) filter (where tag = 'RevenueFromContractWithCustomerExcludingAssessedTax') as revenue_asc606_excl,
        max(val) filter (where tag = 'RevenueFromContractWithCustomerIncludingAssessedTax') as revenue_asc606_incl,
        max(val) filter (where tag = 'SalesRevenueNet') as sales_revenue_net,
        max(val) filter (where tag = 'CostOfRevenue') as cost_of_revenue,
        max(val) filter (where tag = 'CostOfGoodsAndServicesSold') as cogs,
        max(val) filter (where tag = 'GrossProfit') as gross_profit_reported,
        max(val) filter (where tag = 'OperatingIncomeLoss') as operating_income,
        max(val) filter (where tag = 'ResearchAndDevelopmentExpense') as rd_expense,
        max(val) filter (where tag = 'SellingGeneralAndAdministrativeExpense') as sga_expense,
        max(val) filter (where tag = 'SellingAndMarketingExpense') as sm_expense,
        max(val) filter (where tag = 'AdvertisingExpense') as advertising_expense,
        max(val) filter (where tag = 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest') as pretax_income,
        max(val) filter (where tag = 'IncomeTaxExpenseBenefit') as income_tax,
        max(val) filter (where tag = 'DepreciationDepletionAndAmortization') as dda,
        max(val) filter (where tag = 'DepreciationAndAmortization') as da,
        max(val) filter (where tag = 'ShareBasedCompensation') as sbc,
        max(val) filter (where tag = 'PaymentsToAcquirePropertyPlantAndEquipment') as capex,
        max(val) filter (where tag = 'PaymentsToAcquireBusinessesNetOfCashAcquired') as acquisitions_paid,
        max(val) filter (where tag = 'GoodwillImpairmentLoss') as goodwill_impairment,
        max(val) filter (where tag = 'Assets') as total_assets,
        max(val) filter (where tag = 'AssetsCurrent') as current_assets,
        max(val) filter (where tag = 'LiabilitiesCurrent') as current_liabilities,
        max(val) filter (where tag = 'CashAndCashEquivalentsAtCarryingValue') as cash,
        max(val) filter (where tag = 'ShortTermInvestments') as short_term_investments,
        max(val) filter (where tag = 'MarketableSecuritiesCurrent') as marketable_securities_current,
        max(val) filter (where tag = 'AccountsReceivableNetCurrent') as receivables,
        max(val) filter (where tag = 'InventoryNet') as inventory,
        max(val) filter (where tag = 'AccountsPayableCurrent') as payables,
        max(val) filter (where tag = 'PropertyPlantAndEquipmentNet') as ppe_net,
        max(val) filter (where tag = 'OperatingLeaseRightOfUseAsset') as rou_asset,
        max(val) filter (where tag = 'Goodwill') as goodwill,
        max(val) filter (where tag = 'IntangibleAssetsNetExcludingGoodwill') as intangibles_ex_goodwill,
        max(val) filter (where tag = 'StockholdersEquity') as equity,
        max(val) filter (where tag = 'LongTermDebt') as long_term_debt_total,
        max(val) filter (where tag = 'LongTermDebtNoncurrent') as long_term_debt_noncurrent,
        max(val) filter (where tag = 'LongTermDebtCurrent') as long_term_debt_current,
        max(val) filter (where tag = 'ShortTermBorrowings') as short_term_borrowings,
        max(val) filter (where tag = 'OperatingLeaseLiability') as operating_lease_liability
    from f
    group by cik, fiscal_year
)
select
    *,
    coalesce(revenues, revenue_asc606_excl, revenue_asc606_incl, sales_revenue_net) as revenue,
    case
        when revenues is not null then 'Revenues'
        when revenue_asc606_excl is not null then 'RevenueFromContractWithCustomerExcludingAssessedTax'
        when revenue_asc606_incl is not null then 'RevenueFromContractWithCustomerIncludingAssessedTax'
        when sales_revenue_net is not null then 'SalesRevenueNet'
    end as revenue_tag,
    coalesce(
        gross_profit_reported,
        coalesce(revenues, revenue_asc606_excl, revenue_asc606_incl, sales_revenue_net) - coalesce(cost_of_revenue, cogs)
    ) as gross_profit,
    case
        when long_term_debt_total is not null then long_term_debt_total
        when long_term_debt_noncurrent is null and long_term_debt_current is null then null
        else coalesce(long_term_debt_noncurrent, 0) + coalesce(long_term_debt_current, 0)
    end as long_term_debt
from p;
