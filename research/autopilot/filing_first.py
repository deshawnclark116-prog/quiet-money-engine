"""Filing-FIRST inflection radar: discover company changes BEFORE price screens.

This research pipeline does not select firms based on recent momentum.
First detect newly public SEC 10-Q/10-K filings in EDGAR daily master
indexes; resolve listed CIKs; inspect standardized XBRL revenue and
operating-cash-flow inflections; THEN inspect price response. Only a
strict documented and first-SEEN event becomes a forward research signal.

No orders, no claimed profits or calibrated probabilities. SEC Fair Access
requires an actual operator contact; never manufacture identity to obtain data.
"""
from __future__ import annotations

from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo
import argparse
import json
import os
import re
import time
import requests

from data_layer import get_price_history
from research.autopilot.decision import completed
from research.autopilot.entry_audit import clean_bars, paper_fill_outcome

VERSION="filing_first_forward_v1"
ET=ZoneInfo("America/New_York")
FORMS={"10-K","10-Q"}
ACCESSION=re.compile(r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
SYMBOL=re.compile(r"^[A-Z]{1,5}$")
MAX_REVIEW=35
LOOKBACK_DAYS=6
TRACK_DAYS=7


def contact_valid(contact):
    value=str(contact or "").strip()
    low=value.lower()
    return ("@" in value and len(value)>=12 and not any(
        s in low for s in ("example.", "your name", "your@email",
                         "noreply", "no-reply", "placeholder")))


def parse_master_index(raw, *, expected_day):
    """Only exact 10-Q/K rows on the correct published filing day."""
    date.fromisoformat(expected_day)
    found=[]
    if not isinstance(raw,str):return found
    for line in raw.splitlines():
        parts=line.strip().split("|")
        if len(parts)!=5:continue
        cik,name,form,filing_date,filename=parts
        if form not in FORMS or filing_date!=expected_day:continue
        try:
            n=int(cik)
            if n<=0:continue
        except ValueError:continue
        name=filename.rsplit("/",1)[-1]
        accession=name.removesuffix(".txt")
        if not ACCESSION.fullmatch(accession):continue
        found.append({"cik":n,"accession":accession,
                      "form":form,"filed_date":filing_date,
                      "filename":filename})
    return found


def master_url(day):
    d=date.fromisoformat(day)
    quarter=(d.month-1)//3+1
    return ("https://www.sec.gov/Archives/edgar/daily-index/"
            +str(d.year)+"/QTR"+str(quarter)+"/master."
            +d.strftime("%Y%m%d")+".idx")


def sec_recent_index(now,contact,*,get=None):
    """Bounded, sequential official index requests, never >10/sec."""
    if not contact_valid(contact):raise ValueError("real_SEC_contact_required")
    getter=get or requests.get
    asof=now.astimezone(ET).date()
    all_filings=[]
    read_days=[]
    unavailable=[]
    for lag in range(LOOKBACK_DAYS):
        d=asof-timedelta(days=lag)
        if d.weekday()>4:continue
        url=master_url(d.isoformat())
        time.sleep(.16)
        try:
            response=get(url,headers={"User-Agent":contact,
                  "Accept-Encoding":"gzip, deflate"},timeout=30)
            if response.status_code==404:
                unavailable.append(d.isoformat())
                continue
            if response.status_code!=200:
                unavailable.append(d.isoformat())
                continue
            read_days.append(d.isoformat())
            all_filings.extend(parse_master_index(
                response.text,expected_day=d.isoformat()))
        except (requests.RequestException,ValueError):
            unavailable.append(d.isoformat())
    # Loss of all official source days is a FAILURE, not 'no events'.
    if not read_days:raise RuntimeError("all_SEC_master_index_dates_unavailable")
    return all_filings,{"index_days_observed":read_days,
                        "index_days_unavailable":unavailable}


def match_listed_ciks(ticker_map,listed_tickers):
    """Fail closed on ambiguous listed share class; no guessing a ticker."""
    mappings={}
    for ticker,value in (ticker_map or {}).items():
        ticker=str(ticker).upper()
        try:cik=int(value["cik"])
        except (KeyError,ValueError,TypeError):continue
        if SYMBOL.fullmatch(ticker) and ticker in listed_tickers and cik>0:
            mappings.setdefault(cik,set()).add(ticker)
    return {cik:next(iter(symbols)) for cik,symbols in mappings.items()
            if len(symbols)==1}


def choose_filings(filings,by_cik,already_seen,max_review):
    """No previous price moves in ranking. Old observations are immutable."""
    out=[]
    eligible=set()
    for raw in filings:
        cik=raw.get("cik")
        ticker=by_cik.get(cik)
        accession=str(raw.get("accession") or "")
        if ticker and ACCESSION.fullmatch(accession):
            eligible.add(accession)
            if accession not in already_seen:
                out.append({**raw,"ticker":ticker})
    out.sort(key=lambda x:(x["filed_date"],x["accession"]),reverse=True)
    # One new accession per issuer per pass, with deterministic order.
    unique=[]
    checked=set()
    for row in out:
        if row["cik"] in checked:continue
        checked.add(row["cik"])
        unique.append(row)
    return unique[:max_review],{"eligible_accessions":len(eligible),
                                 "new_eligible_accessions":len(out),
                                 "selected_for_review":min(len(unique),max_review),
                                 "deferred_unreviewed":max(0,len(unique)-max_review)}


def new_state():
    return {"version":VERSION,"schema":1,"filings":{},
            "signals":[],"last_run_utc":None}


def validate(state):
    if state is None:return new_state()
    if (not isinstance(state,dict) or state.get("schema")!=1 or
        state.get("version")!=VERSION or
        not isinstance(state.get("filings"),dict) or
        not isinstance(state.get("signals"),list)):
        raise ValueError("filing_first_state_corrupt_refuse_reset")
    return state


def price_snapshot(prices,asof_utc):
    """Price movement is only observed AFTER filing is chosen for research."""
    if not isinstance(prices,dict):return {"status":"missing_price_history"}
    stock,_=clean_bars(prices.get("stock",[]))
    spy,_=clean_bars(prices.get("spy",[]))
    stock=completed(stock,asof_utc)
    spy=completed(spy,asof_utc)
    spy_map={r["date"]:r for r in spy}
    if len(stock)<26 or stock[-1]["date"] not in spy_map:
        return {"status":"missing_completed_benchmark_aligned_history"}
    last=stock[-1]
    date_now=datetime.fromisoformat(asof_utc.replace("Z","+00:00")).astimezone(ET).date()
    date_last=date.fromisoformat(last["date"])
    if (date_now-date_last).days>4:
        return {"status":"stale_stock_close","last_complete_session":last["date"]}
    closes=stock[-26:]
    day=last["date"]
    if any(row["date"] not in spy_map for row in closes):
        return {"status":"missing_completed_benchmark_aligned_history"}
    five=last["close"]/closes[-6]["close"]-1
    benchmark=spy_map[day]["close"]/spy_map[closes[-6]["date"]]["close"]-1
    twenty=last["close"]/closes[-21]["close"]-1
    dollars=median(r["close"]*r["volume"] for r in closes[-20:])
    if not (.25<=last["close"]<=15.0 and dollars>=1_000_000):
        return {"status":"price_or_liquidity_ineligible",
                "last_complete_session":day}
    return {"status":"measured_not_executable_quote",
            "last_complete_session":day,"last_close":round(last["close"],5),
            "five_session_change_pct":round(100*five,3),
            "spy_five_session_change_pct":round(100*benchmark,3),
            "market_relative_5d_pct":round(100*(five-benchmark),3),
            "twenty_session_change_pct":round(100*twenty,3),
            "median_dollar_volume_20":round(dollars,2)}


def qualified_event(company,filing,seen_utc):
    """Never promote a generic SEC filing or weak company-quality score."""
    if not isinstance(company,dict):return None
    if (company.get("classification")=="risk_blocked" or
        company.get("risks")):return None
    for row in company.get("verified_primary_events") or []:
        if not isinstance(row,dict):continue
        if (row.get("event_id")!=filing["accession"] or
            row.get("source")!="sec_primary" or
            row.get("evidence_status")!="verified" or
            row.get("polarity")!="positive" or
            row.get("observed_at")!=seen_utc or
            row.get("trade_action")!="none" or
            not row.get("research_only") or
            not row.get("source_url")):continue
        evidence=row.get("evidence") or {}
        if not isinstance(evidence,dict):continue
        return row
    return None


def update_outcomes(state,price_feed,asof_utc):
    """Credit outcomes ONLY for seven actual consecutive MARKET sessions.

    A trading halt, stock feed gap or merger must never turn a period of
    missing equity sessions into a fabricated seven-session winner.
    """
    resolved=0
    missing=0
    try:
        spy,_=clean_bars(price_feed("SPY",180))
        benchmark=completed(spy,asof_utc)
    except Exception:
        benchmark=[]
    if not benchmark:
        return {"resolved_now":0,"missing_price_coverage":len([
            e for e in state["signals"]
            if e.get("status")=="awaiting_seven_sessions"]),
            "pending":sum(e.get("status")=="awaiting_seven_sessions"
                          for e in state["signals"])}
    benchmark_days=[b["date"] for b in benchmark]
    for item in state["signals"]:
        if item.get("status")!="awaiting_seven_sessions":continue
        ticker=item["ticker"]
        obs=datetime.fromisoformat(item["first_observed_utc"])
        first_day=obs.astimezone(ET).date().isoformat()
        spy_prev=[d for d in benchmark_days if d<=first_day]
        spy_future=[d for d in benchmark_days if d>first_day]
        if not spy_prev:
            missing+=1
            continue
        if len(spy_future)<TRACK_DAYS:
            continue  # Right-censored; never fabricate a return
        expected=spy_future[:TRACK_DAYS]
        try:
            bars,_=clean_bars(price_feed(ticker,180))
        except Exception:
            missing+=1
            continue
        bars=completed(bars,asof_utc)
        prior=[i for i,b in enumerate(bars) if b["date"]<=first_day]
        if not prior:
            missing+=1
            continue
        i=prior[-1]
        later=bars[i+1:i+1+TRACK_DAYS]
        # Last stock bar before signal must equal the benchmark reference
        # and every future stock bar must equal the next SPY exchange day.
        if (bars[i]["date"]!=spy_prev[-1] or len(later)!=TRACK_DAYS or
            [b["date"] for b in later]!=expected):
            missing+=1
            continue
        result=paper_fill_outcome(bars,i)
        if result.get("status") not in ("evaluated","cancelled"):
            continue
        item["status"]="resolved"
        item["outcome"]=result
        resolved+=1
    return {"resolved_now":resolved,"missing_price_coverage":missing,
            "pending":sum(r.get("status")=="awaiting_seven_sessions"
                          for r in state["signals"])}


def research_once(*,now=None,prior=None,contact=None,index_loader=None,
                 ticker_map_loader=None,listed_loader=None,
                 company_research=None,price_feed=None,max_review=MAX_REVIEW):
    """Injectable test seam. No SEC contact -> explicit blocked status."""
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError("offset_aware_clock_required")
    observed=now.astimezone(timezone.utc).isoformat()
    state=validate(prior)
    contact=os.getenv("EDGAR_CONTACT","") if contact is None else contact
    if not contact_valid(contact):
        # SEC discovery is blocked, but already-observed signals must still
        # receive their future price outcomes, even if credentials disappear.
        outcome_status={"resolved_now":0,"missing_price_coverage":0,
                        "pending":sum(x.get("status")=="awaiting_seven_sessions"
                                      for x in state["signals"])}
        if state["signals"]:
            outcome_status=update_outcomes(state,price_feed or get_price_history,observed)
        state["last_run_utc"]=observed
        return {"version":VERSION,"status":"blocked_missing_real_SEC_contact",
                "mode":"RESEARCH_ONLY_NO_ORDERS","last_run_utc":observed,
                "coverage":{"reviewed":0,"verified_inflections":0,
                            **outcome_status},"state":state}
    if index_loader is None:
        index_loader=lambda t:sec_recent_index(t,contact)
    if ticker_map_loader is None:
        from company_insights import load_sec_ticker_map
        ticker_map_loader=load_sec_ticker_map
    if listed_loader is None:
        from universe_builder import _fetch_nasdaq_traded_rows,_passes_symbol_gate
        listed_loader=lambda:{
            r["Symbol"].upper() for r in _fetch_nasdaq_traded_rows()
            if _passes_symbol_gate(r)}
    if company_research is None:
        from research.long_horizon.live_sec import research_ticker
        company_research=research_ticker
    price_feed=price_feed or get_price_history
    try:
        filings,source=index_loader(now)
        by_cik=match_listed_ciks(ticker_map_loader(),listed_loader())
    except Exception as exc:
        return {"version":VERSION,"status":"official_source_unavailable",
                "mode":"RESEARCH_ONLY_NO_ORDERS","last_run_utc":observed,
                "error_type":type(exc).__name__,"state":state}
    selected,coverage=choose_filings(
        filings,by_cik,state["filings"],max(1,min(100,int(max_review))))
    source.update(coverage)
    reviewed=0
    verified=0
    errors=[]
    for filing in selected:
        accession=filing["accession"]
        ticker=filing["ticker"]
        try:
            company=company_research(ticker,now_utc=observed)
        except Exception as exc:
            errors.append({"accession":accession,"error_type":type(exc).__name__})
            continue  # Do NOT record an unreviewed filing as successfully checked
        if not isinstance(company,dict) or (company.get("reason") in (
            "SEC_companyfacts_or_submissions_unavailable",
            "SEC_ticker_cik_mapping_unavailable", "EDGAR_CONTACT_real_contact_required")):
            errors.append({"accession":accession,"error_type":"SEC_company_research_unavailable"})
            continue
        reviewed+=1
        event=qualified_event(company,filing,observed)
        receipt={**filing,"first_observed_utc":observed,
                 "review_status":"verified_inflection" if event else "no_verified_inflection",
                 "company_classification":company.get("classification")}
        state["filings"][accession]=receipt
        if event is None:continue
        verified+=1
        try:
            stock_prices=price_feed(ticker,180)
            spy_prices=price_feed("SPY",180)
            snapshot=price_snapshot({"stock":stock_prices,"spy":spy_prices},observed)
        except Exception:
            snapshot={"status":"missing_price_history"}
        # Missing or extended price is evidence, not permission to trade.
        priority=("verified_change_not_yet_extended"
            if (snapshot.get("status")=="measured_not_executable_quote"
                and -8.0<=snapshot["market_relative_5d_pct"]<=3.0
                and snapshot["twenty_session_change_pct"]<=15.0)
            else "verified_change_watch_only")
        state["signals"].append({
            "ticker":ticker,"cik":filing["cik"],"accession":accession,
            "first_observed_utc":observed,"filed_date":filing["filed_date"],
            "source_url":event["source_url"],"evidence":event["evidence"],
            "price_at_discovery":snapshot,"research_priority":priority,
            "status":"awaiting_seven_sessions","outcome":None,
            "order":None,"probability_of_profit":None,
            "hypothesis":"verified_financial_change_precedes_price_repricing"})
    outcome_status=update_outcomes(state,price_feed,observed)
    state["last_run_utc"]=observed
    return {"version":VERSION,"mode":"RESEARCH_ONLY_NO_ORDERS",
            "status":"research_complete" if not errors else "partial_company_source_errors",
            "last_run_utc":observed,"coverage":{**source,"reviewed":reviewed,
            "verified_inflections":verified,**outcome_status},
            "errors":errors,"state":state}


def report_md(result):
    cov=result.get("coverage",{})
    lines=["# Quiet Money — Filing-FIRST company-change radar","",
      "Research only. Never sends orders, upgrades a paper model, or estimates "
      "unvalidated win probabilities.","",
      "Status: "+result["status"],
      "New SEC filings examined: "+str(cov.get("reviewed",0)),
      "Verified fundamental changes observed: "+str(cov.get("verified_inflections",0)),
      "Filings deferred due review capacity: "+str(cov.get("deferred_unreviewed","n/a")),
      "Forward outcomes resolved: "+str(cov.get("resolved_now",0)),
      "",
      "| Company | First observed UTC | 5d price at first observation | Research classification | Result |",
      "|---|---|---:|---|---|"]
    for s in result["state"]["signals"]:
        p=s["price_at_discovery"]
        lines.append("| "+s["ticker"]+" | "+s["first_observed_utc"]+
            " | "+str(p.get("five_session_change_pct","n/a"))+
            " | "+s["research_priority"]+
            " | "+s["status"]+" |")
    lines.extend(["","### Integrity",
        "Event time starts when THIS scanner first observes a verified SEC filing.",
        "An event cannot be backdated to a company's filing date, and a "
        "later refetch does not rewrite its initial observation.",
        "Missing data is unknown, never a win or a zero return.",
        "No fundamental strategy is profitable or trade-ready until prospective "
        "outcomes beat a matched control, net of credible costs.",
        "SEC identity contact (EDGAR_CONTACT) is required for live discovery."])
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--previous",default="")
    p.add_argument("--out-dir",default="filing_first_output")
    args=p.parse_args()
    prior=None
    if args.previous and Path(args.previous).exists():
        prior=json.loads(Path(args.previous).read_text())
    result=research_once(prior=prior)
    out=Path(args.out_dir)
    out.mkdir(parents=True,exist_ok=True)
    (out/"filing_first_state.json").write_text(
        json.dumps(result["state"],indent=2,sort_keys=True)+"\n")
    (out/"filing_first_latest.json").write_text(
        json.dumps({k:v for k,v in result.items() if k!="state"},indent=2,sort_keys=True)+"\n")
    (out/"filing_first_report.md").write_text(report_md(result))
    print(report_md(result))
    return 2 if result["status"]=="official_source_unavailable" else 0


if __name__=="__main__":
    raise SystemExit(main())
