# R2 bucket setup for sbs.db

One-time setup so the GHA `Upload DB to R2` step in
`.github/workflows/update-db.yml` can publish `data/sbs.db` to a
browser-fetchable R2 URL.

Run these commands locally (you'll need a wrangler login to your CF
account once — `wrangler login` opens a browser).

## 1. Create the bucket

```sh
wrangler r2 bucket create russia-ukraine-war
```

## 2. Apply the CORS rules

```sh
wrangler r2 bucket cors set russia-ukraine-war --file=r2-cors.json
```

The rules in `r2-cors.json` allow `GET` / `HEAD` from
`https://narretz.github.io` (Pages production) and
`http://localhost:5173` (Vite dev). Add origins for any other
deploy targets you use.

## 3. Enable the public r2.dev URL

```sh
wrangler r2 bucket dev-url enable russia-ukraine-war
```

This prints a `https://pub-<hash>.r2.dev` URL. The DB will be at
`https://pub-<hash>.r2.dev/sbs.db` once the workflow has run.

## 4. Create the API token for GHA

In the Cloudflare dashboard: **R2 object storage → Account Details → API
Tokens → Manage → Create Account API token**.

- Permissions: **Object Read & Write**
- Specify bucket(s): **Apply to specific buckets only → `russia-ukraine-war`**
- TTL: optional. Every ingest fails from the moment it expires, so set a
  reminder to rotate.

Copy the **Access Key ID** and the **Secret Access Key** (shown only once). The
"Token value" on the same page is not used: it is for Cloudflare's REST API,
which refuses a bucket-scoped token with `403 Authentication error` (code
10000). That is also why the workflows use `scripts/r2_get_db.py` and
`scripts/r2_put_db.py` rather than `wrangler r2 object`, which goes through
that API and would need an account-wide Admin token.

## 5. Add the GHA secrets

In the GitHub repo: **Settings → Secrets and variables → Actions →
New repository secret**.

- `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` — from step 4
- `CLOUDFLARE_ACCOUNT_ID` — found on the right sidebar of the CF
  dashboard home

To rotate, create a new token the same way, replace the first two, and delete
the old token.

## 6. Point the frontend at the new URL

Edit `.env.production` to:

```
VITE_DB_URL=https://pub-<hash>.r2.dev/sbs.db
```

After that's pushed and Pages redeploys, the frontend will load SBS
data from R2 instead of `raw.githubusercontent.com`. The repo commit
and Release upload still happen in parallel until you choose to
disable them.
