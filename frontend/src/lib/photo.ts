/**
 * Image props for a slot `width` CSS pixels wide: Unsplash resizes for normal and 2x screens.
 * Anything else (uploads in Vercel Blob) is served as it is.
 */
export function photoProps(src: string | undefined, width: number): { src: string | undefined; srcSet?: string } {
  if (!src?.startsWith("https://images.unsplash.com/")) return { src };
  const at = (w: number) => {
    const url = new URL(src);
    url.searchParams.set("w", String(w));
    url.searchParams.delete("h"); // the height belonged to the old width
    url.searchParams.set("auto", "format"); // WebP or AVIF where supported
    return url.href;
  };
  return { src: at(width), srcSet: `${at(width)} 1x, ${at(width * 2)} 2x` };
}

/** The cover cropped to the 1200x630 shape that link previews use. */
export function coverForSharing(src: string): string {
  if (!src.startsWith("https://images.unsplash.com/")) return src;
  const url = new URL(src);
  for (const [k, v] of [["w", "1200"], ["h", "630"], ["fit", "crop"]]) url.searchParams.set(k, v);
  return url.href;
}
