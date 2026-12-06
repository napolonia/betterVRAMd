# Vendored browser dependencies

These pinned browser distributions are served locally by the betterVRAMd API. The WebUI does not fetch Markdown dependencies from a CDN and remains usable without an internet connection.

| Asset | Version | Upstream project | License |
| --- | --- | --- | --- |
| `markdown-it.min.js` | 14.3.1 | [markdown-it](https://github.com/markdown-it/markdown-it) | MIT |
| `purify.min.js` | 3.4.17 | [DOMPurify](https://github.com/cure53/DOMPurify) | Apache-2.0 or MPL-2.0 |

The adjacent license files contain the upstream license texts. Preserve the version banners and license notices when updating either distribution.

The Markdown renderer disables raw HTML and Markdown image syntax, then sanitizes generated HTML with a restrictive tag/attribute allowlist before DOM insertion. The sanitizer is a separate security boundary; do not remove it or replace it with parser configuration alone.
