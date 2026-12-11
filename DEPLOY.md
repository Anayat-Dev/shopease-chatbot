# Publish to Vercel with a permanent database

## A. Create the free database (once)
1. Vercel dashboard -> your project (shopease-chatbot) -> **Storage** tab -> **Create Database** -> choose **Neon (Postgres)** -> free plan -> connect it to the project (all environments).
   Vercel then adds `DATABASE_URL` (and `POSTGRES_URL`) to the project by itself. The app uses it automatically.
2. Project -> **Settings -> Environment Variables** -> add `ADMIN_KEY` with a password you choose (all environments).
   Without it the /admin page stays disabled (this is a safety feature).

## B. Change three things in your project
1. `pyproject.toml`: add `"psycopg[binary]>=3.2"` to the `dependencies = [ ... ]` list.
2. Copy the files from this zip over your project (same folders).
3. `.gitignore`: make sure it contains `data/orders.db`.

## C. (Recommended) test the online database from your laptop first
1. Vercel -> Settings -> Environment Variables -> reveal `DATABASE_URL`, copy it. (It is a secret: do not post it anywhere.)
2. PowerShell, venv active: `python -m pip install "psycopg[binary]"`
3. `$env:DATABASE_URL="paste-it-here"` then `python tests/check_database.py` -> expect `ALL GOOD`.

## D. Publish
- If your project is connected to GitHub: `git add .` -> `git commit -m "Add live orders, shop and admin"` -> `git push`. Vercel deploys by itself.
- If you used the Vercel CLI before: `vercel --prod`.
When the deploy finishes, open `https://shopease-chatbot.vercel.app/shop`.

## E. Check the live site
1. /shop -> place an order -> "Copy and open chat" -> paste -> order card appears.
2. /admin -> enter ADMIN_KEY -> change the status -> ask the chatbot again.
3. Before your presentation: /admin -> **Reset demo data** to start clean.

## Notes
- Sample data only, no real payments. Free database plans have limits, fine for a demo.
- If the database is down, order questions say so, and the FAQ chatbot keeps working.
