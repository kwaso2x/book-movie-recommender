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
- Filter by books, movies, and genre
- SQLite-backed recommendation data
- REST-style JSON endpoints for recommendations and genres
- Responsive interface for desktop and mobile

## Good next steps

1. Add user accounts and a ratings table.
2. Let users rate items and calculate recommendations from their ratings.
3. Connect to the Open Library and TMDB APIs for live data.
4. Add tests for the API endpoints.
