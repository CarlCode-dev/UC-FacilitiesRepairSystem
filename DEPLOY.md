# Deploying FixFlowDB for free (Vercel + Supabase)

Locally nothing changes: with no `DATABASE_URL` set, the app uses SQL Server Express (SSMS) as before.
Online, it uses Supabase PostgreSQL for data and Supabase Storage for issue photos.

## 1. Supabase (database + photo storage)
1. Create a free project at supabase.com (pick a region near the Philippines, e.g. Singapore).
2. **SQL Editor** → paste and run `database/schema_postgres.sql`.
3. **Storage** → create a bucket named `issue-images` and mark it **Public**.
4. Copy these values (Project Settings):
   - Database → Connection string → **Transaction pooler** (port 6543) → `DATABASE_URL`
   - API → Project URL → `SUPABASE_URL`
   - API → secret / `service_role` key → `SUPABASE_SERVICE_KEY` (keep this private)

## 2. Optional: test online mode on your laptop
Copy `.env.example` to `.env`, fill in the values, run `python app.py`.
Comment out `DATABASE_URL` in `.env` to switch back to SQL Server.

## 3. Vercel
1. Push the `deploy-supabase` branch to GitHub.
2. vercel.com → Add New Project → import the repo, choose the `deploy-supabase` branch.
3. Settings → Environment Variables: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
   `SUPABASE_BUCKET=issue-images`, `FIXFLOW_SECRET` (long random string), and `DEMO_MODE=1` (public demo: no deleting, no password changes, demo banner).
4. Deploy. The first visit creates the demo data automatically.

## After deploying
- Demo logins are seeded (e.g. admin `rsantos@uc.edu.ph`). Change the admin password in
  Account Management, or anyone who knows the default can change your demo data.
- Free Supabase projects pause after about a week without visits; resume them from the dashboard.
- Vercel limits request bodies to about 4.5 MB, so very large photos may fail to upload.
