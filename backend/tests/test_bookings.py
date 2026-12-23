import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func

from app import clock
from app.clock import today
from app.models import Booking
from app.pricing import BOOKING_WINDOW_DAYS
from app.routers.listings import get_live_listing
from tests.factories import make_booking, make_listing, make_user


def _login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": "password123"})
    assert r.status_code == 200, r.text


def _body(listing, start, nights, **extra):
    check_in = today() + timedelta(days=start)
    return {"listing_id": listing.id, "check_in": check_in.isoformat(),
            "check_out": (check_in + timedelta(days=nights)).isoformat(), **extra}


def _setup(db, client, **listing_overrides):
    host, guest = make_user(db, "h@x.com", is_host=True), make_user(db, "g@x.com")
    listing = make_listing(db, host, **listing_overrides)
    _login(client, "g@x.com")
    return host, guest, listing


def _error(r, status, code):
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code


def test_book_creates_booking_with_snapshot(client, db):
    _, _, listing = _setup(db, client)
    r = client.post("/api/bookings", json=_body(listing, 10, 3))
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["nights"], b["nightly_price"], b["status"]) == (3, 4000, "confirmed")
    assert b["total"] == 12500 + 1750 + 625
    assert b["listing"]["id"] == listing.id


def test_price_changed_after_the_quote_409(client, db):
    _, _, listing = _setup(db, client)
    seen = client.get(f"/api/listings/{listing.id}/quote",
                      params={k: v for k, v in _body(listing, 10, 3).items() if k != "listing_id"})
    body = _body(listing, 10, 3, expected_total=seen.json()["total"])
    listing.price_per_night = 6000
    db.commit()
    _error(client.post("/api/bookings", json=body), 409, "price_changed")
    listing.price_per_night = 4000
    db.commit()
    r = client.post("/api/bookings", json=body)  # the refused try left no booking behind
    assert r.status_code == 201 and r.json()["total"] == body["expected_total"]


def test_address_is_shown_on_a_confirmed_trip_only(client, db):
    _, _, listing = _setup(db, client)
    trip = client.post("/api/bookings", json=_body(listing, 10, 3)).json()
    path = f"/api/bookings/{trip['id']}"
    assert client.get(path).json()["address"] == "1 Test Road"
    client.post(f"{path}/cancel")
    assert client.get(path).json()["address"] is None


def test_book_back_to_back_allowed(client, db):
    _, guest, listing = _setup(db, client)
    d = today() + timedelta(days=10)
    make_booking(db, listing, guest, d, d + timedelta(days=3))
    after = client.post("/api/bookings", json=_body(listing, 13, 2))  # starts on checkout day
    before = client.post("/api/bookings", json=_body(listing, 8, 2))  # ends on check-in day
    assert after.status_code == 201 and before.status_code == 201


def test_book_overlap_409(client, db):
    _, guest, listing = _setup(db, client)
    d = today() + timedelta(days=10)
    make_booking(db, listing, guest, d, d + timedelta(days=3))
    _error(client.post("/api/bookings", json=_body(listing, 12, 3)), 409, "dates_unavailable")


def test_concurrent_double_booking_only_one_wins(client, db, monkeypatch):
    # Skip the friendly pre-check so both requests insert: the exclusion constraint must decide.
    monkeypatch.setattr("app.routers.bookings.has_overlap", lambda *args: False)
    host = make_user(db, "h@x.com", is_host=True)
    make_user(db, "a@x.com")
    make_user(db, "b@x.com")
    listing = make_listing(db, host)
    body = _body(listing, 20, 4)
    barrier = threading.Barrier(2, timeout=10)  # a stuck partner fails the test, not hangs it

    def attempt(email):
        with TestClient(client.app) as c:
            _login(c, email)
            barrier.wait()
            return c.post("/api/bookings", json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(attempt, e) for e in ("a@x.com", "b@x.com")]
        # result() re-raises a thread's exception here, and gives up after the timeout.
        statuses = [f.result(timeout=30) for f in futures]
    assert sorted(statuses) == [201, 409]


def _while_uncommitted(db, request):
    """Send the request while db holds uncommitted changes; it must wait for them to commit."""
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(request)
        waited = not wait([future], timeout=1).done
        db.commit()
        assert waited, future.result().text
        return future.result(timeout=10)


def test_booking_waits_for_a_delete_in_progress(client, db):
    _, _, listing = _setup(db, client)
    listing.deleted_at = func.now()
    db.flush()  # the host's delete, not committed yet
    r = _while_uncommitted(db, lambda: client.post("/api/bookings", json=_body(listing, 5, 2)))
    _error(r, 404, "listing_not_found")


def test_delete_waits_for_a_booking_in_progress(client, db):
    _, guest, listing = _setup(db, client)
    _login(client, "h@x.com")
    get_live_listing(db, listing.id, lock=True)  # what create_booking does first
    db.add(Booking(listing_id=listing.id, guest_id=guest.id, check_in=today() + timedelta(days=5),
                   check_out=today() + timedelta(days=7), adults=1, nights=2, nightly_price=4000,
                   cleaning_fee=0, service_fee=0, taxes=0, total=8000))
    db.flush()
    r = _while_uncommitted(db, lambda: client.delete(f"/api/listings/{listing.id}"))
    _error(r, 409, "has_upcoming_bookings")


def test_book_today_in_ist_when_utc_is_yesterday(client, db, monkeypatch):
    _, _, listing = _setup(db, client)
    ist_today = today() - timedelta(days=5)  # pinned "IST today", a past date for the real clock
    monkeypatch.setattr(clock, "today", lambda: ist_today)
    body = {"listing_id": listing.id, "check_in": ist_today.isoformat(),
            "check_out": (ist_today + timedelta(days=1)).isoformat()}
    r = client.post("/api/bookings", json=body)
    assert r.status_code == 201, r.text


def test_oversized_guest_counts_422_not_500(client, db):
    _, _, listing = _setup(db, client, pets_allowed=True)
    for extra in ({"infants": 10**12}, {"pets": 10**12}, {"infants": 6}, {"adults": 17},
                  {"children": 10**20}):
        _error(client.post("/api/bookings", json=_body(listing, 5, 2, **extra)),
               422, "validation_error")
    ok = client.post("/api/bookings", json=_body(listing, 5, 2, infants=5, pets=5))
    assert ok.status_code == 201, ok.text


def test_past_dates_422(client, db):
    _, _, listing = _setup(db, client)
    _error(client.post("/api/bookings", json=_body(listing, -1, 2)), 422, "past_dates")


def test_invalid_and_too_long_stays_422(client, db):
    _, _, listing = _setup(db, client)
    _error(client.post("/api/bookings", json=_body(listing, 5, 0)), 422, "invalid_dates")
    _error(client.post("/api/bookings", json=_body(listing, 5, 366)), 422, "too_long")


def test_check_in_beyond_booking_window_422(client, db):
    # A stay far in the future would stay "upcoming" forever and block deleting the listing.
    _, _, listing = _setup(db, client)
    last_ok = BOOKING_WINDOW_DAYS - 1
    assert client.post("/api/bookings", json=_body(listing, last_ok, 2)).status_code == 201
    _error(client.post("/api/bookings", json=_body(listing, BOOKING_WINDOW_DAYS, 2)), 422,
           "too_far_ahead")
    far = {"listing_id": listing.id, "check_in": "9999-01-01", "check_out": "9999-01-03"}
    _error(client.post("/api/bookings", json=far), 422, "too_far_ahead")


def test_too_many_guests_422_infants_not_counted(client, db):
    _, _, listing = _setup(db, client, max_guests=2)
    _error(client.post("/api/bookings", json=_body(listing, 5, 2, adults=2, children=1)),
           422, "too_many_guests")
    _error(client.post("/api/bookings", json=_body(listing, 5, 2, adults=0)), 422, "no_adults")
    ok = client.post("/api/bookings", json=_body(listing, 5, 2, adults=2, infants=3))
    assert ok.status_code == 201, ok.text


def test_pets_not_allowed_422(client, db):
    _, _, listing = _setup(db, client, pets_allowed=False)
    _error(client.post("/api/bookings", json=_body(listing, 5, 2, pets=1)), 422, "pets_not_allowed")


def test_cannot_book_own_listing_403(client, db):
    host = make_user(db, "h@x.com", is_host=True)
    listing = make_listing(db, host)
    _login(client, "h@x.com")
    _error(client.post("/api/bookings", json=_body(listing, 5, 2)), 403, "own_listing")


def test_book_unknown_listing_404_and_login_required(client, db):
    raw = {"listing_id": 99, "check_in": "2030-01-01", "check_out": "2030-01-02"}
    _error(client.post("/api/bookings", json=raw), 401, "not_authenticated")
    make_user(db, "g@x.com")
    _login(client, "g@x.com")
    _error(client.post("/api/bookings", json=raw), 404, "listing_not_found")


def test_booking_snapshots_price_after_host_edit(client, db):
    _, _, listing = _setup(db, client)
    booking = client.post("/api/bookings", json=_body(listing, 10, 2)).json()
    listing.price_per_night = 9000
    db.commit()
    again = client.get(f"/api/bookings/{booking['id']}").json()
    assert again["total"] == booking["total"] and again["nightly_price"] == 4000


def test_cancel_frees_dates(client, db):
    _, _, listing = _setup(db, client)
    body = _body(listing, 10, 3)
    booking = client.post("/api/bookings", json=body).json()
    params = {"check_in": body["check_in"], "check_out": body["check_out"]}
    assert client.get("/api/listings", params=params).json()["total"] == 0
    r = client.post(f"/api/bookings/{booking['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.get("/api/listings", params=params).json()["total"] == 1
    _error(client.post(f"/api/bookings/{booking['id']}/cancel"), 409, "already_cancelled")


def test_cancel_rules(client, db):
    _, guest, listing = _setup(db, client)
    started = make_booking(db, listing, guest, today(), today() + timedelta(days=2))
    _error(client.post(f"/api/bookings/{started.id}/cancel"), 409, "already_started")
    upcoming = make_booking(db, listing, guest, today() + timedelta(days=9),
                            today() + timedelta(days=11))
    make_user(db, "o@x.com")
    _login(client, "o@x.com")
    _error(client.post(f"/api/bookings/{upcoming.id}/cancel"), 404, "booking_not_found")
    _error(client.post("/api/bookings/999/cancel"), 404, "booking_not_found")


def test_get_booking_visible_to_guest_and_host_only(client, db):
    _, guest, listing = _setup(db, client)
    b = make_booking(db, listing, guest, today() + timedelta(days=9), today() + timedelta(days=11))
    assert client.get(f"/api/bookings/{b.id}").status_code == 200
    _login(client, "h@x.com")
    assert client.get(f"/api/bookings/{b.id}").status_code == 200
    make_user(db, "o@x.com")
    _login(client, "o@x.com")
    _error(client.get(f"/api/bookings/{b.id}"), 404, "booking_not_found")


def test_my_trips_newest_stay_first_includes_deleted_listing(client, db):
    host, guest, listing = _setup(db, client)
    gone = make_listing(db, host, title="Gone")
    d = today()
    first = make_booking(db, listing, guest, d + timedelta(days=5), d + timedelta(days=6))
    second = make_booking(db, gone, guest, d + timedelta(days=30), d + timedelta(days=32))
    gone.deleted_at = datetime(2026, 1, 1)
    db.commit()
    r = client.get("/api/bookings/me")
    assert r.status_code == 200, r.text
    assert [b["id"] for b in r.json()] == [second.id, first.id]
    assert r.json()[0]["listing"]["title"] == "Gone"


def test_quote_endpoint_returns_409_when_booked(client, db):
    _, guest, listing = _setup(db, client)
    d = today() + timedelta(days=10)
    params = {"check_in": d.isoformat(), "check_out": (d + timedelta(days=2)).isoformat()}
    ok = client.get(f"/api/listings/{listing.id}/quote", params=params)
    assert ok.status_code == 200 and ok.json()["nights"] == 2
    assert ok.json()["total"] == 8000 + 500 + 1190 + 425
    make_booking(db, listing, guest, d, d + timedelta(days=2))
    _error(client.get(f"/api/listings/{listing.id}/quote", params=params), 409, "dates_unavailable")


SCORES = {"rating": 4, "cleanliness": 5, "accuracy": 4, "checkin": 5, "communication": 5,
          "location": 4, "value": 4}


def _past_stay(db, client, **booking_overrides):
    """A stay that ended today (the earliest day it can be reviewed), guest logged in."""
    _, guest, listing = _setup(db, client)
    booking = make_booking(db, listing, guest, today() - timedelta(days=3), today(),
                           **booking_overrides)
    return listing, booking


def test_review_completed_stay(client, db):
    listing, booking = _past_stay(db, client)
    assert client.get(f"/api/bookings/{booking.id}").json()["reviewed"] is False
    r = client.post(f"/api/bookings/{booking.id}/review", json={**SCORES, "comment": "  Great  "})
    assert r.status_code == 201, r.text
    listed = client.get(f"/api/listings/{listing.id}/reviews").json()["items"]
    assert listed == [r.json()] and r.json()["comment"] == "Great"
    detail = client.get(f"/api/listings/{listing.id}").json()
    assert (detail["rating"], detail["review_count"]) == (4, 1)
    assert client.get(f"/api/bookings/{booking.id}").json()["reviewed"] is True
    assert client.get("/api/bookings/me").json()[0]["reviewed"] is True
    again = client.post(f"/api/bookings/{booking.id}/review", json={**SCORES, "comment": "Again"})
    _error(again, 409, "already_reviewed")


def test_review_rules(client, db):
    listing, booking = _past_stay(db, client, status="cancelled")
    body = {**SCORES, "comment": "Nice"}
    _error(client.post(f"/api/bookings/{booking.id}/review", json=body), 409, "booking_cancelled")
    guest = booking.guest
    ongoing = make_booking(db, listing, guest, today() - timedelta(days=1), today() + timedelta(days=1))
    _error(client.post(f"/api/bookings/{ongoing.id}/review", json=body), 409, "stay_not_finished")
    _error(client.post("/api/bookings/999/review", json=body), 404, "booking_not_found")
    _login(client, "h@x.com")  # even the host cannot review the guest's stay
    _error(client.post(f"/api/bookings/{ongoing.id}/review", json=body), 404, "booking_not_found")


def test_review_validation_and_login(client, db):
    _, booking = _past_stay(db, client)
    path = f"/api/bookings/{booking.id}/review"
    _error(client.post(path, json={**SCORES, "comment": "   "}), 422, "validation_error")
    _error(client.post(path, json={**SCORES, "comment": "x" * 1001}), 422, "validation_error")
    _error(client.post(path, json={**SCORES, "value": 6, "comment": "Hi"}), 422, "validation_error")
    _error(client.post(path, json={"rating": 5, "comment": "Hi"}), 422, "validation_error")
    client.post("/api/auth/logout")
    _error(client.post(path, json={**SCORES, "comment": "Hi"}), 401, "not_authenticated")
