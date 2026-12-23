"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { ListingCard } from "@/components/listing/ListingCard";
import { Skeleton } from "@/components/ui/Skeleton";
import { api } from "@/lib/api";
import { homeRow, homeRowPath } from "@/lib/home-row";
import { searchHref } from "@/lib/search-params";
import type { ListingCard as Listing, Page } from "@/lib/types";

const roundBtn =
  "flex size-8 items-center justify-center rounded-full border border-deco bg-surface hover:scale-105 hover:shadow-elevation1 disabled:cursor-default disabled:opacity-30 disabled:hover:scale-100 disabled:hover:shadow-none";

/** `initial` comes from the cached server page. It counts as stale, so the browser refreshes it on load. */
export function CityRow({ city, initial, eager }: { city: string; initial?: Listing[]; eager: boolean }) {
  const { data, isLoadingError, refetch } = useQuery({
    queryKey: ["home-row", city],
    queryFn: async () => homeRow(await api<Page<Listing>>(homeRowPath(city))),
    initialData: initial,
    initialDataUpdatedAt: 0,
  });
  const track = useRef<HTMLDivElement>(null);
  const [edge, setEdge] = useState({ start: true, end: false });

  function onScroll() {
    const el = track.current!;
    setEdge({ start: el.scrollLeft < 4, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 4 });
  }
  const scroll = (dir: -1 | 1) =>
    track.current!.scrollBy({ left: dir * track.current!.clientWidth * 0.8, behavior: "smooth" });

  return (
    <section className="mt-8 first:mt-6">
      <div className="mb-3 flex items-center justify-between">
        <Link
          href={searchHref({ location: city, adults: 0, children: 0, infants: 0, pets: 0, propertyTypes: [], amenities: [] })}
          className="flex items-center gap-2 text-row"
        >
          Popular homes in {city}
          <span className="flex size-6 items-center justify-center rounded-full bg-quaternary">
            <ArrowRight size={14} />
          </span>
        </Link>
        <div className="hidden gap-2 md:flex">
          <button type="button" aria-label={`Scroll ${city} homes left`} disabled={edge.start} onClick={() => scroll(-1)} className={roundBtn}>
            <ChevronLeft size={16} />
          </button>
          <button type="button" aria-label={`Scroll ${city} homes right`} disabled={edge.end} onClick={() => scroll(1)} className={roundBtn}>
            <ChevronRight size={16} />
          </button>
        </div>
      </div>

      {isLoadingError ? (
        <div className="flex h-[220px] flex-col items-center justify-center gap-3 rounded-20 bg-faint">
          <p className="font-medium">Couldn&apos;t load homes</p>
          <button type="button" onClick={() => refetch()} className="rounded-8 border border-hof px-4 py-2 font-medium hover:bg-surface">
            Try again
          </button>
        </div>
      ) : (
        <div
          ref={track}
          onScroll={onScroll}
          className="flex snap-x gap-4 overflow-x-auto pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {!data
            ? Array.from({ length: 8 }, (_, i) => (
                <div key={i} className="w-[180px] shrink-0">
                  <Skeleton className="aspect-[180/171] rounded-20" />
                  <Skeleton className="mt-2 h-4 w-28 rounded-4" />
                  <Skeleton className="mt-1 h-3 w-20 rounded-4" />
                </div>
              ))
            : // Keyed by position: with ids, fresh data in a new order moves the cards and the row scrolls along.
              data.map((l, i) => <ListingCard key={i} listing={l} variant="row" eager={eager} />)}
        </div>
      )}
    </section>
  );
}
