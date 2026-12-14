import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import Flask, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "recommendations.db"

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_SESSION_COOKIE_SECURE", "").lower()
    in {"1", "true"},
)

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]{3,30}$")
TMDB_TOKEN_ERROR = (
    "Movie search requires a TMDB access token. Set TMDB_ACCESS_TOKEN, "
    "or choose Books to search Open Library without a token."
)
TMDB_GENRE_CACHE = {"token": None, "expires_at": 0.0, "genres": {}}
TMDB_GENRE_CACHE_SECONDS = 60 * 60 * 24


SEED_ITEMS = [
    ("The Martian", "book", "Science Fiction", 4.8, "Andy Weir", 981),
    ("Project Hail Mary", "book", "Science Fiction", 4.9, "Andy Weir", 1204),
    ("Educated", "book", "Memoir", 4.7, "Tara Westover", 876),
    ("The Seven Husbands of Evelyn Hugo", "book", "Historical Fiction", 4.6, "Taylor Jenkins Reid", 1102),
    ("Atomic Habits", "book", "Personal Growth", 4.5, "James Clear", 1430),
    ("Dune", "book", "Science Fiction", 4.7, "Frank Herbert", 1675),
    ("Arrival", "movie", "Science Fiction", 4.6, "Denis Villeneuve", 1540),
    ("The Grand Budapest Hotel", "movie", "Comedy", 4.5, "Wes Anderson", 1290),
    ("Hidden Figures", "movie", "Drama", 4.7, "Theodore Melfi", 1060),
    ("Spider-Man: Into the Spider-Verse", "movie", "Animation", 4.8, "Bob Persichetti", 1880),
    ("Knives Out", "movie", "Mystery", 4.6, "Rian Johnson", 1720),
    ("The Social Network", "movie", "Drama", 4.4, "David Fincher", 990),
]


def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():
    connection = get_db()
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            item_type TEXT NOT NULL CHECK(item_type IN ('book', 'movie')),
            genre TEXT NOT NULL,
            rating REAL NOT NULL,
            creator TEXT NOT NULL,
            popularity INTEGER NOT NULL,
            source TEXT NOT NULL DEFAULT 'seed',
            external_id TEXT
        )
        """
    )
    item_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(items)")
    }
    if "source" not in item_columns:
        connection.execute(
            "ALTER TABLE items ADD COLUMN source TEXT NOT NULL DEFAULT 'seed'"
        )
    if "external_id" not in item_columns:
        connection.execute("ALTER TABLE items ADD COLUMN external_id TEXT")
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_items_source_external_id
        ON items(source, external_id)
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL
        )
        """
    )

    rating_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(ratings)")
    }
    if rating_columns and "user_id" not in rating_columns:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS legacy_ratings (
                id INTEGER PRIMARY KEY,
                item_id INTEGER NOT NULL,
                rating INTEGER NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO legacy_ratings (id, item_id, rating)
            SELECT id, item_id, rating FROM ratings
            """
        )
        connection.execute("DROP TABLE ratings")

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS ratings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            UNIQUE(user_id, item_id)
        )
        """
    )

    if connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        connection.executemany(
            """
            INSERT INTO items (title, item_type, genre, rating, creator, popularity)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            SEED_ITEMS,
        )

    connection.commit()
    connection.close()


initialize_database()


def item_to_dict(item):
    return dict(item)


class CatalogProviderError(Exception):
    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.status_code = status_code


def fetch_json(provider, url, headers):
    api_request = Request(url, headers=headers)
    try:
        with urlopen(api_request, timeout=8) as response:
            data = json.loads(response.read())
    except HTTPError as error:
        raise CatalogProviderError(
            f"{provider} returned an HTTP {error.code} response."
        ) from error
    except (URLError, TimeoutError) as error:
        raise CatalogProviderError(f"{provider} could not be reached.") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise CatalogProviderError(f"{provider} returned invalid JSON.") from error

    if not isinstance(data, dict):
        raise CatalogProviderError(f"{provider} returned an unexpected response.")
    return data


def open_library_genre(subjects):
    subject_text = " ".join(
        subject for subject in subjects if isinstance(subject, str)
    ).lower()
    genre_terms = [
        ("Science Fiction", ("science fiction", "sci-fi")),
        ("Historical Fiction", ("historical fiction",)),
        ("Memoir", ("memoir", "autobiography", "biography")),
        ("Personal Growth", ("self-help", "personal growth")),
        ("Mystery", ("mystery", "detective")),
        ("Fantasy", ("fantasy",)),
        ("Romance", ("romance",)),
        ("Horror", ("horror",)),
    ]
    for genre, terms in genre_terms:
        if any(term in subject_text for term in terms):
            return genre
    return "Other"


def search_open_library(query):
    params = urlencode(
        {
            "q": query,
            "limit": 10,
            "fields": "key,title,author_name,subject,ratings_average,edition_count",
        }
    )
    data = fetch_json(
        "Open Library",
        f"https://openlibrary.org/search.json?{params}",
        {"Accept": "application/json", "User-Agent": "PageAndScreen/1.0"},
    )

    results = data.get("docs")
    if not isinstance(results, list):
        raise CatalogProviderError("Open Library returned an unexpected book list.")

    books = []
    for result in results:
        if not isinstance(result, dict):
            continue
        external_id = result.get("key")
        title = result.get("title")
        if not isinstance(external_id, str) or not isinstance(title, str):
            continue

        authors = result.get("author_name") or []
        subjects = result.get("subject") or []
        if not isinstance(authors, list):
            authors = []
        if not isinstance(subjects, list):
            subjects = []
        try:
            rating = max(0, min(float(result.get("ratings_average") or 0), 5))
            popularity = int(result.get("edition_count") or 0)
        except (TypeError, ValueError):
            rating = 0
            popularity = 0
        books.append(
            {
                "source": "openlibrary",
                "external_id": external_id,
                "title": title,
                "item_type": "book",
                "genre": open_library_genre(subjects),
                "rating": rating,
                "creator": next(
                    (author for author in authors if isinstance(author, str)),
                    "Unknown author",
                ),
                "popularity": max(0, popularity),
            }
        )
    return books


def tmdb_genres(access_token):
    now = time.monotonic()
    if (
        TMDB_GENRE_CACHE["token"] == access_token
        and now < TMDB_GENRE_CACHE["expires_at"]
    ):
        return TMDB_GENRE_CACHE["genres"]

    data = fetch_json(
        "TMDB",
        "https://api.themoviedb.org/3/genre/movie/list?language=en",
        {
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
            "User-Agent": "PageAndScreen/1.0",
        },
    )
    genre_results = data.get("genres")
    if not isinstance(genre_results, list):
        raise CatalogProviderError("TMDB returned an unexpected genre list.")
    genres = {
        genre["id"]: genre["name"]
        for genre in genre_results
        if isinstance(genre, dict)
        and isinstance(genre.get("id"), int)
        and genre.get("name")
    }
    TMDB_GENRE_CACHE["token"] = access_token
    TMDB_GENRE_CACHE["expires_at"] = now + TMDB_GENRE_CACHE_SECONDS
    TMDB_GENRE_CACHE["genres"] = genres
    return genres


def search_tmdb_movies(query, access_token):
    if not access_token:
        raise CatalogProviderError(TMDB_TOKEN_ERROR, status_code=503)

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "PageAndScreen/1.0",
    }
    genres = tmdb_genres(access_token)
    params = urlencode(
        {"query": query, "include_adult": "false", "language": "en-US", "page": 1}
    )
    data = fetch_json(
        "TMDB",
        f"https://api.themoviedb.org/3/search/movie?{params}",
        headers,
    )

    results = data.get("results")
    if not isinstance(results, list):
        raise CatalogProviderError("TMDB returned an unexpected movie list.")

    movies = []
    for result in results:
        if not isinstance(result, dict):
            continue
        external_id = result.get("id")
        title = result.get("title")
        if isinstance(external_id, bool) or not isinstance(external_id, int):
            continue
        if not isinstance(title, str):
            continue
        try:
            rating = max(0, min(float(result.get("vote_average") or 0) / 2, 5))
            popularity = int(float(result.get("popularity") or 0))
        except (TypeError, ValueError):
            rating = 0
            popularity = 0
        genre_ids = result.get("genre_ids") or []
        if not isinstance(genre_ids, list):
            genre_ids = []
        movies.append(
            {
                "source": "tmdb",
                "external_id": str(external_id),
                "title": title,
                "item_type": "movie",
                "genre": next(
                    (
                        genres[genre_id]
                        for genre_id in genre_ids
                        if isinstance(genre_id, int) and genre_id in genres
                    ),
                    "Other",
                ),
                "rating": rating,
                "creator": "Director not listed",
                "popularity": max(0, popularity),
            }
        )
    return movies


def store_external_items(items):
    connection = get_db()
    item_ids = []
    for item in items:
        connection.execute(
            """
            INSERT INTO items (
                source, external_id, title, item_type, genre, rating, creator, popularity
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, external_id) DO UPDATE SET
                title=excluded.title,
                item_type=excluded.item_type,
                genre=excluded.genre,
                rating=excluded.rating,
                creator=excluded.creator,
                popularity=excluded.popularity
            """,
            (
                item["source"],
                item["external_id"],
                item["title"],
                item["item_type"],
                item["genre"],
                item["rating"],
                item["creator"],
                item["popularity"],
            ),
        )
        stored = connection.execute(
            "SELECT id FROM items WHERE source = ? AND external_id = ?",
            (item["source"], item["external_id"]),
        ).fetchone()
        item_ids.append(stored["id"])
    connection.commit()
    connection.close()
    return list(dict.fromkeys(item_ids))


def current_user_id():
    user_id = session.get("user_id")
    return user_id if isinstance(user_id, int) else None


@app.route("/")
def index():
    return render_template("index.html")


@app.post("/api/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "username and password are required"}), 400

    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username.strip()):
        return jsonify(
            {"error": "username must be 3-30 letters, numbers, or underscores"}
        ), 400
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return jsonify({"error": "password must be 8-128 characters"}), 400

    username = username.strip().lower()
    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, generate_password_hash(password)),
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        connection.close()
        return jsonify({"error": "that username is already taken"}), 409
    connection.close()

    session.clear()
    session["user_id"] = cursor.lastrowid
    session["username"] = username
    return jsonify({"user": {"id": cursor.lastrowid, "username": username}}), 201


@app.post("/api/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "username and password are required"}), 400

    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return jsonify({"error": "username and password are required"}), 400

    connection = get_db()
    user = connection.execute(
        "SELECT id, username, password_hash FROM users WHERE username = ?",
        (username.strip().lower(),),
    ).fetchone()
    connection.close()

    if user is None or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "incorrect username or password"}), 401

    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    return jsonify({"user": {"id": user["id"], "username": user["username"]}})


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"message": "logged out"})


@app.get("/api/me")
def get_current_user():
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"user": None})

    return jsonify({"user": {"id": user_id, "username": session["username"]}})


@app.get("/api/ratings")
def list_ratings():
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"error": "sign in to view ratings"}), 401

    connection = get_db()
    ratings = connection.execute(
        "SELECT item_id, rating FROM ratings WHERE user_id = ? ORDER BY item_id",
        (user_id,),
    ).fetchall()
    connection.close()
    return jsonify([dict(rating) for rating in ratings])


@app.get("/api/recommendations")
def recommendations():
    item_type = request.args.get("type", "").strip().lower()
    genre = request.args.get("genre", "").strip()
    query = request.args.get("q", "").strip()

    if item_type not in {"book", "movie"}:
        item_type = ""

    filters = []
    parameters = []
    if query:
        tmdb_token = os.environ.get("TMDB_ACCESS_TOKEN")
        if item_type in {"", "movie"} and not tmdb_token:
            return jsonify({"error": TMDB_TOKEN_ERROR}), 503

        external_items = []
        try:
            if item_type in {"", "book"}:
                external_items.extend(search_open_library(query))
            if item_type in {"", "movie"}:
                external_items.extend(search_tmdb_movies(query, tmdb_token))
        except CatalogProviderError as error:
            return jsonify({"error": str(error)}), error.status_code

        item_ids = store_external_items(external_items)
        if not item_ids:
            return jsonify([])
        filters.append(f"id IN ({','.join('?' for _ in item_ids)})")
        parameters.extend(item_ids)
    else:
        filters.append("source = 'seed'")

    if item_type:
        filters.append("item_type = ?")
        parameters.append(item_type)
    if genre:
        filters.append("genre = ?")
        parameters.append(genre)

    where_clause = f"WHERE {' AND '.join(filters)}"
    user_id = current_user_id()
    parameters.append(user_id)
    connection = get_db()
    items = connection.execute(
        f"""
        SELECT id, title, item_type, genre, rating, creator, popularity, source
        FROM items
        {where_clause}
        ORDER BY
            CASE WHEN EXISTS (
                SELECT 1
                FROM ratings
                JOIN items AS rated_item ON rated_item.id = ratings.item_id
                WHERE ratings.user_id = ?
                  AND ratings.rating >= 4
                  AND rated_item.genre = items.genre
            ) THEN 1 ELSE 0 END DESC,
            rating DESC,
            popularity DESC
        LIMIT 12
        """,
        parameters,
    ).fetchall()
    connection.close()
    return jsonify([item_to_dict(item) for item in items])


@app.post("/api/ratings")
def save_rating():
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"error": "sign in to save ratings"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "item_id and rating are required"}), 400

    item_id = data.get("item_id")
    rating = data.get("rating")
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 1:
        return jsonify({"error": "item_id must be a positive integer"}), 400
    if isinstance(rating, bool) or not isinstance(rating, int):
        return jsonify({"error": "rating must be an integer from 1 to 5"}), 400
    if rating < 1 or rating > 5:
        return jsonify({"error": "rating must be between 1 and 5"}), 400

    connection = get_db()
    item = connection.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        connection.close()
        return jsonify({"error": "item not found"}), 404

    connection.execute(
        """
        INSERT INTO ratings (user_id, item_id, rating)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id, item_id) DO UPDATE SET rating=excluded.rating
        """,
        (user_id, item_id, rating),
    )
    connection.commit()
    connection.close()
    return jsonify({"message": "rating saved"}), 201


@app.get("/api/ratings/<int:item_id>")
def get_rating(item_id):
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"error": "sign in to view ratings"}), 401

    connection = get_db()
    rating_row = connection.execute(
        "SELECT item_id, rating FROM ratings WHERE user_id = ? AND item_id = ?",
        (user_id, item_id),
    ).fetchone()
    connection.close()

    if rating_row is None:
        return jsonify({"error": "rating not found"}), 404

    return jsonify(dict(rating_row)), 200


@app.get("/api/genres")
def genres():
    connection = get_db()
    values = connection.execute(
        "SELECT DISTINCT genre FROM items ORDER BY genre"
    ).fetchall()
    connection.close()
    return jsonify([row["genre"] for row in values])

if __name__ == "__main__":
    initialize_database()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
