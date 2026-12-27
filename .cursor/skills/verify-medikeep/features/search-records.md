# Search records

Search lets a signed-in user find a saved medical record by name from the dashboard search box or the search page, and distinguish a miss from a hit.

## Sub-features

- `search-dashboard` finds a record from the dashboard search box.
- `search-page` finds a record from `/search`.
- `search-hit` shows the matching medication name.
- `search-miss` shows no match for a query that is not stored.

## How to get to it (user POV)

- Type in the dashboard search field with placeholder `Search medical records...`.
- Open `/search` or the Advanced Search path from the dashboard.
- Submit the search page field with placeholder `Search medical records...` and the `Search` button.

## Driving it with the browser

Preconditions:

- Signed in as `admin` with password `Verify123`.
- Medication `Verifycilin` exists (create it with [Add a medication](./add-medication.md) if needed).
- `control-medikeep doctor` reports ok.

- **Dashboard hit.** Open `/dashboard`. Type `Verifycilin` in the search box with placeholder `Search medical records...`. A result named `Verifycilin` appears.
- **Search page hit.** Open `/search`. Fill the field with placeholder `Search medical records...` with `Verifycilin`, choose `Search`. The results include `Verifycilin`.
- **Proof.** Before changing the query, save `search-records/hit.png` in the evidence dir showing `Verifycilin` in results and MediKeep identity.
- **Search page miss.** Replace the query with `NoSuchRecordXYZ`. Run `browser_cdp` `Runtime.evaluate` with `performance.clearResourceTimings()`, then choose `Search`. Confirm the request succeeded: run `Runtime.evaluate` with `returnByValue: true` on `performance.getEntriesByType('resource').filter(e => e.name.includes('/api/v1/search/') && e.name.includes('NoSuchRecordXYZ')).map(e => e.responseStatus)`. The last value must be `200`; anything else, or an empty list, fails the step. Then the empty state whose title is the rendered `search.noResults` string from `frontend/public/locales/<lang>/common.json` appears, `Verifycilin` is not listed, and no red alert showing the rendered `search.searchFailed` string appears. A red alert means the request failed, which is not a miss.

## Gotchas

- `searchService.searchWithPagination` turns a failed request into an empty result, so the empty state can appear with no error alert even when search is broken. Only the `200` status proves a miss.
- The Vite dev server fills the browser's 250-entry resource timing buffer during page load, after which new requests are not recorded. Clear it right before the miss search or the status list comes back empty.
- Dashboard search waits until the query has at least 2 characters.
- Search is scoped to the active patient. Stay on the default admin patient.
- Create `Verifycilin` through the medications UI first. An empty database is a failed precondition, not a search bug.
- Query text is matched against stored record fields. Use the exact saved medication name.
