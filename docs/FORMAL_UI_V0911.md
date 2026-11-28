# v0.9.11 – Formal German UI

User-facing German instructions consistently use the formal **Sie** or neutral wording. This includes disabled-action explanations, scenario validation, manual planning, matching, management, leave requests and the public demo welcome screen. Neutral action labels remain unchanged. Progress labels use neutral passive wording. API messages were reviewed; no change to business rules, database schema, solver, CSS or dependencies.

Local upgrade: preserve the existing frontend package.json and package-lock.json; run `npm pkg set version=0.9.11` and `npm install --package-lock-only` in frontend, then build and rebuild both Compose services.
