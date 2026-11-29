"""Live SEC discovery adapter, read-only: turn companyfacts into observed receipts.

Not a historical replay: first_seen_at is when our worker obtained the fact,
never the older SEC filing date. No filing keyword is treated as evidence of
commercial traction, and a complete risk review is NOT inferred from the
absence of a scary form. This is a discovery/review queue, not an order bot.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
import json
import os
import sys
from typing import Mapping

from .thesis import assess

FIELDS = {
    "cash_usd": ("instant", "USD", (
        ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
        ("us-gaap", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"))),
    "total_debt_usd": ("instant", "USD", (
        ("us-gaap", "LongTermDebtAndFinanceLeaseObligationsIncludingCurrentMaturities"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
        ("us-gaap", "LongTermDebt"))),
    "shares_outstanding": ("instant", "shares", (
        ("dei", "EntityCommonStockSharesOutstanding"),
        ("us-gaap", "CommonStockSharesOutstanding"))),
    "revenue_usd": ("flow", "USD", (
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"), ("us-gaap", "SalesRevenueNet"))),
    "operating_cash_flow_usd": ("flow", "USD", (
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),)),
}


def extract_receipts(companyfacts: Mapping, received_at_utc: str, *, cap=35) -> list[dict]:
    """Normalize SEC financial receipts, including mathematically reconstructed Q2/Q3.

    Quarterly US 10-Q cash-flow statements are frequently cumulative YTD.
    NEVER treat a six- or nine-month cash-flow figure as one quarter.
    Q2 = six-month YTD minus first-quarter YTD.
    Q3 = nine-month YTD minus six-month YTD.
    Only derive from the SAME XBRL taxonomy/tag/unit/fiscal start and from
    observations available as of the current filing. Original accession
    lineage and derivation method are preserved with each receipt.

    This adapter is live first-observed discovery, NOT a past backtest.
    """
    facts=(companyfacts.get("facts") or {}) if isinstance(companyfacts,Mapping) else {}
    try:
        received=datetime.fromisoformat(received_at_utc.replace("Z","+00:00"))
        if received.tzinfo is None:return []
        received=received.astimezone(timezone.utc)
    except (AttributeError,ValueError,TypeError):
        return []
    valid_forms={"10-K","10-Q","20-F","40-F","10-K/A","10-Q/A"}
    output=[]

    def intake(raw,shape,metric,unit):
        raw_data=[]
        for row in raw:
            if not isinstance(row,dict):continue
            try:
                d_end=date.fromisoformat(row["end"])
                d_filed=date.fromisoformat(row["filed"])
                value=float(row["val"])
                accession=str(row["accn"])
                form=str(row["form"])
                if d_filed>received.date() or d_end>d_filed:
                    continue
                if not accession or form not in valid_forms:
                    continue
                if not __import__("math").isfinite(value):
                    continue
            except (ValueError,TypeError,KeyError,OverflowError):
                continue
            start=None
            if row.get("start"):
                try:start=date.fromisoformat(row["start"])
                except (ValueError,TypeError):continue
            if shape=="instant" and start is not None:continue
            if shape=="flow" and (start is None or start>=d_end):continue
            days=(d_end-start).days if start else 0
            raw_data.append({"metric":metric,"unit":unit,"value":value,
                             "start":start,"end":d_end,"filed":d_filed,
                             "accession":accession,"form":form,"days":days})
        return raw_data

    def as_receipt(row,basis,**metadata):
        return {"metric":row["metric"],"value":row["value"],
                "unit":row["unit"],"period_basis":basis,
                "period_end":row["end"].isoformat(),
                "filed_at":datetime.combine(
                    row["filed"],time.min,tzinfo=timezone.utc).isoformat(),
                "first_seen_at":received_at_utc,
                "accession":row["accession"],"source":"sec_xbrl",
                **metadata}

    for metric,(shape,unit,alternatives) in FIELDS.items():
        variants=[]
        for taxonomy,tag in alternatives:
            raw=(((facts.get(taxonomy) or {}).get(tag) or {})
                 .get("units") or {}).get(unit) or []
            rows=intake(raw,shape,metric,unit)
            eligible=[]
            for row in rows:
                if shape=="instant":
                    eligible.append(as_receipt(row,"instant"))
                elif 330<=row["days"]<=395:
                    eligible.append(as_receipt(row,"annual"))
                elif 70<=row["days"]<=112:
                    eligible.append(as_receipt(row,"quarter"))
            if shape=="flow":
                # A company can issue prior-period restatements. The YTD
                # components must be filed reasonably close to THEIR own
                # original quarter, not reconstructed from a later comparative
                # figure mixed with a different statement vintage.
                for curr in rows:
                    if curr["form"] not in {"10-Q","10-Q/A"}:
                        continue
                    length=curr["days"]
                    if 145<=length<=215:
                        earlier=(70,112)
                    elif 235<=length<=315:
                        earlier=(145,215)
                    else:
                        continue
                    if (curr["filed"]-curr["end"]).days>180:
                        continue
                    matches=[
                        prior for prior in rows
                        if prior["form"] in {"10-Q","10-Q/A"}
                        and prior["start"]==curr["start"]
                        and earlier[0]<=prior["days"]<=earlier[1]
                        and 70<=(curr["end"]-prior["end"]).days<=112
                        and prior["filed"]<=curr["filed"]
                        and prior["end"]<curr["end"]
                        and (prior["filed"]-prior["end"]).days<=180
                    ]
                    if not matches:continue
                    previous=max(matches,key=lambda r:(r["end"],r["filed"]))
                    # Avoid incorrectly adding a derived quarter when a
                    # genuine stand-alone quarter is already published.
                    if any(
                        r["period_basis"]=="quarter"
                        and r["accession"]==curr["accession"]
                        and r["period_end"]==curr["end"].isoformat()
                        for r in eligible
                    ):
                        continue
                    difference=curr["value"]-previous["value"]
                    eligible.append(as_receipt(
                        {**curr,"value":difference},"quarter",
                        derivation="same_tag_YTD_difference",
                        component_accessions=[
                            curr["accession"],previous["accession"]],
                        original_ytd_usd=curr["value"],
                        prior_ytd_usd=previous["value"]))
            if eligible:
                # Select one primary tag that actually contains the freshest
                # comparable periods; an obsolete alternate must not mask a
                # current standardized tag with newer records.
                variants.append(eligible)
        if not variants:continue
        chosen=max(variants,key=lambda entries:max(
            (e["period_end"],e["filed_at"]) for e in entries))
        chosen.sort(key=lambda r:(r["period_end"],r["filed_at"]),reverse=True)
        # Unique accession/period/basis avoids double counting two contexts.
        dedup=[]
        used=set()
        for entry in chosen:
            key=(entry["accession"],entry["period_end"],entry["period_basis"])
            if key in used:continue
            used.add(key)
            dedup.append(entry)
        output.extend(dedup[:cap])
    return output


def extract_regulatory_alerts(submissions: Mapping, received_at_utc: str) -> list[dict]:
    """High-confidence FORM-based red alerts only, not blanket sentiment."""
    recent = ((submissions.get("filings") or {}).get("recent") or {}) if isinstance(submissions,Mapping) else {}
    forms, nums, items = (recent.get(k) or [] for k in ("form", "accessionNumber", "items"))
    output = []
    for i, form in enumerate(forms):
        accession = nums[i] if i < len(nums) else None
        if not accession:
            continue
        codes = {x.strip() for x in str(items[i] if i < len(items) else "").split(",")}
        risks = []
        if form in {"25", "25-NSE"}:
            risks.append("exchange_delisting")
        if form.startswith("8-K"):
            if "1.03" in codes:
                risks.append("bankruptcy")
            if "4.02" in codes:
                risks.append("accounting_restatement")
        for risk in risks:
            output.append({"risk_code": risk,"first_seen_at": received_at_utc,
                           "source":"sec_primary","accession": accession})
    return output


def research_ticker(ticker: str, *, now_utc: str | None = None,
                    risk_screen=None, verified_milestones=None,
                    listing_verified=False) -> dict:
    """Read SEC feeds and return an evidence-limited long-horizon research flag.

    Required human/operator SEC User-Agent is a real contact. A sample
    placeholder must never trigger automated network polling.
    """
    ticker = str(ticker or "").upper().strip()
    contact = os.getenv("EDGAR_CONTACT", "")
    if (not contact or "@" not in contact or "example" in contact.lower()
            or "your name" in contact.lower()):
        return {"ticker":ticker,"classification":"insufficient_evidence",
                "reason":"EDGAR_CONTACT_real_contact_required", "trade_action":"none",
                "long_term_flag":False}
    # Lazy load: importing the production helper shouldn't touch live systems
    # unless this explicit isolated collector is invoked.
    import company_insights
    # company_insights sets SEC_HEADERS at import using the EDGAR_CONTACT env.
    mapped = company_insights.get_cik_for_ticker(ticker)
    if not mapped:
        return {"ticker":ticker,"classification":"insufficient_evidence",
                "reason":"SEC_ticker_cik_mapping_unavailable","trade_action":"none",
                "long_term_flag":False}
    raw_facts = company_insights.fetch_companyfacts_by_cik10(mapped["cik10"])
    raw_submissions = company_insights.fetch_submissions_by_cik10(mapped["cik10"])
    if not raw_facts or not raw_submissions:
        return {"ticker":ticker,"classification":"insufficient_evidence",
                "reason":"SEC_companyfacts_or_submissions_unavailable","trade_action":"none",
                "long_term_flag":False}
    # Time stamped only AFTER both network responses arrive.
    seen_at = datetime.now(timezone.utc).isoformat() if now_utc is None else now_utc
    receipts = extract_receipts(raw_facts, seen_at)
    alerts = extract_regulatory_alerts(raw_submissions, seen_at)
    from .verified_financial_events import extract_verified_inflections
    # A financial event needs fresh filing + verified growth and cash-flow
    # comparisons. This event is research evidence, not a business milestone.
    fresh_events = extract_verified_inflections(
        receipts, raw_submissions, seen_at, cik=mapped.get("cik"))
    result = assess(ticker=ticker,asof_utc=seen_at,financial_receipts=receipts,
                    risk_events=alerts,business_milestones=verified_milestones or [],
                    risk_screen=risk_screen,exchange_listing_verified=listing_verified)
    result["verified_primary_events"] = fresh_events
    return result


def main(argv=None):
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("tickers",nargs="+")
    args=p.parse_args(argv)
    for ticker in args.tickers:
        print(json.dumps(research_ticker(ticker),sort_keys=True))


if __name__ == "__main__":
    main()

