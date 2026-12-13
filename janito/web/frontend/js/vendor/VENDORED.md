# Vendored frontend libraries

All third-party browser libraries are vendored with pinned versions so the
web UI works offline (Docker, air-gapped hosts) and never executes
mutable third-party CDN code at runtime.

| File | Library | Version | Source |
|------|---------|---------|--------|
| `marked.min.js` | marked | 12.0.2 | https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js |
| `purify.min.js` | DOMPurify | 3.2.6 | https://cdn.jsdelivr.net/npm/dompurify@3.2.6/dist/purify.min.js |
| `alpine.min.js` | Alpine.js | 3.14.8 | https://cdn.jsdelivr.net/npm/alpinejs@3.14.8/dist/cdn.min.js |
| `highlight.min.js` | highlight.js | 11.11.1 | https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11.11.1/build/highlight.min.js |
| `../../css/highlight-tokyo-night-dark.css` | highlight.js theme | 11.11.1 | https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11.11.1/build/styles/tokyo-night-dark.min.css |

To upgrade a library, download the exact new version from the URL above,
replace the file, and update this table. Licenses remain those of the
respective upstream projects (marked/Alpine: MIT; DOMPurify: Apache-2.0/MPL-2.0;
highlight.js: BSD-3-Clause).
