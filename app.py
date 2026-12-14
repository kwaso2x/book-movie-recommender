from pathlib import Path
import sqlite3

from flask import Flask, jsonify, render_template, request


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "recommendations.db"

app = Flask(__name__)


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
            popularity INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS ratings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL UNIQUE,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5)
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


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/recommendations")
def recommendations():
    item_type = request.args.get("type", "").strip().lower()
    genre = request.args.get("genre", "").strip()
    query = request.args.get("q", "").strip()

    filters = []
    parameters = []
    if item_type in {"book", "movie"}:
        filters.append("item_type = ?")
        parameters.append(item_type)
    if genre:
        filters.append("genre = ?")
        parameters.append(genre)
    if query:
        filters.append("(title LIKE ? OR creator LIKE ? OR genre LIKE ?)")
        search = f"%{query}%"
        parameters.extend([search, search, search])

    where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""
    connection = get_db()
    items = connection.execute(
        f"""
        SELECT id, title, item_type, genre, rating, creator, popularity
        FROM items
        {where_clause}
        ORDER BY rating DESC, popularity DESC
        LIMIT 12
        """,
        parameters,
    ).fetchall()
    connection.close()
    return jsonify([item_to_dict(item) for item in items])

@app.post("/api/ratings")
def save_rating():
    data = request.get_json()
    item_id = data.get("item_id")
    rating = data.get("rating")
    if not item_id or not rating:
        return jsonify({"error": "item_id and rating are required"}), 400
    if rating < 1 or rating > 5:
        return jsonify({"error": "rating must be between 1 and 5"}), 400

    connection = get_db()
    connection.execute(
        """
        INSERT INTO ratings (item_id, rating)
        VALUES (?, ?)
        ON CONFLICT(item_id) DO UPDATE SET rating=excluded.rating
        """,
        (item_id, rating),
    )
    connection.commit()
    connection.close()
    return jsonify({"message": "rating saved"}), 201

@app.get("/api/ratings/<int:item_id>")
def get_rating(item_id):
    connection = get_db()
    rating_row = connection.execute(
        "SELECT item_id, rating FROM ratings WHERE item_id = ?",
        (item_id,),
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
    app.run(debug=True)
