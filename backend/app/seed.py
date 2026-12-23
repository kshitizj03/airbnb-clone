"""Schema and demo data: `python -m app.seed` creates missing tables (and the btree_gist extension)
and seeds an empty database; `--reset` drops every table first. `seed(db)` is a no-op if any user
exists."""
import random
import sys
from collections.abc import Iterator
from datetime import datetime, time, timedelta
from itertools import cycle

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clock import today
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.models import Amenity, Booking, Listing, ListingPhoto, Review, User
from app.pricing import quote
from app.security import hash_password
from app.seed_data import AMENITIES, CITIES, DESCRIPTIONS, GUESTS, HOSTS, PHOTOS, REVIEW_COMMENTS

N_FUTURE_BOOKINGS = 20


def _booking(listing: Listing, guest: User, check_in, nights: int, rng: random.Random) -> Booking:
    check_out = check_in + timedelta(days=nights)
    q = quote(listing.price_per_night, listing.cleaning_fee, check_in, check_out)
    adults = rng.randint(1, max(1, listing.max_guests - 1))
    return Booking(
        listing=listing, guest=guest, check_in=check_in,
        check_out=check_out, adults=adults, nights=nights,
        nightly_price=listing.price_per_night, cleaning_fee=listing.cleaning_fee,
        service_fee=q.service_fee, taxes=q.taxes, total=q.total,
        status="confirmed",
    )


def _review(booking: Booking, p_five: float, comments: dict[int, list[str]],
            rng: random.Random) -> Review:
    # Airbnb-like: mostly 5s, some 4s, rare 3s. p_five is the listing's quality.
    rating = 5 if rng.random() < p_five else (3 if rng.random() < 0.06 else 4)

    def score() -> int:
        return min(5, max(1, rating + rng.choice([-1, 0, 0, 0, 0, 0, 1])))

    scores = {k: score() for k in
              ("cleanliness", "accuracy", "checkin", "communication", "location", "value")}
    return Review(
        booking=booking, listing=booking.listing, author=booking.guest,
        rating=rating, **scores,
        comment=comments[rating].pop(),
        created_at=datetime.combine(booking.check_out, time(10, 0)),
    )


def _photos(cover: str, covers: dict[str, Iterator[str]], rng: random.Random) -> list[ListingPhoto]:
    """The cover comes from the listing's own scene, the other four from rooms inside."""
    first = next(covers[cover])  # taken in turn, so homes in one city never share a cover
    living, bedrooms = (rng.sample([u for u in PHOTOS[k] if u != first], 2)
                        for k in ("living", "bedroom"))
    urls = [first, living[0], bedrooms[0], rng.choice(PHOTOS["kitchen"]),
            living[1] if cover == "bedroom" else bedrooms[1]]
    return [ListingPhoto(url=u, position=p) for p, u in enumerate(urls)]


def seed(db: Session) -> None:
    if db.scalar(select(func.count(User.id))) > 0:
        return
    rng = random.Random(12)
    now = today()
    password_hash = hash_password(get_settings().demo_password)  # one hash, bcrypt is slow

    def joined(min_years: int) -> datetime:
        return datetime.combine(now, time()) - timedelta(
            days=366 * rng.randint(min_years, min_years + 4) + rng.randint(0, 300))

    hosts = [User(email=e, name=n, password_hash=password_hash, is_host=True, created_at=joined(2),
                  bio="Local host who loves sharing the best of the city.") for n, e in HOSTS]
    guests = [User(email=e, name=n, password_hash=password_hash, created_at=joined(1))
              for n, e in GUESTS]
    amenities = [Amenity(slug=s, name=n, category=c) for s, n, c in AMENITIES]
    by_slug = {a.slug: a for a in amenities}
    db.add_all(hosts + guests + amenities)

    listings = []
    covers = {scene: cycle(urls) for scene, urls in PHOTOS.items()}
    for city, (state, country, low, high, homes) in CITIES.items():
        for title, property_type, place_type, locality, lat, lng, bedrooms, cover in homes:
            step = (high - low) // 4  # one price step per bedroom, so a villa costs more than a room
            price_from = low + step * (bedrooms - 1)
            listing = Listing(
                host=hosts[len(listings) % len(hosts)], title=title,
                description=rng.choice(DESCRIPTIONS), property_type=property_type,
                place_type=place_type,
                address=f"{rng.randint(1, 120)}, {locality}",
                city=city, state=state, country=country,
                latitude=lat, longitude=lng,
                price_per_night=round(price_from + rng.randint(0, step), -2),
                cleaning_fee=rng.choice([0, 300, 500, 800, 1000]),
                max_guests=2 * bedrooms, bedrooms=bedrooms,
                beds=bedrooms + (rng.randint(0, 1) if bedrooms > 1 else 0),
                bathrooms=rng.randint(max(1, bedrooms - 1), bedrooms),
                pets_allowed=rng.random() < 0.3, instant_book=rng.random() < 0.7,
            )
            listing.photos = _photos(cover, covers, rng)
            picked = {a.slug: a for a in rng.sample(amenities, rng.randint(8, 18))}
            if cover == "pool" or "pool" in title.lower():
                picked["pool"] = by_slug["pool"]
            if "beach" in title.lower():
                picked["beach-access"] = by_slug["beach-access"]
            else:  # no beach or waterfront in the hills
                picked.pop("beach-access", None)
                picked.pop("waterfront", None)
            listing.amenities = list(picked.values())
            listings.append(listing)
    db.add_all(listings)

    # Past stays walk backwards from today with gaps, so a listing's stays never overlap.
    reviews = []
    for listing in listings:
        end = now - timedelta(days=rng.randint(3, 20))
        p_five = rng.choices([0.98, 0.85, 0.65], weights=[45, 40, 15])[0]  # listing quality tier
        # Shuffled decks: no guest or comment comes up twice on one listing.
        comments = {stars: rng.sample(texts, len(texts)) for stars, texts in REVIEW_COMMENTS.items()}
        for guest in rng.sample(guests, rng.randint(5, 15)):
            nights = rng.randint(2, 5)
            booking = _booking(listing, guest, end - timedelta(days=nights), nights, rng)
            db.add(booking)
            reviews.append(_review(booking, p_five, comments, rng))
            db.add(reviews[-1])
            end -= timedelta(days=nights + rng.randint(2, 15))

    # The demo guest's three latest past stays get no review, so writing one can be tried.
    demo_reviews = sorted((r for r in reviews if r.author is guests[0]),
                          key=lambda r: r.booking.check_out)
    for review in demo_reviews[-3:]:
        review.listing.reviews.remove(review)  # else the listing would save it again
        db.expunge(review)
    # The session numbers pending objects by its pending count, which the expunge just lowered,
    # so objects added from here would tie with earlier ones and get ids in set order. Flushing
    # first keeps the ids the same on every run.
    db.flush()

    # Future stays on distinct listings (one each), so they cannot overlap either.
    # The first few are the demo guest's, so the Trips page has something coming up.
    for i, listing in enumerate(rng.sample(listings, N_FUTURE_BOOKINGS)):
        guest = guests[0] if i < 3 else rng.choice(guests)
        start = now + timedelta(days=rng.randint(7, 150))
        db.add(_booking(listing, guest, start, rng.randint(2, 6), rng))
    db.commit()


if __name__ == "__main__":
    if "--reset" in sys.argv:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        seed(session)
        for model in (User, Listing, ListingPhoto, Amenity, Booking, Review):
            print(f"{model.__tablename__}: {session.scalar(select(func.count()).select_from(model))}")
