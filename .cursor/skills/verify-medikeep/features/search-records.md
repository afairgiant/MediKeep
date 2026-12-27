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
- **Search page miss.** Replace the query with `NoSuchRecordXYZ`, choose `Search`. The empty state whose title is the rendered `search.noResults` string from `frontend/public/locales/<lang>/common.json` appears, `Verifycilin` is not listed, and no red alert showing the rendered `search.searchFailed` string appears. A red alert means the request failed, which is not a miss.

## Gotchas

- Dashboard search waits until the query has at least 2 characters.
- Search is scoped to the active patient. Stay on the default admin patient.
- Create `Verifycilin` through the medications UI first. An empty database is a failed precondition, not a search bug.
- Query text is matched against stored record fields. Use the exact saved medication name.
