import os
import unittest
from unittest.mock import patch
from research.long_horizon.live_sec import extract_receipts,extract_regulatory_alerts,research_ticker

RECEIVED="2026-11-10T20:00:00+00:00"

class SecAdapterTests(unittest.TestCase):
    def test_sec_xbrl_cash_and_ytd_filter(self):
        raw={"facts":{"us-gaap":{
            "CashAndCashEquivalentsAtCarryingValue":{"units":{"USD":[
                {"end":"2026-09-30","filed":"2026-10-30","accn":"a1","form":"10-Q","val":21000000}]}},
            "NetCashProvidedByUsedInOperatingActivities":{"units":{"USD":[
                {"start":"2026-01-01","end":"2026-09-30","filed":"2026-10-30","accn":"a1","form":"10-Q","val":-2000000},
                {"start":"2025-01-01","end":"2025-12-31","filed":"2026-03-01","accn":"a2","form":"10-K","val":-3000000}]}},
        }}}
        out=extract_receipts(raw,RECEIVED)
        self.assertEqual(len(out),2)
        self.assertEqual({x["period_basis"] for x in out},{"instant","annual"})
        self.assertTrue(all(x["first_seen_at"]==RECEIVED for x in out))
    def test_obvious_SEC_alert_is_recorded_not_generic_8k(self):
        s={"filings":{"recent":{"form":["8-K","8-K","25-NSE"],
                                   "items":["2.01","4.02",""],
                                   "accessionNumber":["a1","a2","a3"]}}}
        alerts=extract_regulatory_alerts(s,RECEIVED)
        self.assertEqual({x["risk_code"] for x in alerts},{"accounting_restatement","exchange_delisting"})
    def test_reconstructs_true_q2_cashflow_instead_of_treating_ytd_as_quarter(self):
        from research.long_horizon.verified_financial_events import extract_verified_inflections
        current="0000123456-26-000001"
        prior="0000123456-25-000001"
        data={"facts":{"us-gaap":{
          "RevenueFromContractWithCustomerExcludingAssessedTax":{"units":{"USD":[
            {"start":"2026-04-01","end":"2026-06-30","filed":"2026-08-01","accn":current,"form":"10-Q","val":40000000},
            {"start":"2025-04-01","end":"2025-06-30","filed":"2025-08-01","accn":prior,"form":"10-Q","val":25000000}]}},
          "NetCashProvidedByUsedInOperatingActivities":{"units":{"USD":[
            {"start":"2026-01-01","end":"2026-03-31","filed":"2026-05-01","accn":"0000123456-26-000000","form":"10-Q","val":2000000},
            {"start":"2026-01-01","end":"2026-06-30","filed":"2026-08-01","accn":current,"form":"10-Q","val":8000000},
            {"start":"2025-01-01","end":"2025-03-31","filed":"2025-05-01","accn":"0000123456-25-000000","form":"10-Q","val":1000000},
            {"start":"2025-01-01","end":"2025-06-30","filed":"2025-08-01","accn":prior,"form":"10-Q","val":3000000}
          ]}}
        }}}
        seen="2026-08-02T23:00:00+00:00"
        receipt=extract_receipts(data,seen)
        cash=[r for r in receipt if r["metric"]=="operating_cash_flow_usd"
              and r["period_basis"]=="quarter"]
        self.assertEqual(len(cash),4)
        current_cf=next(r for r in cash if r["accession"]==current)
        prior_cf=next(r for r in cash if r["accession"]==prior)
        self.assertEqual(current_cf["value"],6000000)
        self.assertEqual(prior_cf["value"],2000000)
        self.assertEqual(current_cf["derivation"],"same_tag_YTD_difference")
        self.assertEqual(len(current_cf["component_accessions"]),2)
        filings={"filings":{"recent":{"form":["10-Q"],
                  "filingDate":["2026-08-01"],
                  "accessionNumber":[current]}}}
        events=extract_verified_inflections(receipt,filings,seen,cik="123456")
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["event_id"],current)
        self.assertEqual(events[0]["evidence"]["operating_cash_flow_usd"],6000000)
        self.assertEqual(events[0]["evidence"]["prior_comparable_operating_cash_flow_usd"],2000000)

    def test_future_or_mismatched_fiscal_ytd_cannot_generate_discrete_quarter(self):
        current="0000123456-26-000001"
        data={"facts":{"us-gaap":{
          "NetCashProvidedByUsedInOperatingActivities":{"units":{"USD":[
            {"start":"2026-01-01","end":"2026-06-30","filed":"2026-08-01","accn":current,"form":"10-Q","val":8000000},
            # A later/amended Q1 and a different fiscal-start Q1 must NOT
            # be used as the prior component.
            {"start":"2026-01-01","end":"2026-03-31","filed":"2026-08-04","accn":"later","form":"10-Q","val":2000000},
            {"start":"2026-02-01","end":"2026-04-30","filed":"2026-05-01","accn":"wrong_fiscal","form":"10-Q","val":1000000}
          ]}}
        }}}
        receipts=extract_receipts(data,"2026-08-02T23:00:00+00:00")
        self.assertFalse(any(r["accession"]==current and
            r["period_basis"]=="quarter" for r in receipts))

    def test_fresher_standardized_tag_beats_stale_older_alternative(self):
        data={"facts":{"us-gaap":{
          "RevenueFromContractWithCustomerExcludingAssessedTax":{"units":{"USD":[
            {"start":"2025-01-01","end":"2025-03-31","filed":"2025-05-01","accn":"old","form":"10-Q","val":10000000}]}},
          "Revenues":{"units":{"USD":[
            {"start":"2026-07-01","end":"2026-09-30","filed":"2026-11-15","accn":"fresh","form":"10-Q","val":30000000}]}}
        }}}
        revenues=[r for r in extract_receipts(data,"2026-11-17T23:00:00+00:00")
                  if r["metric"]=="revenue_usd"]
        self.assertEqual(revenues[0]["accession"],"fresh")
        self.assertEqual(revenues[0]["value"],30000000)

    def test_missing_EDGAR_contact_fails_closed_without_fetch(self):
        with patch.dict(os.environ,{"EDGAR_CONTACT":"example@invalid.example"}):
            x=research_ticker("TEST")
        self.assertEqual(x["classification"],"insufficient_evidence")
        self.assertFalse(x["long_term_flag"])

if __name__=="__main__":unittest.main()

