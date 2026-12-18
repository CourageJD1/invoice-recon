# Deploying to Render

Everything here uses free plans. The deployed service reads uploads with the free rules reader, so
it never spends Claude API credit, and it never uses the held-out batch B.

## What gets deployed

From [`render.yaml`](render.yaml):

- **`recon-db`**: PostgreSQL 18 on the free plan in Frankfurt, reachable only from Render's own
  services.
- **`invoice-recon`**: the web service on the free plan in Frankfurt, running Python 3.14.10. Render
  deploys `main` after the GitHub Actions tests pass, and checks `/health` before sending it traffic.
- **`RECON_API_TOKEN`**: a random token Render generates. Every change (uploads, matching,
  corrections) needs it. Without it, visitors can only read.
- **Demo data**: when the service starts on an empty database it generates batch A's synthetic
  documents, reads them, stores them and matches them, so the dashboard has something to show.

The daily matching job runs on GitHub Actions instead of Render, because Render's scheduled jobs
cost at least $1 a month and GitHub's are free.

## 1. Create a Render account

Go to <https://render.com> and sign up. Signing up with GitHub is simplest.

## 2. Create the Blueprint

1. In the Render Dashboard, choose **New**, then **Blueprint**.
2. Connect GitHub if Render asks, and give it access to `CourageJD1/invoice-recon`. You can grant
   access to that one repository only.
3. Pick the repository. Render reads `render.yaml` and lists `recon-db` and `invoice-recon`, both on
   the free plan.
4. Give the Blueprint a name, such as `invoice-recon`, and apply it.

## 3. Wait for the first deploy

Render creates the database, builds the service (a few minutes) and starts it. The first start
loads the demo batch, which can take a minute or two on the free plan's small CPU. The service
page's log shows `Demo batch A loaded` when it's done.

When the service shows as live, open its address from the top of the service page. It looks like
`https://invoice-recon.onrender.com`; if that name was taken, Render adds a suffix. Check:

- `/health` says `"database": "ok"`
- `/` shows the dashboard with batch A
- `/docs` shows the API documentation

## 4. Switch on the daily job

1. In Render, open the `invoice-recon` service, go to its environment settings, and copy the value
   of `RECON_API_TOKEN`.
2. In PowerShell, in the project folder, store it as a GitHub secret. The command asks for the value;
   paste it there. It isn't shown on screen or saved in your command history:

   ```powershell
   gh secret set RECON_API_TOKEN
   ```

3. Tell the job where the service lives, using your service's address:

   ```powershell
   gh variable set RECON_URL --body "https://invoice-recon.onrender.com"
   ```

4. Run the job once by hand to check it works:

   ```powershell
   gh workflow run daily-match.yml
   ```

   ```powershell
   gh run list --workflow daily-match.yml --limit 1
   ```

From then on it runs every day at 06:00 UTC: it wakes the service, then matches every batch again.

## Things to know

- **The free service sleeps** after 15 minutes without visitors. The next visit takes about a minute
  while it wakes up. The daily job waits for it.
- **The free database is deleted 30 days after it's created**, after a 14-day grace period in which
  it can be moved to a paid plan. To carry on for free, delete the expired database in Render and
  sync the Blueprint so Render creates a new one; the service loads the demo batch again on its next
  start. To keep the data instead, move the database to a paid plan (a few dollars a month).
- **Keep the token private.** Anyone with it can upload, match and correct data. To change it,
  generate a new value in Render and update the GitHub secret.
- **Scheduled jobs pause in quiet public repositories.** Once the repository is public, GitHub
  pauses scheduled workflows after 60 days without activity. Turn it back on from the Actions tab.
- **Free hours:** Render gives 750 free instance hours a month, enough for one service running all
  month.
