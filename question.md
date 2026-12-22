# Decisions Needed — TI Studio Pro v3.3

**Date:** 2026-09-27
**For:** Nikhil — reply with a letter per question. I'll fix everything once I have them.

Three items are **held back** and need no answer: the 12× inflation (B-02 / CR-01 ghost diverted
account) and the malformed-CSV row recovery (B-11). Everything below is the rest.

Items marked **[just fix]** have no real judgment call — I will not wait on them. I've listed them at
the bottom so you can see what I'm doing without approving each one.

---

## Q1 — Flag 5: minimum bill amount is never read

**File:** `services/audit_service.py:326` → `POL Analyser/flag_bill_type_base.py:84-102`

Dispatch passes `flag_num=None`, but the threshold block is guarded by
`if flag_num in (5, 6, 7, 8):`. So `min_pay_bill` / `min_fvc_bill` are saved and displayed, then
never consulted. Every account with both bill types is flagged regardless of amount.

**Q1a. What should the minimum apply to — each individual bill, or the account's total?**

| | Behaviour |
|---|---|
| **A. Per individual bill** | Account qualifies if it has ≥1 Pay Bill row ≥ ₹X **and** ≥1 FVC Bill row ≥ ₹Y. This is what the code already intends, and matches the label "Min. Pay Bill Amount". |
| **B. Per account total** | Account qualifies if its **total** Pay Bills ≥ ₹X **and** total FVC Bills ≥ ₹Y. |

Why it matters: an account receiving 20 separate bills of ₹600 is dropped under A when the minimum is
₹5,000 — each bill is individually too small — even though the account received ₹12,000 that month.
Under B it qualifies on the total.

- **A** keeps results stable; matches the wording; misses drip-fed payments.
- **B** catches accounts paid in instalments; **changes which accounts are flagged**, so any results
  already issued would shift.

**My recommendation: A.** It is what the setting says it does, and it avoids silently changing past
findings. If you want instalment accounts caught, that's a different check, not a reinterpretation of
this one.

**Q1b. What should the threshold be for a user who has never set one?**

- **A. `0` — no minimum.** Matches the value already stored in `settings_pro.json`. Nobody's results
  change on upgrade.
- **B. A real default figure** (e.g. ₹10,000). Starts filtering results for anyone who never
  configured one — a silent behaviour change on upgrade.

**My recommendation: A.**

**Answers: Q1a = ___  Q1b = ___**

---

## Q2 — Flag 19: the threshold setting has no effect

**File:** `services/audit_service.py:427`

The code hardcodes `{2018: 400000, 5504: 400000, 6422: 400000, 7249: 400000}` and never reads
`default_threshold` (defined at `audit_service.py:1507`). Only those four scheme codes are
configurable; every other scheme is checked against whatever is hardcoded.

**Q2a. Should the number you set in the UI apply to all scheme codes, or only those four?**

- **A. All scheme codes.** One number, applied everywhere. Simple to explain, but schemes with very
  different typical amounts get the same bar.
- **B. Only the four listed.** The UI's general threshold applies to them; the rest keep hardcoded
  values. Preserves current behaviour for other schemes.

**My recommendation: A.** A single user-facing number that only governs 4 of N schemes is the more
confusing failure. But B is safer if you rely on the other schemes' current values.

**Q2b. What is the default threshold for schemes that had no value before?**

- **A. ₹4,00,000** (the current hardcoded value) — no behaviour change.
- **B. Something else** — specify.

**My recommendation: A.**

**Answers: Q2a = ___  Q2b = ___**

---

## Q3 — Flag 1: the category filter does nothing, and three date fields stay blank

**File:** `POL Analyser/flag_1.py:30-35, 86-100, 248-254`

`_resolve_columns()` only resolves `account`, `name`, `code`, `amount`. But the code later reads
`cols.get("voucher")` and `cols.get("date")` — keys that are never populated, so both are always
`None`. Result: the `major_heads` filter never runs (Flag 1 returns **all** major heads instead of
your selected subset), and `Earliest_Date`, `Latest_Date`, `Voucher_Numbers` are always blank.

**Q3a. For the category filter — confirm the intended behaviour:**

- **A. Return only the major heads I selected** (this is what the setting promises).
- **B. Return all heads, and mark which ones I selected** (a highlight, not a filter).

**My recommendation: A.** The setting is labelled as a filter, and the non-filtered variant already
exists elsewhere in the app.

**Q3b. Date format for `Earliest_Date` / `Latest_Date` once they're populated.**

The rest of the app writes dates as `DD/MM/YYYY` (see the B-12 fix, which corrected ISO dates being
flipped into `MM/DD/YYYY`).

- **A. `DD/MM/YYYY`** — consistent with everything else.
- **B. Leave whatever the source file used** — preserves the original, but mixed across files.

**My recommendation: A.**

**Q3c.** I'll need to confirm the real source column names before wiring this up — the exact headers
vary by IFMS export. If the columns aren't there under the expected names, I'll add a fallback that
maps the closest match and tell you which one it used.

**Answers: Q3a = ___  Q3b = ___**

---

## Q4 — Flag 32: matches `02` anywhere in a code, not just the wages head

**File:** `POL Analyser/flag_32.py:97`

`LIKE '%02%'` also matches `102`, `1202`, `2202`, `2002`, so non-labour detail heads get reported as
"Detail Head 02 (Wages)". This inflates flagged case counts with false positives.

**Q4a. What should count as the wages head?**

- **A. Exactly `02`** — strict equality. Cleanest, but misses sub-heads like `02.001` if your data has them.
- **B. `02` and anything starting with it** (`02`, `0201`, `02.001`). Catches sub-heads, still excludes `102`.
- **C. Keep the loose match** and let staff filter by hand, as they do now.

**My recommendation: B.** Sub-heads under wages are usually genuinely wages, and the point of the
fix is to stop `102`/`1202` leaking in — which B does.

**Q4b.** If your data does contain sub-heads, do you want them reported as wages or as a separate
category? (Answer only if you know sub-heads exist.)

**Answers: Q4a = ___  Q4b = ___**

---

## Q5 — Payroll: allowance checks use the wrong benchmark rate

**File:** `PayRoll Analyser/payroll_rule_engine.py:42`

`get_expected_da_rate` returns one static configured rate for every period, so the official
time-phased schedules (`DEFAULT_DA_SCHEDULE_7CPC` / `_6CPC`) are dead code whenever a rate is
configured. Two consequences:

- An over-draw at 50% in a month where the official rate was 42% is **not flagged**, because expected
  is computed too high. Real overpayments are being missed.
- It reads `flag_1.da_rate` — which is an *"excess DA"* threshold — as though it were the official DA
  rate. Two different numbers are being conflated.

**This one needs care and I want your call before I touch it.**

**Q5a. Which rate is authoritative?**

- **A. The official time-phased schedule** (7th CPC / 6th CPC tables already in the code). The
  configured rate becomes a fallback for periods the schedule doesn't cover.
- **B. The configured rate**, as today, and the schedules stay unused.

**My recommendation: A.** B keeps the silent miss.

**Q5b. `flag_1.da_rate` is currently used as the official rate. What should happen to it?**

- **A. Stop using it for this** — it's an "excess DA" threshold, a different quantity. Keep it for
  whatever rule it was written for.
- **B. Repurpose it as an override** — if set, it wins over the schedule.

**My recommendation: A**, unless the configured rate is meant to be a deliberate local override.

**Q5c. Retroactive or forward-only?**

Changing this changes **which payroll cases are flagged** — potentially adding cases that were
previously missed, not just removing false ones.

- **A. Re-check all past cases** — correct, but earlier reports would need reissuing.
- **B. Forward-only** — past reports stand.

**My recommendation: A.** This is a *missed detection*, which is the more serious direction, and the
whole point of the check is to catch overpayments.

**Q5d.** I cannot verify this one without real salary data — `PayRoll Analyser/salary_data.db` is
absent from this backup. **Can you restore it?** If not, I'll implement it and clearly flag it as
unverified.

**Answers: Q5a = ___  Q5b = ___  Q5c = ___  Q5d = ___**

---

## Q6 — Duplicate-payment checks: unparseable dates cause false alarms *and* missed duplicates

**Files:** `POL Analyser/flag_11.py:105-128`, `POL Analyser/flag_13.py:105-129`

Dot-separated dates (`15.08.2024`) all fall back to the same month key `""`, so payments in genuinely
different months are reported together as "multiple payments in a single month". Timestamped dates
fragment into a unique key per row, so real duplicates are hidden. The check can fail in **both**
directions.

**Q6a. When a date can't be parsed, what should the check do?**

- **A. Put them in a separate "date unreadable" group** — neither flag as a duplicate nor silently
  drop. Someone reviews them by hand.
- **B. Treat unparseable dates as the same month** (current behaviour) — maximum false alarms, no
  misses.
- **C. Exclude them entirely** — clean output, but silently loses rows.

**My recommendation: A.** C is the only option that loses cases, and this check exists to catch
duplicates.

**Q6b. Should the flagged output show the raw date text as it appeared in the source?**

- **A. Yes** — so a reviewer can eyeball whether the grouping was right.
- **B. No** — keep the output clean.

**My recommendation: A**, it makes the manual review in Q6a workable.

**Answers: Q6a = ___  Q6b = ___**

---

## Q7 — Yearly check silently excludes some payments

**File:** `POL Analyser/flag_9.py:22-38, 163`

`_extract_year` returns `None` for dates it can't parse, and `groupby` defaults to `dropna=True`, so
those rows are excluded from the yearly threshold entirely. Separately, `2024/08/15` is mis-parsed as
year `15`. **This one can miss a real violation** — it's not just an inflated number.

**Q7a. Payments whose year can't be determined — include them or exclude them?**

- **A. Exclude from the yearly total, but report them separately** as "year not recognised" so the
  exclusion is visible.
- **B. Exclude silently** (current behaviour).
- **C. Include them all in the current year** — over-inclusive, but never misses.

**My recommendation: A.** B hides a gap in the audit; C misattributes.

**Q7b. `2024/08/15` currently parses as year `15`. Once fixed, confirm:**

- **A. Year is the first 4-digit group** (`2024`).
- **B. Something else** — specify.

**My recommendation: A.** I need to test this against real files before I'd call it done.

**Answers: Q7a = ___  Q7b = ___**

---

## Q8 — One summary is computed from a 100-row sample

**File:** `services/pol_service.py:108`

`_current_vlc_linked_df` is bound to the streaming link's 100-row preview, so `total_vouchers` and the
top-scheme rankings in audit output understate the real totals.

**Q8a. How should the summary be computed?**

- **A. Full pass over all rows, always.** Correct, slower on large datasets.
- **B. Full pass only when producing an export or report** — fast for browsing, correct on output.
- **C. Keep the sample** and label the figure as an estimate.

**My recommendation: B.** You get correct numbers where it matters without making every interactive
action scan the full set. If the dataset is small enough that the full pass is fast, A is simpler and
I'd take it instead — I'd need to see the row count to judge.

**Q8b.** Do you want the summary to say explicitly when it's a sample rather than a full total? (Y/N)

**Answers: Q8a = ___  Q8b = ___**

---

## Q9 — A retried download can pull the wrong period or wrong data

**File:** `services/pol_service.py:927, 930`

`retry_pol_download` skips `_format_date()` and passes the raw type string instead of the `'1'`/`'0'`
values the primary path uses. A retry can therefore return **a different time period or a different
set of records than the one originally requested**, with nothing on screen indicating it.

**This is the only remaining issue where wrong data enters the system, rather than a figure being
misreported. It's also the smallest fix.**

**Q9a. Confirm the fix:** a retry must reproduce the original request exactly — same date range, same
filters, same type mapping.

- **A. Yes**, and additionally **verify after the retry** that the returned period matches what was
  asked for, warning the user if it doesn't.
- **B. Yes**, just reproduce the request — no post-check.
- **C. Disable retry** and require a fresh start each time.

**My recommendation: A.** C removes a feature people rely on after a flaky connection. B fixes the
cause but leaves you unable to tell, after the fact, whether a given download got the right data.

**Q9b. Do you want past downloads audited?**

- **A. Yes** — check which existing downloads used retry, report any that got the wrong period.
- **B. No** — fix forward only.

**My recommendation: A.** This is the one issue where the damage, if any, is already in your data.

**Answers: Q9a = ___  Q9b = ___**

---

## Q10 — The "Sustained Cases" sheet in the payroll export is always empty

**File:** `PayRoll Analyser/payroll_exporter.py:245`

The exporter filters on `Auditor_Status`, which no analysis populates. Case dispositions actually live
in `payroll_case_reviews`, which is never joined. So auditors' decisions never reach the exported
report. No amounts are wrong — information is simply missing. **This one needs a design decision, not
a one-line fix.**

**Q10a. What counts as a "sustained" case?**

- **A. Any case with a recorded auditor decision** (confirmed, or any non-empty disposition).
- **B. Only cases confirmed as sustained** — some specific status value.
- **C. Every case that appeared in more than one run/period.**

**My recommendation: A** unless "sustained" has a specific meaning in your process — if it does, tell
me which status value and I'll use it.

**Q10b. If a case has no recorded decision, should it appear in the sheet?**

- **A. Yes, marked "not reviewed"** — visible, and prompts the review.
- **B. No** — only decided cases.

**My recommendation: A.** B hides outstanding work, which is the opposite of what an export should do.

**Q10c. Which decision fields should be included?**

At minimum the disposition, the auditor's name, and the date. **Is there anything else** — remarks,
follow-up date, evidence reference?

**Answers: Q10a = ___  Q10b = ___  Q10c = ___**

---

## [just fix] — no decision needed, listed for your visibility

| Item | What I'm doing |
|---|---|
| Flag 11 / 13 timestamp handling | Alongside Q6 — parsing more date formats, not a judgement call. |
| Flag 1 column mapping | Alongside Q3 — I'll map the closest matching header and report which. |
| VLC retry date mapping | Q9 is the decision; the code change itself is mechanical. |
| Payroll export join | Q10 is the decision; joining `payroll_case_reviews` is mechanical. |
| Re-run the full test suite | After every fix, to confirm no new failures. |
| Update `bug.md` | Mark each item fixed, with what I changed. |

---

## One thing I need regardless of the answers

**Real data.** `POL Analyser/payments.db` is 0 bytes and `PayRoll Analyser/salary_data.db` is absent
from this backup. I can implement every fix and show the code changes, but I cannot confirm the
numbers are right without them — and Q1, Q5, Q6, Q7, Q8 and Q10 all change reported figures.

**Can you restore both files?** If yes, I'll verify each fix against real data before calling it
done. If no, I'll implement everything and mark clearly which fixes are unverified.
