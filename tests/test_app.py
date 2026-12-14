

from app import app

def test_home_page_loads():
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 200

def test_recommendations_page_loads():
    client = app.test_client()
    response = client.get("/api/recommendations?type=book")
    items = response.get_json()
    assert response.status_code == 200
    assert len(items) > 0
    assert all(item["item_type"] == "book" for item in items)    

def test_movie_recommendations():
    client = app.test_client()
    response = client.get("/api/recommendations?type=movie")

    assert response.status_code == 200

    items = response.get_json()
    assert len(items) > 0
    assert all(item["item_type"] == "movie" for item in items)

def test_search_recommendations():
    client = app.test_client()
    response = client.get("/api/recommendations?q=the")

    assert response.status_code == 200

    items = response.get_json()
    assert len(items) > 0
    assert all("the" in item["title"].lower() or "the" in item["creator"].lower() or "the" in item["genre"].lower() for item in items)

def test_genres_endpoint():
    client = app.test_client()
    response = client.get("/api/genres")
    assert response.status_code == 200
    genres = response.get_json()
    assert "Science Fiction" in genres

def test_search_with_no_results():
    client = app.test_client()
    response = client.get("/api/recommendations?q=zzzznotfound")
    assert response.status_code == 200
    items = response.get_json()
    assert items == []  # Expecting an empty list for a query that yields no results

def test_book_genre_filter():
    client = app.test_client()
    response = client.get("/api/recommendations?type=book&genre=Science%20Fiction")
    assert response.status_code == 200
    items = response.get_json()
    assert len(items) > 0
    assert all(item["item_type"] == "book" and item["genre"] == "Science Fiction" for item in items)

def test_invalid_rating_is_rejected():
    client = app.test_client()

    response = client.post(
        "/api/ratings",
        json={"item_id": 1, "rating": 6},
    )

    assert response.status_code == 400    

def test_save_valid_rating():
    client = app.test_client()
    response = client.post(
    "/api/ratings",
    json={"item_id": 1, "rating": 5},
)
    assert response.status_code == 201
    response = client.post(
        "/api/ratings",
        json={"item_id": 1, "rating": 3},
    )
    assert response.status_code == 201

def test_get_saved_rating():
    client = app.test_client()
    response = client.post(
        "/api/ratings",
        json={"item_id": 2, "rating": 4},
    )
    get_response = client.get("/api/ratings/2")
    assert get_response.status_code == 200
    saved_rating = get_response.get_json()
    assert saved_rating["item_id"] == 2
    assert saved_rating["rating"] == 4