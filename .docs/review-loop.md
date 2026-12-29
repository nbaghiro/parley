# Project review, fixes and cleanup

Use this as an execution brief for the project already open in your workspace. Adapt the examples to its product, stack and release stage. You have the project context. Confirm it against the current checkout and get started.

**Run at least two complete rounds of review, fixes and verification.** Carry the work through cleanup and final checks. Continue past the findings report. After the second round, repeat focused rounds wherever a fix creates new risk or a confirmed issue remains.

## 1. Establish the baseline

- Read the repository instructions, product vision, architecture, current roadmap, known limits, public contracts, setup commands and CI workflows. Check the branch, revision, working tree and any work already in progress. Preserve unrelated changes.
- Summarize what users are promised today, what is planned and what the implementation actually supports. Use the target architecture to spot gaps. Keep unapproved product features and redesigns separate from corrective work.
- Discover the project's normal verification command and run the relevant baseline checks. Record existing failures, skips, timings and coverage where available. If a full baseline is expensive, start with the highest-risk flows and reserve time for a full final run.
- Use isolated, disposable infrastructure and synthetic data. Keep real sends, purchases, paid models, production changes, destructive migrations, publishing, pushes and merges within the user's explicit authorization. Continue independent local work when a dependency is unavailable.

Give a short update with the baseline and execution order. Ask only for decisions that materially change scope, user-visible behavior or external effects.

## 2. Map the product before reviewing individual files

Identify the core roles and the jobs they come to do. Build a small working table with one row per major capability. Include the less visible paths such as scheduled work, settings, exports, account deletion and recovery.

| User goal         | Entry point and actor         | State, permissions and side effects                                           | Failure to exercise         | Evidence or gap                                      |
| ----------------- | ----------------------------- | ----------------------------------------------------------------------------- | --------------------------- | ---------------------------------------------------- |
| Approve an action | Reviewer opens a pending item | Current authority, exact approved payload, durable decision, external receipt | Two clicks during a restart | One decision, one effect, consistent UI after reload |

Trace each critical journey from the real UI, API or public SDK through authorization, domain logic, storage, workers and integrations, then back to what the user sees. Identify which component owns each decision, which data survives a restart, and where a request can be lost, duplicated or observed by the wrong person.

## 3. Round one — normal use and product correctness

Walk the product as a new user, a returning user, a collaborator with different permissions and an operator supporting a failed job. Use realistic data and connect features into complete journeys.

- **Product and interface.** Check onboarding, sensible defaults, public API ergonomics, empty and loading states, validation, accessible controls, cancellation, errors and recovery. Compare behavior across entry points.
- **Architecture.** Trace ownership of state and business rules. Find duplicated decisions, unnecessary abstractions, hidden coupling, obsolete paths and configuration that changes meaning between environments.
- **Data and identity.** Check account boundaries, current permissions, sharing, retention, deletion, secrets, logs and derived copies such as caches, search results, prompts and exports.
- **Execution.** Check transactions, background jobs, approvals, external effects, time limits, retries, usage accounting and the way progress reaches the user.
- **Delivery.** Check setup on a clean checkout, configuration validation, migrations, built artifacts, deployment assumptions, monitoring, actionable errors and the recovery procedure.

Apply the fix loop below as you go. Finish the round by running the affected suites together and reviewing the complete diff.

## 4. Apply this fix loop to every finding

1. **Describe the failure.** Record the actor, starting state, action, expected outcome, actual outcome and user impact. Reference the relevant file or entry point.
2. **Confirm twice.** Reproduce through a public surface when possible, then independently verify the cause in code, persisted state, worker history or an external request log. Mark unverified concerns as hypotheses. Keep style preferences separate from defects.
3. **Prioritize.** Address data loss, cross-account exposure, unauthorized or duplicate effects and blocked core journeys first. Then handle recovery, consistency, maintainability and polish.
4. **Make it fail under test.** Add or strengthen the smallest realistic regression case. Demonstrate that it catches the original behavior when practical. For intermittent failures, control ordering with a barrier or observable event and record the seed.
5. **Fix the owner of the rule.** Make the smallest coherent change that covers every affected caller. Check adjacent paths, stored data, older clients and in-flight work. Update the contract and documentation if behavior changes.
6. **Prove the outcome.** Run the regression, a neighboring success case and a negative case. Inspect what was saved, sent or deliberately withheld. Reopen the finding if the result only works on one surface.
7. **Track the evidence.** Keep a concise working list of severity, finding, proof, fix, regression test and remaining risk. Group related changes so each can be reviewed independently.

## 5. Make realistic end-to-end tests the primary evidence

Audit the suite against the journey table. Identify which behaviors are exercised, where doubles replace real behavior, what each test asserts and what is missing.

- Start critical flows through the product's real interface. Use the actual application, database, migrations, queues, workers and browser where applicable. For libraries, also install the built package into a clean consumer.
- Simulate external boundaries locally. Prefer reusable HTTP services that validate real requests, maintain state, record effects and support controlled failures. Exercise the production adapters, serialization, authentication wiring and retry logic.
- For AI products, validate prompts, tool schemas, arguments, call IDs, results and privacy across turns. Exercise interleaved users, fragmented streams, malformed replies, refusal, rate limits, disconnects and fallback. Fail on unexpected or unused exchanges. Keep live quality evaluation separate, opt-in and budgeted.
- Assert both positive and negative outcomes. Check the visible result after reload, durable records, exact recipients, effect counts, retry keys and absence of unauthorized data. A successful HTTP response alone proves little.
- Keep focused integration and unit tests for contracts, parsers, algorithms, state transitions and edge cases that broad flows cannot localize efficiently. Remove a duplicate only after mapping every distinct assertion, failure mode and platform variation to retained coverage.
- Use isolated fixtures, deterministic time where supported and bounded waits for observable conditions. Repeat high-risk races. Investigate flakes and clean up resources even when a test fails.

## 6. Round two — challenge the repaired system

Start again from the user journeys with fresh inputs. Review the updated implementation as a whole, including unchanged callers. Pick the highest-impact places where two features interact.

| Change one condition                                                     | Verify                                                                        |
| ------------------------------------------------------------------------ | ----------------------------------------------------------------------------- |
| Two users act at once, or two tabs submit the same decision              | One valid transition, correct attribution and no duplicate effect             |
| Permissions, account connection or approved content change while waiting | Authority and payload are rechecked before execution                          |
| A provider commits but the response is lost                              | Safe deduplication or explicit reconciliation before any repeat               |
| A worker stops between a database write and a job notification           | Recovery completes or exposes an actionable failure                           |
| A user cancels, opts out or deletes data while work is queued            | Future effects respect the decision and deleted data stays out of later reads |
| An upgrade happens during an active workflow                             | Existing records and histories remain usable or follow a documented migration |
| A stream drops or another client changes state                           | Refresh and reconnect converge on durable state                               |

Check realistic load, resource cleanup, timeouts and cost where relevant. Reapply the fix loop to every new finding. Preserve old replay fixtures until compatibility is demonstrated.

### Example for a recruiting product

Start from a job description. Review the search plan, source and score candidates, inspect a draft, approve it, deliver through a test mailbox and process a reply. Check each supported approval mode. Verify the candidate timeline, pending work, mailbox records and scheduled follow-ups agree.

Then race two approvals, disconnect the mailbox before dispatch, simulate a lost send receipt, restart the worker and deliver a duplicate reply. Verify a reply or opt-out stops the appropriate follow-ups, a second recruiter cannot see the first recruiter's data, and quiet hours and daily limits survive retries. Use the actual product rules to decide expected outcomes.

## 7. Do a dedicated cleanup pass

- Prefer one cohesive file per concept. Merge tiny pass-through modules and unnecessary wrappers. Preserve meaningful boundaries between public APIs, browser code, server code, workers and independent responsibilities.
- Keep folders shallow, names consistent and the root focused on essentials. Prefer a central `tests/` with `e2e/`, `integration/`, `unit/`, `support/` and `fixtures/` only where useful. Respect framework discovery rules.
- Use double quotes and four spaces for hand-written code wherever the language permits. Enforce the convention through the existing formatter and lint rules. Preserve required syntax, generated output and vendored files.
- Remove stale comments, commented-out code and narration. Keep concise explanations for non-obvious constraints, safety decisions and tradeoffs.
- Remove confirmed dead code, obsolete product variants, unused dependencies, flags, exports and redundant compatibility layers. Check dynamic loading, public consumers, migrations and active workflows before removal.
- Keep the README short and actionable. Prefer a concise `.docs/` index with core guides and deeper material grouped by purpose. Update examples, commands, links, configuration, known limitations and release notes. Avoid creating extra reports that will immediately go stale.

Keep mechanical cleanup distinct from behavioral changes. Recheck imports, build outputs, test discovery and documentation after moves.

## 8. Verify and close the loop

Run the project's full local CI equivalent on the final tree. Include formatting, lint, types, repository checks, unit and integration suites, realistic E2E flows, migration and replay checks, production builds, package or image smoke tests and documentation checks where applicable.

Compare the same measurements before and after. If coverage is available, report E2E and combined line and branch coverage separately. Set defensible floors from stable measurements, verify that an insufficient report fails CI and raise them as coverage improves. Preserve existing requirements. Never inflate coverage by excluding difficult paths, reclassifying tests, weakening assertions or silently skipping failures.

Review the final diff for unintended changes, missing files, sensitive data and regressions introduced by cleanup. If you change code after verification, rerun affected checks and the final gate. Tear down only resources created for this work.

**Finish when** both rounds are complete, each critical journey has evidence or an explicit gap, confirmed in-scope defects are fixed or concretely blocked, and the final results are recorded. If another authorized step would materially improve an unresolved finding, take it. Avoid speculative churn once the evidence supports stopping.

### Final response

Lead with the outcome and any release blockers. Cover these points briefly.

- What each round uncovered and fixed, ordered by user impact.
- A compact capability table with verified, partial, blocked or untested status and supporting evidence.
- Scenarios added, duplicates removed and the important assertions retained.
- Checks run, pass/fail/skip counts, coverage changes, flaky results and anything simulated or unverified.
- Cleanup decisions, compatibility or migration implications, remaining risks and the next priority.
- Where the work lives and whether it was committed, pushed, merged or deployed.

Be explicit about assumptions and limits. A passing local suite supports only the behaviors and environments it exercised.
