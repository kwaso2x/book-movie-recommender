

import sqlite3

import app as app_module
import pytest
from app import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "DATABASE", tmp_path / "recommendations.db")
    app_module.initialize_database()
    return app.test_client()


def register_user(client, username="reader", password="reader-password"):
    response = client.post(
        "/api/register",
        json={"username": username, "password": password},
    )
    assert response.status_code == 201
    return response.get_json()["user"]


def live_book():
    return {
        "source": "openlibrary",
        "external_id": "/works/OL100W",
        "title": "The Live Test Book",
        "item_type": "book",
        "genre": "Science Fiction",
        "rating": 4.2,
        "creator": "Test Author",
        "popularity": 12,
    }


def test_home_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200


def test_recommendations_page_loads(client):
    response = client.get("/api/recommendations?type=book")
    items = response.get_json()
    assert response.status_code == 200
    assert len(items) > 0
    assert all(item["item_type"] == "book" for item in items)


def test_movie_recommendations(client):
    response = client.get("/api/recommendations?type=movie")

    assert response.status_code == 200

    items = response.get_json()
    assert len(items) > 0
    assert all(item["item_type"] == "movie" for item in items)


def test_search_recommendations(client, monkeypatch):
    monkeypatch.setattr(app_module, "search_open_library", lambda query: [live_book()])
    response = client.get("/api/recommendations?type=book&q=the")

    assert response.status_code == 200

    items = response.get_json()
    assert len(items) > 0
    assert all("the" in item["title"].lower() or "the" in item["creator"].lower() or "the" in item["genre"].lower() for item in items)


def test_genres_endpoint(client):
    response = client.get("/api/genres")
    assert response.status_code == 200
    genres = response.get_json()
    assert "Science Fiction" in genres


def test_search_with_no_results(client, monkeypatch):
    monkeypatch.setattr(app_module, "search_open_library", lambda query: [])
    response = client.get("/api/recommendations?type=book&q=zzzznotfound")
    assert response.status_code == 200
    items = response.get_json()
    assert items == []


def test_book_genre_filter(client):
    response = client.get("/api/recommendations?type=book&genre=Science%20Fiction")
    assert response.status_code == 200
    items = response.get_json()
    assert len(items) > 0
    assert all(item["item_type"] == "book" and item["genre"] == "Science Fiction" for item in items)


def test_high_rated_genre_is_prioritized(client):
    register_user(client)
    before_rating = client.get("/api/recommendations").get_json()
    memoir = next(item for item in before_rating if item["genre"] == "Memoir")
    assert before_rating[0]["genre"] != memoir["genre"]

    response = client.post(
        "/api/ratings",
        json={"item_id": memoir["id"], "rating": 3},
    )
    assert response.status_code == 201
    after_three_stars = client.get("/api/recommendations").get_json()
    assert after_three_stars[0]["genre"] != memoir["genre"]

    response = client.post(
        "/api/ratings",
        json={"item_id": memoir["id"], "rating": 4},
    )
    assert response.status_code == 201
    after_four_stars = client.get("/api/recommendations").get_json()
    assert after_four_stars[0]["genre"] == memoir["genre"]


def test_invalid_rating_is_rejected(client):
    register_user(client)
    response = client.post(
        "/api/ratings",
        json={"item_id": 1, "rating": 6},
    )

    assert response.status_code == 400


def test_save_valid_rating_updates_existing_rating(client):
    register_user(client)
    response = client.post("/api/ratings", json={"item_id": 1, "rating": 5})
    assert response.status_code == 201
    response = client.post("/api/ratings", json={"item_id": 1, "rating": 3})
    assert response.status_code == 201
    saved_rating = client.get("/api/ratings/1").get_json()
    assert saved_rating["rating"] == 3


def test_get_saved_rating(client):
    register_user(client)
    response = client.post(
        "/api/ratings",
        json={"item_id": 2, "rating": 4},
    )
    get_response = client.get("/api/ratings/2")
    assert get_response.status_code == 200
    saved_rating = get_response.get_json()
    assert saved_rating["item_id"] == 2
    assert saved_rating["rating"] == 4


def test_ratings_require_authentication(client):
    assert client.get("/api/ratings/1").status_code == 401
    response = client.post("/api/ratings", json={"item_id": 1, "rating": 5})
    assert response.status_code == 401


def test_accounts_keep_ratings_and_recommendations_separate(client):
    register_user(client, "alice")
    items = client.get("/api/recommendations").get_json()
    memoir = next(item for item in items if item["genre"] == "Memoir")
    response = client.post(
        "/api/ratings",
        json={"item_id": memoir["id"], "rating": 5},
    )
    assert response.status_code == 201
    assert client.get("/api/recommendations").get_json()[0]["genre"] == "Memoir"
    assert client.get("/api/ratings").get_json() == [
        {"item_id": memoir["id"], "rating": 5}
    ]

    client.post("/api/logout")
    register_user(client, "bob")
    assert client.get(f"/api/ratings/{memoir['id']}").status_code == 404
    assert client.get("/api/ratings").get_json() == []
    assert client.get("/api/recommendations").get_json()[0]["genre"] != "Memoir"

    client.post("/api/logout")
    response = client.post(
        "/api/login",
        json={"username": "ALICE", "password": "reader-password"},
    )
    assert response.status_code == 200
    assert client.get(f"/api/ratings/{memoir['id']}").get_json()["rating"] == 5


def test_registration_hashes_password_and_rejects_duplicate_username(client):
    register_user(client, "Reader", "reader-password")
    connection = app_module.get_db()
    password_hash = connection.execute(
        "SELECT password_hash FROM users WHERE username = 'reader'"
    ).fetchone()["password_hash"]
    connection.close()

    assert password_hash != "reader-password"
    duplicate = client.post(
        "/api/register",
        json={"username": "READER", "password": "different-password"},
    )
    assert duplicate.status_code == 409


def test_registration_validates_username_and_password(client):
    response = client.post(
        "/api/register",
        json={"username": "ab", "password": "short"},
    )
    assert response.status_code == 400


def test_legacy_ratings_are_archived_during_migration(tmp_path, monkeypatch):
    database = tmp_path / "legacy.db"
    monkeypatch.setattr(app_module, "DATABASE", database)
    connection = sqlite3.connect(database)
    connection.execute(
        """
        CREATE TABLE ratings (
            id INTEGER PRIMARY KEY,
            item_id INTEGER NOT NULL UNIQUE,
            rating INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO ratings (id, item_id, rating) VALUES (1, 3, 5)"
    )
    connection.commit()
    connection.close()

    app_module.initialize_database()

    connection = sqlite3.connect(database)
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(ratings)")
    }
    archived = connection.execute(
        "SELECT item_id, rating FROM legacy_ratings"
    ).fetchone()
    active_count = connection.execute("SELECT COUNT(*) FROM ratings").fetchone()[0]
    connection.close()

    assert "user_id" in columns
    assert archived == (3, 5)
    assert active_count == 0


def test_live_book_results_are_stored_and_updated(client, monkeypatch):
    result = live_book()
    monkeypatch.setattr(app_module, "search_open_library", lambda query: [result])

    first_response = client.get("/api/recommendations?type=book&q=test")
    first_item = first_response.get_json()[0]
    assert first_response.status_code == 200
    assert first_item["title"] == "The Live Test Book"
    assert first_item["source"] == "openlibrary"

    result["rating"] = 4.8
    second_response = client.get("/api/recommendations?type=book&q=test")
    second_item = second_response.get_json()[0]
    assert second_item["id"] == first_item["id"]
    assert second_item["rating"] == 4.8


def test_open_library_results_are_normalized(monkeypatch):
    monkeypatch.setattr(
        app_module,
        "fetch_json",
        lambda provider, url, headers: {
            "docs": [
                {
                    "key": "/works/OL200W",
                    "title": "A Science Fiction Book",
                    "author_name": ["Sample Author"],
                    "subject": ["Science fiction"],
                    "ratings_average": 4.4,
                    "edition_count": 8,
                }
            ]
        },
    )

    books = app_module.search_open_library("science fiction")

    assert books[0]["source"] == "openlibrary"
    assert books[0]["genre"] == "Science Fiction"
    assert books[0]["creator"] == "Sample Author"
    assert books[0]["rating"] == 4.4


def test_tmdb_results_are_normalized(monkeypatch):
    monkeypatch.setattr(
        app_module,
        "TMDB_GENRE_CACHE",
        {"token": None, "expires_at": 0.0, "genres": {}},
    )

    def fake_fetch_json(provider, url, headers):
        if "/genre/movie/list" in url:
            return {"genres": [{"id": 18, "name": "Drama"}]}
        return {
            "results": [
                {
                    "id": 42,
                    "title": "A Live Test Movie",
                    "genre_ids": [18],
                    "vote_average": 8.6,
                    "popularity": 123.4,
                }
            ]
        }

    monkeypatch.setattr(app_module, "fetch_json", fake_fetch_json)

    movies = app_module.search_tmdb_movies("live test", "test-token")

    assert movies[0]["source"] == "tmdb"
    assert movies[0]["external_id"] == "42"
    assert movies[0]["genre"] == "Drama"
    assert movies[0]["rating"] == 4.3


def test_movie_search_requires_tmdb_token(client, monkeypatch):
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)

    response = client.get("/api/recommendations?type=movie&q=arrival")

    assert response.status_code == 503
    assert "TMDB_ACCESS_TOKEN" in response.get_json()["error"]