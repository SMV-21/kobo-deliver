# kobo-deliver

A daily engineering digest for a Kobo. Before 07:00 Lisbon time, GitHub Actions:

1. reads the feeds in `feeds.toml` and picks posts that have not been used yet;
2. asks Gemini for a summary of each until the issue is 10 to 15 minutes of reading;
3. publishes the issue on GitHub Pages;
4. saves that page's URL to Instapaper through its API, which the Kobo syncs.

Each summary shows its title, source, date, read time and a link to the original.
Those come from the feed and the code; the AI only writes the summary text.

## Setup

1. **Instapaper**: you need your username and password. If you sign in with Google or
   Apple, set a password in the Instapaper settings first.
2. **Kobo**: go to *More > My Articles* and link Instapaper.
3. **Gemini**: create a key at <https://aistudio.google.com/apikey>.
4. **GitHub**: create an empty repository and push this folder to its default branch.
   On GitHub Free it must be public, because Pages needs that.

   ```sh
   git init -b main && git add . && git commit -m "Daily digest"
   git remote add origin git@github.com:YOUR_NAME/kobo-deliver.git
   git push -u origin main
   ```
5. **Pages**: in *Settings > Pages*, set *Source* to **GitHub Actions**.
6. **Secrets**: in *Settings > Secrets and variables > Actions*, add
   `GEMINI_API_KEY`, `INSTAPAPER_USERNAME` and `INSTAPAPER_PASSWORD`.
7. **First run**: *Actions > Daily digest > Run workflow*. Then sync the Kobo.

## Good to know

- **Schedule**: runs start at 04:47, 05:37 and 06:23 Lisbon time, because GitHub can
  delay or drop scheduled runs. The first to succeed delivers; the others do nothing.
  This makes 07:00 very likely, but GitHub does not guarantee start times.
- **The Kobo must sync** over Wi-Fi after the run to receive the issue.
- **Main list only**: the Kobo does not sync articles kept in Instapaper folders.
- **Quiet days**: older unread posts (up to `lookback_days`) fill the gap. If they run
  out the issue is shorter, or skipped, and the run shows a warning. Add feeds to fix it.
- **Privacy**: the pages are public, though marked `noindex`. On Gemini's free tier,
  Google may use requests to improve its products; only public blog posts are sent.
- **Errors**: a failed run turns red in the *Actions* tab. Nothing is recorded as
  delivered, so the next run tries again.

## Change it

Feeds, reading time and Gemini models are in `feeds.toml`; the prompt is in `digest.py`;
the schedule is in `.github/workflows/digest.yml`.

## Run it locally

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python digest.py fetch                      # lists unread posts, no key needed
GEMINI_API_KEY=... .venv/bin/python digest.py build   # writes site/ and state.json
```

A local build marks its posts as used. Delete the new files in `site/` and restore
`state.json` if you do not want to keep it.
