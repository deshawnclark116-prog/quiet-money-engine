"""Offline adversarial contract tests for SEC filing-FIRST research."""
from __future__ import annotations
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
import unittest

from research.autopilot.filing_first import (
    VERSION, contact_valid, parse_master_index, master_url, match_listed_ciks,
    choose_filings, qualified_event, price_snapshot, validate, research_once,
    update_outcomes, sec_recent_index,
)
from research.autopilot.test_entry_audit import bars

NOW=datetime(2026,11,17,22,15,tzinfo=timezone.utc)
ACC="0000123456-26-000001"
RAW="CIK|Company Name|Form Type|Date Filed|Filename\n"+(
 "123456|Real Inc|10-Q|2026-11-17|edgar/data/123456/"+ACC+".txt\n")


def source(now):
    d=now.date().isoformat()
    return ([{"cik":123456,"ticker":"AAA","accession":ACC,
            "form":"10-Q","filed_date":d,"filename":"edgar/data/123456/"+ACC+".txt"}],
            {"index_days_observed":[d],"index_days_unavailable":[]})


def fake_event(seen):
    return {"event_id":ACC,"source":"sec_primary","evidence_status":"verified",
            "polarity":"positive","observed_at":seen,
            "trade_action":"none","research_only":True,
            "source_url":"https://www.sec.gov/Archives/edgar/data/123456/"+ACC.replace("-","")+"/",
            "evidence":{"revenue_growth_pct":50.,
                        "operating_cash_flow_usd":3000000}}


def good_research(ticker,*,now_utc):
    return {"classification":"research_incomplete","verified_primary_events":[fake_event(now_utc)],
            "metrics":{},"risks":[]}


def flat_prices(ticker,days):
    start=date(2026,5,1)
    return bars(n=180,start=start,close=5.0,volatility=.01)


def run(prior=None,company_research=good_research,price_feed=flat_prices,now=NOW):
    return research_once(now=now,contact="Research Operator research@realmail.org",
            index_loader=source,ticker_map_loader=lambda:{"AAA":{"cik":123456}},
            listed_loader=lambda:{"AAA"},company_research=company_research,
            price_feed=price_feed,prior=prior)


class SECFirstContracts(unittest.TestCase):
    def test_requires_real_contact(self):
        for bad in ("","Company contact@example.com","your name your@email.com",
                    "tool nobody@users.noreply.github.com","placeholder@foo.com"):
            self.assertFalse(contact_valid(bad))
        self.assertTrue(contact_valid("QuietMoneyEngine Research <contact@realmail.org>"))

    def test_master_index_strict_form_day_cik_and_accession(self):
        source_text=RAW+"0|Fake|10-Q|2026-11-17|edgar/data/0/"+ACC+".txt\n"
        source_text+="123456|Real Inc|8-K|2026-11-17|edgar/data/123456/"+ACC+".txt\n"
        source_text+="123456|Real Inc|10-Q|2026-11-16|edgar/data/123456/"+ACC+".txt\n"
        found=parse_master_index(source_text,expected_day="2026-11-17")
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]["accession"],ACC)
        self.assertIn("2026/QTR4/master.20261117.idx",master_url("2026-11-17"))

    def test_sec_index_404_does_not_fabricate_no_filings(self):
        class Response:
            status_code=404
            text=""
        with self.assertRaisesRegex(RuntimeError,"all_SEC_master_index_dates_unavailable"):
            sec_recent_index(NOW,"Researcher contact@realmail.org",
                get=lambda *args,**kwargs:Response())

    def test_ambiguous_share_classes_rejected_not_guessed(self):
        lookup={"A":{"cik":123456},"B":{"cik":123456},"AAA":{"cik":999}}
        mapping=match_listed_ciks(lookup,{"A","B","AAA"})
        self.assertNotIn(123456,mapping)
        self.assertEqual(mapping[999],"AAA")

    def test_filing_selection_no_price_no_lookahead(self):
        filings,_=source(NOW)
        ordered,meta=choose_filings(filings,{123456:"AAA"},{},35)
        self.assertEqual(ordered[0]["ticker"],"AAA")
        self.assertEqual(meta["deferred_unreviewed"],0)
        self.assertEqual(choose_filings(filings,{123456:"AAA"},{ACC:{}},35)[0],[])

    def test_no_contact_blocks_before_any_access(self):
        def forbidden(*x,**kw):raise AssertionError("network_was_called")
        result=research_once(now=NOW,contact="",index_loader=forbidden,
            ticker_map_loader=forbidden,listed_loader=forbidden,
            company_research=forbidden,price_feed=forbidden)
        self.assertEqual(result["status"],"blocked_missing_real_SEC_contact")
        self.assertEqual(result["state"]["signals"],[])

    def test_new_financial_change_discovered_before_price_screen(self):
        x=run(price_feed=lambda t,n:[])
        self.assertEqual(x["status"],"research_complete")
        self.assertEqual(x["coverage"]["verified_inflections"],1)
        self.assertEqual(len(x["state"]["signals"]),1)
        s=x["state"]["signals"][0]
        self.assertEqual(s["price_at_discovery"]["status"],
                         "missing_completed_benchmark_aligned_history")
        self.assertEqual(s["first_observed_utc"],NOW.isoformat())
        self.assertIsNone(s["order"])
        self.assertIsNone(s["probability_of_profit"])
        self.assertEqual(s["status"],"awaiting_seven_sessions")

    def test_price_extended_is_still_logged_not_promoted(self):
        x=run()
        self.assertEqual(x["coverage"]["verified_inflections"],1)
        self.assertIn(x["state"]["signals"][0]["research_priority"],
                       {"verified_change_not_yet_extended",
                        "verified_change_watch_only"})
        self.assertEqual(x["state"]["signals"][0]["order"],None)

    def test_weak_financial_event_not_invented(self):
        no=lambda t,now_utc:{"classification":"research_incomplete",
                              "verified_primary_events":[],"risks":[]}
        x=run(company_research=no)
        self.assertEqual(x["state"]["signals"],[])
        self.assertEqual(x["coverage"]["reviewed"],1)
        self.assertEqual(x["coverage"]["verified_inflections"],0)
        self.assertEqual(len(x["state"]["filings"]),1)

    def test_company_risk_block_prevents_signal(self):
        def risk(ticker,now_utc):
            return {"classification":"risk_blocked",
                    "verified_primary_events":[fake_event(now_utc)],
                    "risks":[{"risk_code":"bankruptcy"}]}
        x=run(company_research=risk)
        self.assertEqual(x["coverage"]["verified_inflections"],0)

    def test_positive_event_must_match_discovered_accession_and_seen_timestamp(self):
        filing=source(NOW)[0][0]
        e=fake_event(NOW.isoformat())
        bad=deepcopy(e);bad["event_id"]="0000123456-26-000999"
        self.assertIsNone(qualified_event(
            {"verified_primary_events":[bad]},filing,NOW.isoformat()))
        bad=deepcopy(e);bad["observed_at"]="2026-11-16T22:00:00+00:00"
        self.assertIsNone(qualified_event(
            {"verified_primary_events":[bad]},filing,NOW.isoformat()))

    def test_new_state_reuses_true_first_seen_and_no_retroactive_duplication(self):
        a=run()
        first=deepcopy(a["state"]["signals"][0])
        later=NOW+timedelta(days=1)
        b=run(prior=deepcopy(a["state"]),now=later)
        self.assertEqual(len(b["state"]["signals"]),1)
        self.assertEqual(b["state"]["signals"][0]["first_observed_utc"],
                         first["first_observed_utc"])
        self.assertEqual(b["coverage"]["reviewed"],0)
        self.assertEqual(b["state"]["filings"][ACC]["first_observed_utc"],
                         first["first_observed_utc"])

    def test_prior_state_corruption_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"corrupt"):
            validate({"version":"another_experiment","schema":1,
                      "filings":{},"signals":[]})

    def test_no_verified_company_when_upstream_unavailable(self):
        def error(ticker,*,now_utc):
            raise ConnectionError("SEC unavailable")
        x=run(company_research=error)
        self.assertEqual(x["status"],"partial_company_source_errors")
        self.assertEqual(x["state"]["signals"],[])
        self.assertEqual(x["state"]["filings"],{})
        self.assertEqual(x["coverage"]["reviewed"],0)

    def test_after_seven_future_sessions_costs_and_no_future_leakage(self):
        x=run()
        self.assertEqual(x["coverage"]["pending"],1)
        st=x["state"]
        # Reference observation 11/17, future series extends late Nov.
        complete=flat_prices("AAA",180)
        future_date=complete[-1]["date"]
        # Deliberately deliver a very late asof so 7 session outcomes exist.
        later="2026-12-10T23:00:00+00:00"
        got=update_outcomes(st,flat_prices,later)
        self.assertEqual(got["resolved_now"],1)
        outcome=st["signals"][0]["outcome"]
        self.assertEqual(outcome["status"],"evaluated")
        self.assertLess(outcome["net_return_pct"],0)
        self.assertEqual(st["signals"][0]["status"],"resolved")

    def test_halted_stock_missing_exchange_day_is_never_a_win(self):
        x=run()
        state=x["state"]
        def feed(ticker,days):
            stock=flat_prices(ticker,days)
            if ticker=="AAA":
                stock=[b for b in stock if b["date"]!="2026-11-23"]
            return stock
        outcome=update_outcomes(state,feed,"2026-12-10T23:00:00+00:00")
        self.assertEqual(outcome["resolved_now"],0)
        self.assertGreaterEqual(outcome["missing_price_coverage"],1)
        self.assertEqual(state["signals"][0]["status"],"awaiting_seven_sessions")
        self.assertIsNone(state["signals"][0]["outcome"])

    def test_missing_benchmark_prevents_outcome_invention(self):
        state=run()["state"]
        def feed(ticker,days):
            return [] if ticker=="SPY" else flat_prices(ticker,days)
        outcome=update_outcomes(state,feed,"2026-12-10T23:00:00+00:00")
        self.assertEqual(outcome["resolved_now"],0)
        self.assertEqual(outcome["pending"],1)

    def test_reported_risk_blocks_even_when_classification_incomplete(self):
        def partially_reviewed(ticker,*,now_utc):
            return {"classification":"research_incomplete",
                    "verified_primary_events":[fake_event(now_utc)],
                    "risks":[{"risk_code":"share_count_growth_over_20pct"}]}
        self.assertEqual(run(company_research=partially_reviewed)["state"]["signals"],[])

    def test_all_official_sources_missing_not_mistaken_as_zero_events(self):
        def fail(now):raise RuntimeError("index down")
        x=research_once(now=NOW,contact="Oper contact@realmail.org",
            index_loader=fail)
        self.assertEqual(x["status"],"official_source_unavailable")
        self.assertNotIn("verified_inflections",x)


if __name__=="__main__": unittest.main()
