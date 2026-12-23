from datetime import date, datetime, timedelta

from app.clock import today
from app.models import Amenity
from app.pricing import BOOKING_WINDOW_DAYS, quote
from app.routers.listings import is_superhost
from tests.factories import make_booking, make_listing, make_review, make_user


def _day(n):
    return today() + timedelta(days=n)


def _ids(r):
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


def test_search_location_case_insensitive(client, db):
    host = make_user(db, "h@x.com")
    goa = make_listing(db, host, city="Goa", state="Goa")
    jaipur = make_listing(db, host, city="Jaipur", state="Rajasthan")
    assert _ids(client.get("/api/listings", params={"location": "gOA"})) == [goa.id]
    assert _ids(client.get("/api/listings", params={"location": "rajas"})) == [jaipur.id]


def test_search_excludes_overlapping_confirmed_booking(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    make_booking(db, listing, guest, _day(10), _day(14))
    hidden = client.get("/api/listings", params={"check_in": _day(12), "check_out": _day(15)})
    assert _ids(hidden) == []
    shown = client.get("/api/listings", params={"check_in": _day(14), "check_out": _day(16)})
    assert _ids(shown) == [listing.id]


def test_search_ignores_cancelled_bookings(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    make_booking(db, listing, guest, _day(10), _day(14), status="cancelled")
    r = client.get("/api/listings", params={"check_in": _day(12), "check_out": _day(15)})
    assert _ids(r) == [listing.id]


def test_search_guests_counts_adults_children_only(client, db):
    host = make_user(db, "h@x.com")
    small = make_listing(db, host, max_guests=2)
    big = make_listing(db, host, max_guests=6)
    assert _ids(client.get("/api/listings", params={"guests": 3})) == [big.id]
    assert sorted(_ids(client.get("/api/listings", params={"guests": 2}))) == [small.id, big.id]


def test_search_price_and_amenities_filters(client, db):
    host = make_user(db, "h@x.com")
    wifi = Amenity(slug="wifi", name="Wifi", category="basics")
    pool = Amenity(slug="pool", name="Pool", category="popular")
    db.add_all([wifi, pool])
    cheap = make_listing(db, host, price_per_night=1000)
    mid = make_listing(db, host, price_per_night=3000)
    mid.amenities = [wifi, pool]
    only_wifi = make_listing(db, host, price_per_night=3500)
    only_wifi.amenities = [wifi]
    db.commit()
    price = {"min_price": 2000, "max_price": 3200}
    assert _ids(client.get("/api/listings", params=price)) == [mid.id]
    assert _ids(client.get("/api/listings", params={"amenities": "wifi,pool"})) == [mid.id]
    assert sorted(_ids(client.get("/api/listings", params={"amenities": "wifi"}))) == [mid.id, only_wifi.id]
    assert cheap.id not in _ids(client.get("/api/listings", params={"min_price": 2000}))


def test_search_check_in_without_check_out_422(client):
    r = client.get("/api/listings", params={"check_in": _day(12)})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_dates"
    r = client.get("/api/listings", params={"check_in": _day(12), "check_out": _day(12)})
    assert r.status_code == 422
    assert client.get("/api/listings", params={"page": 0}).status_code == 422


def test_search_oversized_numbers_422_not_500(client):
    for params in ({"page": 1001}, {"page": 10**20}, {"min_price": 10**12},
                   {"max_price": 1_000_001}, {"min_price": -1}, {"guests": 10**20},
                   {"bedrooms": 2**31}, {"beds": 99_999_999_999}, {"bathrooms": -1}):
        r = client.get("/api/listings", params=params)
        assert r.status_code == 422, (params, r.text)
        assert r.json()["error"]["code"] == "validation_error"
    assert client.get("/api/listings", params={"page": 1000}).status_code == 200


def test_search_paginates_18(client, db):
    host = make_user(db, "h@x.com")
    for _ in range(20):
        make_listing(db, host)
    p2 = client.get("/api/listings", params={"page": 2}).json()
    assert len(p2["items"]) == 2
    assert (p2["total"], p2["pages"], p2["page"], p2["page_size"]) == (20, 2, 2, 18)


def test_search_orders_by_rating_and_cards_have_rating(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    plain = make_listing(db, host)
    good = make_listing(db, host)
    make_review(db, make_booking(db, good, guest, date(2026, 1, 1), date(2026, 1, 3)), rating=5)
    make_review(db, make_booking(db, good, guest, date(2026, 2, 1), date(2026, 2, 3)), rating=4)
    items = client.get("/api/listings").json()["items"]
    assert [i["id"] for i in items] == [good.id, plain.id]
    assert items[0]["rating"] == 4.5 and items[0]["review_count"] == 2
    assert items[1]["rating"] is None and items[1]["total"] is None and items[1]["nights"] is None


def test_search_refuses_dates_that_cannot_be_booked(client):
    def search(start, nights):
        r = client.get("/api/listings",
                       params={"check_in": _day(start), "check_out": _day(start + nights)})
        return r.status_code, r.json().get("error", {}).get("code")

    assert search(-1, 2) == (422, "past_dates")
    assert search(BOOKING_WINDOW_DAYS, 2) == (422, "too_far_ahead")
    assert search(5, 366) == (422, "too_long")
    assert search(BOOKING_WINDOW_DAYS - 1, 365) == (200, None)


def test_card_total_matches_pricing(client, db):
    host = make_user(db, "h@x.com")
    make_listing(db, host, price_per_night=4200, cleaning_fee=500)
    a, b = _day(10), _day(14)
    item = client.get("/api/listings", params={"check_in": a, "check_out": b}).json()["items"][0]
    assert item["nights"] == 4
    assert item["total"] == quote(4200, 500, a, b).total == 20587


def test_detail_and_404_for_deleted(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    booking = make_booking(db, listing, guest, date(2026, 1, 1), date(2026, 1, 3))
    make_review(db, booking, rating=4, cleanliness=3)
    d = client.get(f"/api/listings/{listing.id}").json()
    assert d["host"]["id"] == host.id and d["host"]["listing_count"] == 1
    assert d["host"]["review_count"] == 1
    assert d["rating_breakdown"]["cleanliness"] == 3
    assert d["rating_breakdown"]["distribution"]["4"] == 1
    gone = make_listing(db, host)
    gone.deleted_at = datetime(2026, 1, 1)
    db.commit()
    for path in (f"/api/listings/{gone.id}", f"/api/listings/{gone.id}/reviews",
                 f"/api/listings/{gone.id}/availability", "/api/listings/9999"):
        r = client.get(path)
        assert r.status_code == 404 and r.json()["error"]["code"] == "listing_not_found"
    assert _ids(client.get("/api/listings")) == [listing.id]


def test_superhost_rule_boundaries():
    assert is_superhost(4.8, 10)
    assert not is_superhost(4.79, 10)
    assert not is_superhost(4.8, 9)
    assert not is_superhost(None, 10)


def test_detail_superhost_counts_completed_stays_only(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    past = today() - timedelta(days=100)
    for i in range(9):  # nine finished, reviewed stays
        start = past + timedelta(days=3 * i)
        make_review(db, make_booking(db, listing, guest, start, start + timedelta(days=2)))
    make_booking(db, listing, guest, past - timedelta(days=9), past - timedelta(days=7),
                 status="cancelled")  # cancelled: not a stay
    make_booking(db, listing, guest, today(), today() + timedelta(days=2))  # not finished yet
    path = f"/api/listings/{listing.id}"
    assert client.get(path).json()["host"]["is_superhost"] is False
    make_booking(db, listing, guest, past - timedelta(days=5), past - timedelta(days=3))
    assert client.get(path).json()["host"]["is_superhost"] is True


def test_availability_returns_booked_ranges(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    a = today() + timedelta(days=10)
    make_booking(db, listing, guest, a, a + timedelta(days=3))
    make_booking(db, listing, guest, a + timedelta(days=20), a + timedelta(days=22), status="cancelled")
    make_booking(db, listing, guest, today() + timedelta(days=400), today() + timedelta(days=402))
    r = client.get(f"/api/listings/{listing.id}/availability")
    assert r.json() == {"booked": [{"check_in": a.isoformat(),
                                    "check_out": (a + timedelta(days=3)).isoformat()}]}


def test_reviews_sorted_highest(client, db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    for i, rating in enumerate((3, 5, 4)):
        start = date(2026, 1, 1 + 3 * i)
        booking = make_booking(db, listing, guest, start, start + timedelta(days=2))
        make_review(db, booking, rating=rating)
    path = f"/api/listings/{listing.id}/reviews"
    r = client.get(path, params={"sort": "highest"}).json()
    assert [x["rating"] for x in r["items"]] == [5, 4, 3]
    assert r["total"] == 3 and r["items"][0]["author_name"] == "U"
    assert client.get(path, params={"sort": "bogus"}).status_code == 422


def test_meta_amenities_and_destinations(client, db):
    host = make_user(db, "h@x.com")
    db.add_all([Amenity(slug="wifi", name="Wifi", category="basics"),
                Amenity(slug="ac", name="AC", category="basics"),
                Amenity(slug="pool", name="Pool", category="popular")])
    for city in ("Goa", "Goa", "Jaipur"):
        make_listing(db, host, city=city)
    assert [a["slug"] for a in client.get("/api/amenities").json()] == ["ac", "wifi", "pool"]
    top = client.get("/api/destinations").json()
    assert top[0] == {"city": "Goa", "state": "Goa", "country": "India", "listing_count": 2}
    found = client.get("/api/destinations", params={"q": "jai"}).json()
    assert [d["city"] for d in found] == ["Jaipur"]


def test_detail_returns_all_photos_cards_five(client, db):
    from app.models import ListingPhoto
    host = make_user(db, "h@x.com")
    listing = make_listing(db, host)
    listing.photos = [ListingPhoto(url=f"https://img/{i}", position=i) for i in range(7)]
    db.commit()
    urls = [f"https://img/{i}" for i in range(7)]
    assert client.get(f"/api/listings/{listing.id}").json()["photos"] == urls
    assert client.get("/api/listings").json()["items"][0]["photos"] == urls[:5]


def test_oversized_ids_422_not_500(client, db):
    # Ids are Postgres integers: a bigger number must be refused before it reaches SQL.
    make_user(db, "u@x.com")
    r = client.post("/api/auth/login", json={"email": "u@x.com", "password": "password123"})
    assert r.status_code == 200, r.text
    big = 2**31
    stay = {"check_in": "2030-01-01", "check_out": "2030-01-02"}
    for method, path, body in (
        ("get", f"/api/listings/{big}", None),
        ("get", f"/api/listings/{big}/reviews", None),
        ("get", f"/api/listings/{big}/availability", None),
        ("get", f"/api/listings/{big}/quote?check_in=2030-01-01&check_out=2030-01-02", None),
        ("patch", f"/api/listings/{big}", {"title": "x"}),
        ("delete", f"/api/listings/{big}", None),
        ("get", f"/api/bookings/{big}", None),
        ("post", f"/api/bookings/{big}/cancel", None),
        ("post", "/api/bookings", {"listing_id": big, **stay}),
        ("get", f"/api/host/reservations?listing_id={big}", None),
        ("get", f"/api/wishlists/{big}", None),
        ("delete", f"/api/wishlists/{big}/items/{big}", None),
        ("post", "/api/wishlists", {"name": "x", "listing_id": big}),
    ):
        kwargs = {"json": body} if body is not None else {}
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 422, (method, path, r.text)
    assert client.get("/api/listings/2147483647").status_code == 404  # largest id: just missing
