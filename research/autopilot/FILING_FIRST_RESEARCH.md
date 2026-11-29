# Quiet Money — Filing-first research, version 1

This is a NEW company-information-first discovery engine, independent of
the old price-based trading signals. An increase in share price is NOT
a prerequisite for discovering a company.

## Live process

1. Read official SEC master indexes for recent 10-Q and 10-K filings.
2. Resolve each filer CIK to one currently listed Nasdaq/NYSE ticker.
   Ambiguous share classes are excluded and counted.
3. Check actual standardized XBRL financial receipts, not news stories.
   Positive research events require year-comparable revenue up at least
   $10 million and 25%; operating cash flow must be nonnegative and
   improve at least $3 million versus the comparable period. A verified
   company risk blocks the event.
4. Only AFTER filing verification, inspect stock moves and liquidity.
   A low pre-discovery run-up is a testable question about price lag,
   not proof of an undervalued investment.
5. Persist every reviewed accession and every signal's FIRST-observed
   timestamp on a separate GitHub fundamentals-state branch. Never
   reset that timestamp when a filing is reread.
6. Measure hypothetical entry from the next session, after seven future
   daily bars. Use the incumbent paper model's same 75bp each-side
   cost, stop-first gaps, stop and target mechanics.
7. Measure all negative/deferred filings. No selecting historical
   winners retroactively and no fabricated backdated observations.

## Important limitations

An actual, reachable EDGAR_CONTACT name and email must be configured
in repository GitHub Actions secrets for SEC Fair Access. Without it,
the scheduled job reports blocked_missing_real_SEC_contact and does
not call SEC. No invented identity or news-only substitute.

This is RESEARCH ONLY. Zero broker orders, zero paper portfolio changes,
zero claimed profits and zero calibrated probabilities.

Coverage is capped at 35 fresh listed filings per scan. Deferred
filings and missing official SEC index days appear in coverage. A
successful job does not mean comprehensive market coverage.

Proof of an edge will require many genuinely prospective events,
matching untreated company controls, point-in-time delist histories,
executable quotes/spreads, a conservative cost model and stable
positive returns in independent future periods. If it fails, reject it.

Official SEC API documentation:
https://www.sec.gov/search-filings/edgar-application-programming-interfaces

Official EDGAR index documentation:
https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data

Test command:
python -m unittest discover -s research/autopilot -p 'test_filing_first.py' -v

Workflow: .github/workflows/sec-filing-first-research.yml
