# MarineCast commercial migration preparation

## Current data and backup

MarineCast keeps personal data in browser local storage. Version 3.2.0 uses stable IDs for saved locations and log records. Catch Tracker trips already carry a trip ID. Favorites still work in the existing app and export as references to stable location or preset IDs. Log statistics are calculated from log entries. The backup includes a statistics summary for inspection and recalculates it from the merged log after restore.

**Settings → Data backup & restore** exports a readable JSON file with private coordinates, catch history, active or completed unsaved trips, favorites, recent places and saved preferences. Keep the file private. Restore accepts the current format, version 1 backups and standalone log exports. A preview lists intended additions and duplicates. Existing records win duplicate conflicts. Saved locations match by stable ID or exact coordinates. Logs match by record or trip ID, with content comparison for records from legacy exports without an ID. Repeated legacy rows with identical content are ambiguous and are treated as duplicates. No coordinate rounding is applied during import.

Restore merges completed data. Preferences and replacing a conflicting trip are explicit choices. Export the current trip before replacing it if you need both versions. MarineCast can track only one local draft. Repeated restores keep existing entries. A conflict with the same record ID is shown separately from an identical record. A local rollback journal covers multi-key restores and deletion. The journal needs temporary browser quota. Close other MarineCast tabs during restore to reduce concurrent edits, and retain a backup until verification is complete.

Backup, restore and deletion run in the browser. They do not transmit the file or its contents. Ordinary forecast and location searches still use the existing weather providers. Live weather lookups are subject to those providers' privacy and use terms. Local deletion removes personal app keys from the current browser. Exported files, copies on other browsers/devices and any future cloud records have separate retention.

## Domain transfer runbook

1. Keep the GitHub Pages app and permanent URL available during migration. Publish a transfer notice there when an owner-approved staging and production domain are ready. Preserve access to existing features and backup controls.
2. At the old URL, export a current backup from the browser or installed home-screen app that contains the data. Repeat for devices and browser profiles that have separate logs or drafts. Avoid clearing site data or uninstalling before verifying recovery.
3. At the new HTTPS domain, open Settings and choose the file. Review the preview and confirm the merge. Review any preference or active-trip conflict explicitly. Compare locations, favorites, log counts, trip counters and settings with the old app. Save a fresh backup from the new domain.
4. Keep the old app available through the migration and document rollback. If the new site fails, reopen the old permanent URL. Browser storage and service workers are origin-scoped, so ordinary redirects cannot transfer data. Keep both backups if users record new trips on both origins.

See the [3.2.2 beta infrastructure runbook](BETA-INFRASTRUCTURE.md) for the approved providers, request audit and activation checklist.

## Secure staging implementation plan

- Create a separate Cloudflare staging hostname and environment only after approval. Restrict access to invited testers. Require HTTPS, prevent search indexing and keep staging and production secrets, domains, storage, workers and deployment approvals separate. Use synthetic data for integration tests.
- Configure a separate Supabase staging project. Model locations, trips and log entries as owner-scoped records with stable IDs. Store per-species retained and released counts as children of a trip. Keep personal data private by default. Enforce row-level security on every read, write and delete. Test two test accounts against each other's records and verify anonymous users cannot read either account's data.
- Add an explicit opt-in and preview before any future cloud import. Define versioned sync, ownership, conflict handling, retries and deletion propagation before enabling it. Use structured versions or server revisions and tombstones so stale devices cannot recreate deleted records. Scope unique constraints to the owner and record ID. Never expose a database service-role credential to the browser. Exclude precise locations and catch history from analytics, error logs and Stripe metadata.
- Use a staging-only Stripe test integration later. A server-side component should create checkout sessions and verify webhook signatures. Design idempotent entitlement updates, cancellation, subscription restoration and deletion handling before any live billing. Do not store payment-card details in MarineCast.
- Gate launch on a privacy policy and retention rules, export and deletion tests, least-privilege review, backup and recovery drills, data-source and photo licensing review, hosting terms review, accessible beta testing, and an approved recurring-cost budget. Confirm vendor plans and prices before provisioning anything. GitHub Pages remains the beta host during review.

## Proposed membership

**MarineCast Pro** is proposed at **$7.99 monthly** or **$74.99 annually**. All features remain available during beta. Export and deletion of existing personal data remain available to users regardless of membership.

| Free | Pro |
| --- | --- |
| Basic daily weather | Full fish identification library |
| Basic tides and currents | Species comparisons |
| Fishing regulations and MPA boundaries | Live Catch Tracker |
| Official safety warnings | Advanced weather maps |
| Essential protected-species identification guidance | Detailed seven-day forecasts |
| | Fishing logs and statistics |
| | Unlimited saved locations |
| | Cloud synchronization |
| | Personalized fishing alerts |

This release creates no vendor accounts, cloud databases, payment infrastructure or paywalls.


## Failed browser writes

MarineCast checks the saved value before confirming a write. If a write fails, the affected changes stay in the open tab and the app offers retry and recovery export. Closing or reloading a tab can lose its in-memory changes. Keep the tab open until the warning clears or the recovery file is saved. The complete backup action produces a clearly labeled recovery backup when there are unsaved changes. If storage cannot be read, the file identifies the affected keys and may be incomplete.

Retry preserves a saved version changed by another tab since the failed write. If there is a conflict, export both copies and review them before closing either tab. A recovery file contains the current tab's version for affected keys. The separate saved copy contains the on-disk version. Restore requires review of conflicting drafts and preserves existing records with matching IDs. App-update reload is paused while changes or rollback recovery are pending.
