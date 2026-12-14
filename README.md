# Page&Screen

A beginner-friendly book and movie recommendation web app built with Flask, SQLite, HTML, CSS, and JavaScript.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000.

## Current features

- Search by title, creator, or genre
- Live book search through Open Library
- Live movie search through TMDB
- Filter by books, movies, and genre
- SQLite-backed recommendation data
- Save ratings and prioritize genres rated 4 or 5 stars
- Username accounts with private ratings and personalized recommendations
- REST-style JSON endpoints for recommendations and genres
- Responsive interface for desktop and mobile

Live provider searches run when a search term is entered. The home page continues to show the curated local catalog. Book searches do not require a key. Movie searches require a TMDB API Read Access Token.

Provider references: [Open Library Search API](https://openlibrary.org/dev/docs/api/search), [TMDB Search Movies](https://developer.themoviedb.org/reference/search-movie), and [TMDB Movie Genre List](https://developer.themoviedb.org/reference/genre-movie-list).

Set the TMDB token in the PowerShell session before starting the app:

```powershell
$env:TMDB_ACCESS_TOKEN = "your-tmdb-read-access-token"
python app.py
```

Keep the token private and do not commit it. If it is not configured, select **Books** to search Open Library; movie or Everything searches will show a configuration message.

Legacy ratings created before accounts are preserved in the `legacy_ratings` table and are not assigned to any new account.

For deployment, set `FLASK_SECRET_KEY` to a stable, private value, set `FLASK_SESSION_COOKIE_SECURE=1`, and serve the app over HTTPS. If no key is configured, a temporary random key is generated at startup, so sessions will expire when the app restarts.

TMDB attribution: This product uses the TMDB API but is not endorsed or certified by TMDB.
