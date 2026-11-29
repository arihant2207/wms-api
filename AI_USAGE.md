# AI usage

This file covers both repositories (wms-ui and wms-api). AI assistance was used extensively.

## Tools and tasks

|Tool|Used for|
|-|-|
|Google Antigravity |Most of the application code, unit/API tests, Playwright tests, and a read-only security review followed by selected fixes|
|Claude (chat assistant)|Planning the build order, PowerShell helper scripts and manual test commands, deployment and debugging guidance, checking the work against the brief|

## My part

* Set up Neon, Render and Vercel and configured their environment variables.
* Ran migrations and demo-data seeding against the hosted database.
* Ran test and build commands in my own terminal, including the Playwright suite.
* Ran load/unload and error-code requests against the hosted API.
* Ran a clean-clone setup check and dependency audits.
* Checked screens in the browser, including the role-based views.

## Corrections and verification

* A frontend test failed intermittently. The agent traced it to fetch mocks that depended on call order; they were changed to match by URL.
* A first hosted error-code run printed empty error bodies. After changing how the script read them, two cases turned out to target an occupied cell, so duplicate pallet number and barcode were retested on a free cell.
* A clean-clone check showed that seeding needs migrations and the EVAL\_\* variables, and that a secret key is required when debug is off.
* A security review led to login throttling, token revocation after password reset, HSTS support, a password whitespace check, UI security headers and a test-tool upgrade.
* Comparing the app with the brief late in the work showed gaps: auditor map access, a shuttle page, a load dialog, a shorter polling interval and Playwright tests. These were then added.
* A Playwright run failed because the browser path was not set. A later run failed at login against the local test API; it passed after the API setup was restarted.

## Results

* Playwright (Chromium, local UI and API): 7 of 7 passed. I ran this.
* Frontend unit tests: 27 passed, build succeeded (agent-run).
* Backend: 46 tests OK, 1 skipped (agent-run). The skipped test is the Postgres concurrency test.

## Remaining uncertainty

* Real concurrent requests on Postgres and the IntegrityError fallback are not verified.
* Hosted login throttling is not verified, and it is basic (see README limitations).
* The hosted error-code checks were run before the later security and UI changes.
* Passing tests do not prove that every feature or security property is correct.

