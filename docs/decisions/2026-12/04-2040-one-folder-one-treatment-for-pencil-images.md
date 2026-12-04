# Every pencil image is in one folder, framed, and written to both the app and the site

**What:** the generated pencil sources are all in `brand/pencil/<name>.jpg` (or `.png`), no longer split into `illustrations/` and `sketches/` with the logomark beside them. `scripts/pencil_masks.py` treats every source the same: it frames the masks (cut to the drawing plus 3% of its longest side), caps their longest side at 1200 px (`SIZE`), and writes them to both `web/public/brand/pencil/` and `site/src/assets/pencil/`. Both `PencilImage` components, the design page and the site's favicon fit the masks whole in their box and centre them (`mask-size: contain`, `preserveAspectRatio="xMidYMid meet"`), so the box sets the size and the drawing touches it on its longer side.

**Why:** the folders only encoded where an image went, how large it was and whether it was framed. Unframed sketches carried Gemini's wide, uneven margins into the app, so placing them took per-image layout work, and an image could not be shown on the other end without moving its file or adding a special case like the logomark's. With one treatment, the script needs no routing and no manifest.

**Choices:**
- Every image goes to both ends rather than only where it is used today. That means about 1.7 MB of masks on each side, in plain git, so the site and the API image still build without LFS.
- A manifest of targets, sizes and framing per image was not added, because nothing varies per image any more.
- The masks stay out of LFS (`.gitattributes`), as Cloudflare Pages and CI's `site` job check out without it.
- Cost: the logomark's masks grew from about 22 KB to about 134 KB, and the favicon, which embeds them, from about 30 KB to about 180 KB.
