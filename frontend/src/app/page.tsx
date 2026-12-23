import { CityRow } from "@/components/home/CityRow";
import { homeRow, homeRowPath } from "@/lib/home-row";
import { serverApi } from "@/lib/server-api";
import type { ListingCard, Page } from "@/lib/types";

const CITIES = ["Goa", "Jaipur", "Manali", "Udaipur", "Mumbai", "Bengaluru"];

async function initialRow(city: string) {
  try {
    return homeRow(await serverApi<Page<ListingCard>>(homeRowPath(city), 20_000));
  } catch (e) {
    // A build without an API (CI) ships an empty page and the browser loads the rows. On the live site
    // the error goes through instead, so Next keeps serving the last good page.
    if (process.env.NEXT_PHASE === "phase-production-build") return undefined;
    throw e;
  }
}

// Static page, rebuilt in the background at most every 5 minutes (see serverApi).
export default async function Home() {
  const rows = await Promise.all(CITIES.map(initialRow));
  return (
    <div className="mx-auto max-w-[1760px] px-4 py-4 pb-20 md:px-12">
      {CITIES.map((city, i) => (
        <CityRow key={city} city={city} initial={rows[i]} eager={i < 2} />
      ))}
    </div>
  );
}
