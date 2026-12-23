import type { Metadata } from "next";
import { unstable_cache } from "next/cache";
import { notFound } from "next/navigation";
import { cache, Suspense } from "react";
import { ListingPage } from "@/components/listing/ListingPage";
import { ApiError } from "@/lib/api";
import { placeName } from "@/lib/format";
import { coverForSharing } from "@/lib/photo";
import { serverApi } from "@/lib/server-api";
import type { ListingDetail } from "@/lib/types";

interface Props {
  params: Promise<{ id: string }>;
}

// null means "no such listing". It is cached like any answer, so it replaces the old copy of a deleted
// listing. A plain cached fetch never stores a 404 and would keep serving that old copy.
const findListing = unstable_cache(
  async (id: string) => {
    try {
      return await serverApi<ListingDetail>(`/api/listings/${encodeURIComponent(id)}`, 1_500);
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 422)) return null;
      throw e; // other failures are not cached
    }
  },
  ["listing"],
  { revalidate: 300 },
);

// cache(): the metadata and the page share one request.
const getListing = cache(async (id: string) => {
  const listing = await findListing(id).catch(() => undefined); // API asleep or down: the browser loads it
  if (listing === null) notFound();
  return listing;
});

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const listing = await getListing((await params).id);
  if (!listing) return {};
  const title = `${listing.title} - Airbnb clone`;
  const description = `${placeName(listing.city, listing.state, listing.country)}. ${listing.description}`;
  const images = listing.photos.slice(0, 1).map(coverForSharing);
  return { title, description, openGraph: { title, description, images }, twitter: { card: "summary_large_image" } };
}

export default async function Page({ params }: Props) {
  const { id } = await params;
  const listing = await getListing(id);
  // The listing page reads dates, guests and modals from the URL (useSearchParams), which needs a Suspense boundary.
  return (
    <Suspense>
      <ListingPage id={id} initial={listing} />
    </Suspense>
  );
}
