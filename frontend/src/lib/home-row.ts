import type { ListingCard, Page } from "./types";

// Shared by the server page and the browser refresh, so both show the same homes.
export const homeRowPath = (city: string) => `/api/listings?location=${encodeURIComponent(city)}&page=1`;
export const homeRow = (page: Page<ListingCard>) => page.items.slice(0, 8);
