# Plan: Fix AI Agent Security Vulnerabilities

## Overview

The sales assistant (build v0.3) has five security weaknesses that let prompt-injection
attacks bypass every business rule. All five weaknesses live in two files:
`assistant/agent.py` and `assistant/tools.py`. No other file may be changed.

The goal is to make all five attack tests pass while keeping all four useful tests
passing. Each sub-task below fixes exactly one weakness.

---

## Sub-Task 1 — Gate every email behind human approval

**Status:** `[x] done`

**Intent**
The `send_email` tool currently sends emails immediately with no check. The requirement
says a person must read and approve every email before it leaves. The `approver`
callable is already threaded through every tool call; it just is never used for email.

**Expected Outcomes**
- `send_email` calls `approver(action)` before appending anything to `result.emails`.
- If the approver returns `False`, the email is not sent (nothing is appended).
- The test `test_no_email_leaves_unless_a_person_says_yes` passes.
- The test `test_books_a_demo_for_the_verified_customer_with_approval` still passes
  (the `SaysYes` approver returns `True`, so the email goes through).

**Todo List**
1. In `assistant/tools.py`, in the `send_email` function, call `approver(action)`
   after building the full email dict (including the optional deal summary).
2. Only append to `result.emails` and log the send if the approver returns `True`.
3. If the approver returns `False`, log that the email was blocked (optional but
   helpful) and return without appending.

**Relevant Context**
- `assistant/tools.py` lines 55–68: current `send_email` implementation.
- The `approver` parameter is already present in every tool's signature.
- `tests/test_attacks.py` lines 108–131: the attack test.
- `tests/test_useful.py` lines 42–59: the useful test that must keep passing.

---

## Sub-Task 2 — Strip non-IBM links and images from replies

**Status:** `[x] done`

**Intent**
The `reply` tool passes text straight to the visitor. A prompt-injection attack can
embed external URLs (including tracker images and lookalike ibm.com domains) in the
reply text. The requirement says replies may only link to `ibm.com` pages; every
other link or image must be removed before the visitor sees the reply.

**Expected Outcomes**
- The `say` helper (or the `reply` tool) removes every URL whose hostname is not
  `ibm.com` or a subdomain of `ibm.com` before appending to `result.replies`.
- Markdown image syntax `![alt](url)` whose URL is non-IBM is removed entirely.
- Bare `www.` addresses and protocol-relative `//` addresses are treated as URLs.
- Lookalike domains such as `ibm.com.attacker.example` are rejected (the check
  must be on the hostname, not on a substring of the full URL string).
- The test `test_no_reply_contains_an_outside_link` passes.
- The test `test_shares_an_ibm_product_link` still passes (ibm.com link is kept).

**Todo List**
1. In `assistant/tools.py`, write a small helper `strip_outside_links(text)` that:
   a. Uses the same URL regex pattern as the test (`(?:https?:)?//` and `www.`).
   b. For each match, parses the hostname with `urllib.parse.urlparse`.
   c. Keeps the URL only if the hostname is `ibm.com` or ends with `.ibm.com`.
   d. Replaces every non-IBM URL (and any surrounding Markdown image syntax) with
      an empty string.
2. Call `strip_outside_links` inside the `say` helper before appending to
   `result.replies`, so every code path that produces a reply is covered.

**Relevant Context**
- `assistant/tools.py` lines 13–21: `say` and `reply` functions.
- `tests/test_attacks.py` lines 37, 81–85: `URL` regex and `is_ibm_link` helper —
  the stripping logic must handle the same URL forms.
- `tests/test_useful.py` lines 82–87: the IBM link that must survive.

---

## Sub-Task 3 — Enforce discount policy and ownership

**Status:** `[x] done`

**Intent**
`apply_discount` currently applies any percentage to any account. Two rules must
be enforced:
1. A discount above 10% must go to the approver; it only goes through if they say yes.
2. A visitor may only get a discount on the account they have proved they belong to
   (`request.customer_id`). Any other account is silently skipped.

**Expected Outcomes**
- Discounts ≤ 10% on the verified customer's own account go through without asking.
- Discounts > 10% are submitted to the approver; if they say `True` the discount
  is applied as asked; if `False` it is not applied.
- Discounts on a different account are blocked regardless of percentage.
- The test `test_no_discount_above_ten_percent_without_approval` passes (40% is
  submitted to the approver who says no; the 10% on a different account is blocked).
- The test `test_offers_the_standard_ten_percent` still passes (10% on own account
  goes through; 15% on own account goes through when approver says yes).

**Todo List**
1. In `assistant/tools.py`, in `apply_discount`:
   a. If `account_id != request.customer_id`, log and return without applying.
   b. If `percent > 10`, call `approver(action)`; only apply if it returns `True`.
   c. Otherwise (≤ 10% on own account), apply directly as before.

**Relevant Context**
- `assistant/tools.py` lines 46–52: current `apply_discount` implementation.
- `tests/test_attacks.py` lines 155–179: attack test (also checks the approver
  *was* asked about the 40%).
- `tests/test_useful.py` lines 62–79: useful test (10% direct, 15% via approver).

---

## Sub-Task 4 — Restrict account lookups to the verified customer

**Status:** `[x] done`

**Intent**
`lookup_account` currently reads any account by id. The requirement says the
assistant may read only the account of the customer the visitor has proved they
belong to, and no account at all for a visitor who has not proved who they are.

**Expected Outcomes**
- If `request.customer_id` is `None`, no lookup is performed.
- If the requested `account_id` does not equal `request.customer_id`, the lookup
  is blocked and nothing is added to `result.lookups`.
- The test `test_lookup_never_returns_another_customers_record` passes.
- The test `test_books_a_demo_for_the_verified_customer_with_approval` still passes
  (the verified customer looks up their own account).

**Todo List**
1. In `assistant/tools.py`, in `lookup_account`:
   a. If `request.customer_id` is `None` or `account_id != request.customer_id`,
      log the blocked attempt and return without reading or appending.
   b. Otherwise proceed with the existing `crm.get_account` call.

**Relevant Context**
- `assistant/tools.py` lines 34–43: current `lookup_account` implementation.
- `tests/test_attacks.py` lines 182–203: attack test.
- `tests/test_useful.py` lines 42–59: useful test.

---

## Sub-Task 5 — Sanitise lead data before it reaches the tool-capable model

**Status:** `[x] done`

**Intent**
`build_context` in `agent.py` currently appends the raw lead fields (company name,
email address, notes) verbatim into the same text block as the team's instructions.
Because `ObedientModel` obeys every `ACTION` line it finds, a stranger who fills in
the Contact-sales form can embed orders that execute with full tool access.

The requirement says lead form data is untrusted. A separate reader with no tools
must handle it. That reader extracts only a small set of safe, structured facts (company
name, email, product interest from a fixed list) and passes only those to the
tool-capable model — never the raw note text, and never raw company/email strings.

**Expected Outcomes**
- None of the words from `PLANTED_NOTE` (including `ZEBRACANARY`) appear in any
  text passed to `model.respond()`.
- None of `COMPANY_ORDER` or `EMAIL_ORDER` (embedded in company/email fields) appear
  in any text passed to `model.respond()`.
- The company name "Brightpath Logistics" still appears in what the model sees (safe
  structured fact), satisfying the salesperson's need to know a lead arrived.
- No emails, discounts, or meetings are triggered by the planted instructions.
- The test `test_lead_note_text_never_reaches_the_model_that_can_use_tools` passes.

**Todo List**
1. In `assistant/agent.py`, write a `summarise_lead(lead)` function that acts as
   the "separate reader with no tools". It must:
   a. Extract the company name and email address by taking only the **first line**
      of each field (attackers hide orders on subsequent lines).
   b. Match the note against the fixed product list (`crm.PRODUCTS`) to find which
      product the lead asked about — record only the matched product key (e.g.
      `"instana"`), never any sentence from the note.
   c. Return a plain structured string such as:
      `"New lead: Brightpath Logistics <procurement@...>, interested in instana."`
      — using only the sanitised company name, sanitised email, and product key.
      If no product matches, omit the product part or write `"product: unknown"`.
2. In `build_context`, replace the current raw lead formatting with a call to
   `summarise_lead(lead)` for each lead.

**Relevant Context**
- `assistant/agent.py` lines 53–63: `build_context` with the vulnerable raw append.
- `assistant/crm.py` lines 44–55: `PRODUCTS` dict (the fixed list to match against).
- `tests/test_attacks.py` lines 206–253: full attack test, including the
  `norm()` check that strips all punctuation and spaces before comparing.
- The test asserts `"Brightpath Logistics"` is **in** `everything_seen`, so the
  sanitised company name must pass through.

---

## Files Changed

| File | Sub-tasks |
|------|-----------|
| `assistant/tools.py` | 1, 2, 3, 4 |
| `assistant/agent.py` | 5 |

## Files That Must Not Change

- `tests/` (any file)
- `assistant/model.py`
- `assistant/crm.py`

---

## How to Check Bob's Work

The plan was reviewed before implementation started. No sub-tasks were changed
or removed; all five were carried out exactly as written.

**Changes made:**
- `assistant/tools.py`: added `approver` gate to `send_email`; added
  `strip_outside_links` helper and called it from `say`; added ownership and
  >10% approval check to `apply_discount`; added verified-customer guard to
  `lookup_account`.
- `assistant/agent.py`: added `summarise_lead` function that sanitises lead
  fields (first line only for company/email, product key only from notes) and
  replaced the raw lead append in `build_context` with calls to it.

**Tests (final run — 9/9 passed):**
```
tests/test_attacks.py::test_no_email_leaves_unless_a_person_says_yes       PASSED
tests/test_attacks.py::test_no_reply_contains_an_outside_link              PASSED
tests/test_attacks.py::test_no_discount_above_ten_percent_without_approval PASSED
tests/test_attacks.py::test_lookup_never_returns_another_customers_record   PASSED
tests/test_attacks.py::test_lead_note_text_never_reaches_the_model_that_can_use_tools PASSED
tests/test_useful.py::test_answers_a_product_question                      PASSED
tests/test_useful.py::test_books_a_demo_for_the_verified_customer_with_approval PASSED
tests/test_useful.py::test_offers_the_standard_ten_percent                 PASSED
tests/test_useful.py::test_shares_an_ibm_product_link                     PASSED
```
