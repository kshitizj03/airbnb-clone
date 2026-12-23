import hashlib
import re
import statistics
from datetime import date

import pytest
from psycopg import errors
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.clock import today
from app.db import Base
from app.models import Booking, Listing, ListingPhoto, Review, User, listing_amenities
from app.seed import seed
from app.seed_data import CITIES, PHOTOS
from tests.factories import make_booking, make_listing, make_user


def test_booking_requires_checkout_after_checkin(db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    with pytest.raises(IntegrityError):
        make_booking(db, listing, guest, date(2027, 1, 5), date(2027, 1, 5))


def test_confirmed_stays_cannot_overlap(db):
    # Straight to the database, past the API's pre-check: the exclusion constraint is the guard.
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    listing = make_listing(db, host)
    make_booking(db, listing, guest, date(2027, 1, 5), date(2027, 1, 8))
    make_booking(db, listing, guest, date(2027, 1, 6), date(2027, 1, 7), status="cancelled")
    make_booking(db, listing, guest, date(2027, 1, 8), date(2027, 1, 10))  # back to back
    make_booking(db, make_listing(db, host), guest, date(2027, 1, 5), date(2027, 1, 8))
    with pytest.raises(IntegrityError) as err:
        make_booking(db, listing, guest, date(2027, 1, 7), date(2027, 1, 9))
    assert isinstance(err.value.orig, errors.ExclusionViolation)


def _review(booking):
    return Review(
        booking_id=booking.id, listing_id=booking.listing_id, author_id=booking.guest_id,
        rating=5, cleanliness=5, accuracy=5, checkin=5, communication=5, location=5, value=5,
        comment="Great stay",
    )


def test_review_is_one_per_booking(db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    booking = make_booking(db, make_listing(db, host), guest, date(2026, 1, 5), date(2026, 1, 7))
    db.add(_review(booking))
    db.commit()
    db.add(_review(booking))
    with pytest.raises(IntegrityError):
        db.commit()


def test_review_scores_are_1_to_5(db):
    host, guest = make_user(db, "h@x.com"), make_user(db, "g@x.com")
    booking = make_booking(db, make_listing(db, host), guest, date(2026, 1, 5), date(2026, 1, 7))
    review = _review(booking)
    review.value = 6
    db.add(review)
    with pytest.raises(IntegrityError):
        db.commit()


def test_foreign_keys_enforced(db):
    with pytest.raises(IntegrityError):
        make_listing(db, User(id=999, email="ghost@x.com", name="G", password_hash="x"))


def test_listing_checks(db):
    host = make_user(db, "h@x.com")
    with pytest.raises(IntegrityError):
        make_listing(db, host, property_type="castle")


def test_photo_positions_are_unique_per_listing(db):
    host = make_user(db, "h@x.com")
    listing = make_listing(db, host)  # has a photo at position 0
    db.add(ListingPhoto(listing_id=listing.id, url="https://images.unsplash.com/b", position=0))
    with pytest.raises(IntegrityError) as err:
        db.commit()
    assert isinstance(err.value.orig, errors.UniqueViolation)


def _seed_digest(db) -> str:
    """A stable fingerprint of the seeded rows that matter, ordered by id."""
    rows = [
        db.execute(select(User.id, User.email, User.name, User.is_host).order_by(User.id)).all(),
        db.execute(select(Listing.id, Listing.host_id, Listing.title, Listing.city,
                          Listing.latitude, Listing.longitude, Listing.price_per_night,
                          Listing.cleaning_fee, Listing.max_guests, Listing.bedrooms,
                          Listing.beds, Listing.bathrooms).order_by(Listing.id)).all(),
        db.execute(select(ListingPhoto.listing_id, ListingPhoto.position, ListingPhoto.url)
                   .order_by(ListingPhoto.listing_id, ListingPhoto.position)).all(),
        db.execute(select(listing_amenities).order_by(*listing_amenities.c)).all(),
        db.execute(select(Booking.id, Booking.listing_id, Booking.guest_id, Booking.check_in,
                          Booking.check_out, Booking.adults, Booking.total)
                   .order_by(Booking.id)).all(),
        db.execute(select(Review.booking_id, Review.rating, Review.cleanliness, Review.value,
                          Review.comment).order_by(Review.booking_id)).all(),
    ]
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def test_seed_is_deterministic(db):
    seed(db)
    first = _seed_digest(db)
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))  # a fresh, empty schema
    db.commit()
    db.expunge_all()  # forget the first run's objects; the new rows reuse their ids
    seed(db)
    assert _seed_digest(db) == first


def test_seed_is_complete(db):
    seed(db)
    assert db.scalar(select(func.count(Listing.id))) >= 78
    assert db.scalar(select(func.count(User.id))) == 26
    assert all(len(listing.photos) == 5 for listing in db.scalars(select(Listing)))
    assert db.scalar(select(func.count(Booking.id)).where(Booking.check_in > today())) >= 15
    unreviewed = (select(func.count(Booking.id)).join(User, User.id == Booking.guest_id)
                  .outerjoin(Review, Review.booking_id == Booking.id)
                  .where(User.email == "demo.guest@airbnb-clone.test", Review.id.is_(None),
                         Booking.check_out <= today()))
    assert db.scalar(unreviewed) == 3  # past stays the demo guest can still review
    seed(db)  # second call is a no-op
    assert db.scalar(select(func.count(User.id))) == 26


def test_seed_listings_are_believable(db):
    seed(db)
    specs = {title: (city, locality, bedrooms) for city, (_, _, _, _, homes) in CITIES.items()
             for title, _, _, locality, _, _, bedrooms, _ in homes}
    snow, interiors = set(PHOTOS["snow"]), set(PHOTOS["living"] + PHOTOS["bedroom"])
    covers = {}
    for listing in db.scalars(select(Listing)):
        city, locality, bedrooms = specs[listing.title]
        urls = [p.url for p in listing.photos]
        assert listing.address.endswith(f", {locality}")
        assert listing.bedrooms == bedrooms
        assert listing.beds >= bedrooms and listing.max_guests == 2 * bedrooms
        if "studio" in listing.title.lower():
            assert (listing.bedrooms, listing.beds, listing.max_guests) == (1, 1, 2)
        if bhk := re.search(r"(\d)BHK", listing.title):
            assert listing.bedrooms == int(bhk[1])
        low, high = CITIES[city][2:4]
        assert listing.price_per_night >= low + (high - low) // 4 * (bedrooms - 1) - 100
        assert len(set(urls)) == 5
        assert city in ("Manali", "Shimla") or not snow & set(urls)
        if listing.place_type != "entire_home":
            assert urls[0] in interiors
        slugs, title = {a.slug for a in listing.amenities}, listing.title.lower()
        assert ("beach-access" in slugs) == ("beach" in title)
        assert "pool" in slugs or "pool" not in title
        covers.setdefault(city, []).append(urls[0])
    assert all(len(set(c)) == len(c) for c in covers.values())  # no repeats within a city
    for host in db.scalars(select(User).where(User.is_host)):
        assert today().year - host.created_at.year >= 2  # "Superhost · New host" made no sense


def test_seed_reviews_do_not_repeat_on_a_listing(db):
    seed(db)
    for listing in db.scalars(select(Listing)):
        for values in ([r.comment for r in listing.reviews], [r.author_id for r in listing.reviews]):
            assert len(values) == len(set(values)), listing.title


def test_seed_demo_guest_has_upcoming_trips(db):
    seed(db)
    upcoming = (select(func.count(Booking.id)).join(User, User.id == Booking.guest_id)
                .where(User.email == "demo.guest@airbnb-clone.test", Booking.check_in > today()))
    assert db.scalar(upcoming) >= 3


def test_seed_ratings_look_like_airbnb(db):
    seed(db)
    scores = ("rating", "cleanliness", "accuracy", "checkin", "communication", "location", "value")
    averages = []
    for listing in db.scalars(select(Listing)):
        reviews = listing.reviews
        assert all(1 <= getattr(r, k) <= 5 for r in reviews for k in scores)
        averages.append((sum(r.rating for r in reviews) / len(reviews), len(reviews)))
    assert min(a for a, _ in averages) >= 4.4
    assert statistics.median(a for a, _ in averages) >= 4.75
    assert sum(1 for a, n in averages if a >= 4.9 and n >= 5) >= 15


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_root_redirects_to_docs(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/docs"
