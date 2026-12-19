# Putting the dashboard online

The dashboard (`dashboard/app.py`) runs on [Streamlit Community Cloud](https://share.streamlit.io)
for free and reads the same Neon database the pipeline writes to.

## How the data stays private

- The online app logs in as its own Neon user, `dashboard_reader`, never as the database owner.
- That user can only read the four summary views (`rent_by_rooms`, `rent_by_neighborhood`,
  `rent_by_broker`, `rent_by_day`) and two columns of `rent_base` (`price`, `first_posted_at`).
  It can't read the tables with phone numbers and post texts, and it can't change anything.
- The views are rebuilt on every pipeline run, which drops their permissions, so
  `db/database.py` gives them to `dashboard_reader` again each time (`grant_dashboard_access`).
- The app opens the database read-only (`database.connect(read_only=True)`): it never creates
  or changes tables.
- The connection string is kept in the app's Secrets on Streamlit Cloud, never in git.

## Steps (once)

1. **Create the read-only user in Neon.** Make a long random password:

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

   Then in the Neon console, open **SQL Editor** and run (with that password):

   ```sql
   CREATE ROLE dashboard_reader WITH LOGIN PASSWORD 'the-password';
   GRANT CONNECT ON DATABASE neondb TO dashboard_reader;
   GRANT USAGE ON SCHEMA public TO dashboard_reader;
   ```

2. **Give it access to the views** by running the pipeline once (any run rebuilds the views):

   ```bash
   python main.py --stats
   ```

3. **Deploy.** Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub, click
   **Create app**, and choose: repository `galgure/RealEstateProject`, branch `main`,
   main file `dashboard/app.py`, and an app URL. Under **Advanced settings**, pick Python 3.12
   and paste into **Secrets** the Neon connection string with the new user:

   ```toml
   DATABASE_URL = "postgresql://dashboard_reader:the-password@ep-....neon.tech/neondb?sslmode=require"
   ```

   Streamlit Cloud installs `dashboard/requirements.txt` (the one next to `app.py`), which has
   only what the dashboard needs.

The app redeploys by itself after every push to `main`. A free app that nobody opened for
about a day goes to sleep; the next visitor clicks "wake up" and waits about half a minute.
