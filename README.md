# Broken Link Checker

[![Install with Pinokio](https://badges.pinokio.co/install.svg)](https://pinokio.co/resolve?url=https://github.com/haseemajaz/Broken-Link-Checker)

Crawl a website, check every link on it, and get a clean report of the
broken ones — with the exact page each broken link was found on, so you can
go fix it instead of hunting for it.

Broken links waste crawl budget, leak link equity, and send visitors to dead
ends. I check for them on every site I audit, so I built the small tool I
actually wanted: point it at a site, get a CSV, fix the links. No API keys,
no accounts, no dependencies — it runs on plain Python and your own machine.

## Install

**One click with Pinokio:** click the badge above, then Install, then Start.
It asks for the website URL and does the rest.

**Or with Python directly** (3.8 or newer, nothing to pip install):

```bash
git clone https://github.com/haseemajaz/Broken-Link-Checker.git
cd Broken-Link-Checker
python broken_link_checker.py https://example.com
```

## Usage

```bash
# Basic check — crawls up to 100 pages
python broken_link_checker.py https://example.com

# Bigger site, crawl more pages
python broken_link_checker.py https://example.com --max-pages 500

# Be gentle on a small server: wait 1 second between page fetches
python broken_link_checker.py https://example.com --delay 1

# Only check links to your own site, skip external ones
python broken_link_checker.py https://example.com --internal-only

# Save the report somewhere specific, including working links too
python broken_link_checker.py https://example.com --all -o report.csv

# No URL argument? It asks you for one.
python broken_link_checker.py
```

## What it does

- Crawls same-site pages starting from your URL (www and non-www count as
  the same site), up to `--max-pages` pages.
- Collects every link on those pages — internal and external — and checks
  each unique link once, in parallel, so big sites stay fast.
- Follows redirects and records where a link finally lands.
- Handles relative URLs, timeouts, and servers that reject HEAD requests
  (it retries with GET).
- Reports broken links (4xx, 5xx, timeouts, connection errors) in the
  terminal and saves them to `broken-links.csv` with columns:
  `source_page, link_url, status, final_url, error`.
- Exit code is `1` when broken links are found and `0` when the site is
  clean, so you can drop it into a script or CI job.

One honest warning: a `403` sometimes means bot protection, not a dead
page. Open those links in your browser before you remove them.

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `--max-pages` | 100 | Max same-site pages to crawl |
| `--timeout` | 10 | Seconds to wait per request |
| `--delay` | 0 | Seconds between page fetches |
| `--workers` | 10 | Parallel link checks |
| `--internal-only` | off | Skip external links |
| `--all` | off | Include working links in the CSV |
| `--insecure` | off | Skip TLS verification (staging sites) |
| `-o`, `--output` | `broken-links.csv` | CSV file to write |

## License

MIT — use it, fork it, ship it. See [LICENSE](LICENSE).

Built by [Haseem Ajaz](https://haseemajaz.com), technical SEO. More of my
tools are on [GitHub](https://github.com/haseemajaz) and
[Pinokio](https://pinokio.co/u/haseemajaz).
