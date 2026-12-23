import assert from "node:assert/strict";
import { coverForSharing, photoProps } from "./photo.ts";

const u = "https://images.unsplash.com/photo-1?w=1200&q=80";
assert.deepEqual(photoProps(u, 260), {
  src: "https://images.unsplash.com/photo-1?w=260&q=80&auto=format",
  srcSet: "https://images.unsplash.com/photo-1?w=260&q=80&auto=format 1x, https://images.unsplash.com/photo-1?w=520&q=80&auto=format 2x",
});
assert.equal(photoProps("https://images.unsplash.com/photo-1?w=900&h=300", 100).src.includes("h=300"), false, "a stale height would change the crop");
const blob = "https://x.public.blob.vercel-storage.com/listings/a.jpg";
assert.deepEqual(photoProps(blob, 260), { src: blob }, "uploads are served as they are");
assert.deepEqual(photoProps("not a url", 260), { src: "not a url" });
assert.deepEqual(photoProps(undefined, 260), { src: undefined }, "a listing without photos");
assert.equal(coverForSharing(u), "https://images.unsplash.com/photo-1?w=1200&q=80&h=630&fit=crop");
assert.equal(coverForSharing(blob), blob);
console.log("photo checks passed");
