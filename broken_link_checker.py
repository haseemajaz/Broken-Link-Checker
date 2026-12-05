#!/usr/bin/env python3
"""
Broken Link Checker — crawl a website and report every broken link.

Give it a start URL. It crawls same-site pages (up to a limit you set),
collects every link on those pages, checks each link's HTTP status, and
reports the broken ones (4xx, 5xx, timeouts, connection errors) together
with the page each broken link was found on. Results are printed as a
summary and saved to a CSV file.

No API keys, no third-party packages — Python 3.8+ standard library only.

Usage:
    python broken_link_checker.py https://example.com
    python broken_link_checker.py example.com --max-pages 200
    python broken_link_checker.py            # prompts for the URL

Exit codes: 0 = no broken links, 1 = broken links found, 2 = could not run.

Author: Haseem Ajaz (https://github.com/haseemajaz)
License: MIT
"""

import argparse
import csv
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

USER_AGENT = "BrokenLinkChecker/1.0 (+https://github.com/haseemajaz/Broken-Link-Checker)"
MAX_BODY_BYTES = 2_000_000  # don't download huge pages just to find links


# --------------------------------------------------------------------------
# URL helpers
# --------------------------------------------------------------------------

def normalize_url(url):
    """Return a canonical form of `url`, or None if it isn't http(s)."""
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    host = parts.hostname.lower()
    # Drop default ports so :80 and no-port count as the same URL.
    if parts.port and not (
        (parts.scheme == "http" and parts.port == 80)
        or (parts.scheme == "https" and parts.port == 443)
    ):
        host = f"{host}:{parts.port}"
    path = parts.path or "/"
    # Fragments (#section) never change what the server returns, so drop them.
    return urllib.parse.urlunsplit((parts.scheme, host, path, parts.query, ""))


def site_key(url):
    """Hostname with any leading 'www.' removed, for same-site comparison."""
    host = urllib.parse.urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def ensure_scheme(url):
    """Let users type 'example.com' instead of 'https://example.com'."""
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    return url


# --------------------------------------------------------------------------
# Link extraction
# --------------------------------------------------------------------------

class LinkParser(HTMLParser):
    """Collects href values from <a> tags."""

    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            for name, value in attrs:
                if name == "href" and value:
                    self.hrefs.append(value)


def extract_links(html, base_url):
    """All absolute http(s) links found in `html`, resolved against base_url."""
    parser = LinkParser()
    try:
        parser.feed(html)
    except Exception:
        pass  # malformed HTML: keep whatever links were collected so far
    links = []
    for href in parser.hrefs:
        href = href.strip()
        # Skip anchors and non-web schemes (mailto:, tel:, javascript:, ...).
        if not href or href.startswith("#"):
            continue
        absolute = normalize_url(urllib.parse.urljoin(base_url, href))
        if absolute:
            links.append(absolute)
    return links


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def make_opener(insecure=False):
    handlers = []
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def fetch_page(opener, url, timeout):
    """
    GET a page for crawling. Returns (final_url, html_or_None, error_or_None).
    html is None when the response isn't HTML (PDF, image, ...) — such URLs
    are still link-checked later, just not crawled for more links.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=timeout) as response:
            final_url = normalize_url(response.geturl()) or url
            content_type = response.headers.get_content_type()
            if content_type != "text/html":
                return final_url, None, None
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read(MAX_BODY_BYTES)
            return final_url, body.decode(charset, errors="replace"), None
    except urllib.error.HTTPError as e:
        return url, None, f"HTTP {e.code}"
    except Exception as e:  # URLError, timeout, SSL error, ...
        return url, None, describe_error(e)


def check_link(opener, url, timeout):
    """
    Check one link. Returns a dict: url, status (int or None), final_url, error.
    Tries HEAD first (cheap); some servers reject HEAD, so 403/405/501 and
    HEAD failures fall back to GET.
    """
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT}, method=method
        )
        try:
            with opener.open(request, timeout=timeout) as response:
                final_url = normalize_url(response.geturl()) or url
                return {
                    "url": url,
                    "status": response.status,
                    "final_url": final_url if final_url != url else "",
                    "error": "",
                }
        except urllib.error.HTTPError as e:
            # A real answer from the server. Retry with GET only when the
            # server seems to dislike HEAD itself.
            if method == "HEAD" and e.code in (403, 405, 501):
                continue
            return {"url": url, "status": e.code, "final_url": "", "error": ""}
        except Exception as e:
            if method == "HEAD":
                continue  # HEAD may be blocked; give GET a chance
            return {"url": url, "status": None, "final_url": "",
                    "error": describe_error(e)}
    # Unreachable, but keep the return type obvious.
    return {"url": url, "status": None, "final_url": "", "error": "unknown error"}


def describe_error(e):
    if isinstance(e, urllib.error.URLError):
        reason = e.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            return "timeout"
        return str(reason)
    if isinstance(e, TimeoutError):
        return "timeout"
    return str(e) or e.__class__.__name__


def is_broken(result):
    """Broken = no response at all, or a 4xx/5xx status."""
    return result["status"] is None or result["status"] >= 400


# --------------------------------------------------------------------------
# Crawl
# --------------------------------------------------------------------------

def crawl(opener, start_url, max_pages, timeout, delay):
    """
    BFS crawl of same-site pages starting at start_url.
    Returns (pages_crawled, links) where links maps link URL -> set of
    source pages it was found on. Raises RuntimeError if the start URL
    itself can't be fetched.
    """
    start_final, start_html, start_error = fetch_page(opener, start_url, timeout)
    if start_error:
        raise RuntimeError(f"could not fetch start URL {start_url}: {start_error}")

    base_site = site_key(start_final)  # follow e.g. non-www -> www redirect
    queue = deque([start_final])
    queued = {start_final}
    crawled = []
    links = {}
    # Seed with the start page we already fetched, so we don't fetch it twice.
    prefetched = {start_final: start_html}

    while queue and len(crawled) < max_pages:
        page_url = queue.popleft()
        if page_url in prefetched:
            html = prefetched.pop(page_url)
        else:
            if delay:
                time.sleep(delay)
            _, html, _ = fetch_page(opener, page_url, timeout)
        crawled.append(page_url)
        print(f"  [{len(crawled)}] {page_url}")
        if html is None:
            continue  # not HTML, or fetch failed (link check will report it)
        for link in extract_links(html, page_url):
            links.setdefault(link, set()).add(page_url)
            if (
                site_key(link) == base_site
                and link not in queued
                and len(crawled) + len(queue) < max_pages
            ):
                queued.add(link)
                queue.append(link)

    return crawled, links


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source_page", "link_url", "status", "final_url", "error"])
        writer.writerows(rows)


def print_summary(start_url, pages, results, broken, links, csv_path):
    print()
    print("=" * 60)
    print(f"Broken link report for {start_url}")
    print("=" * 60)
    print(f"Pages crawled:  {len(pages)}")
    print(f"Links checked:  {len(results)}")
    print(f"Broken links:   {len(broken)}")
    if broken:
        print()
        for result in sorted(broken, key=lambda r: r["url"]):
            status = result["status"] if result["status"] is not None else result["error"]
            print(f"[{status}] {result['url']}")
            sources = sorted(links[result["url"]])
            for source in sources[:5]:
                print(f"    found on: {source}")
            if len(sources) > 5:
                print(f"    ... and {len(sources) - 5} more page(s)")
        print()
        print("Note: a 403 can mean bot protection rather than a dead page —")
        print("open those links in a browser before removing them.")
    else:
        print()
        print("No broken links found. Nice and clean.")
    print()
    print(f"Full results saved to: {csv_path}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Crawl a website and report every broken link, "
                    "with the page each one was found on."
    )
    parser.add_argument("url", nargs="?",
                        help="website to check, e.g. https://example.com "
                             "(asked interactively if omitted)")
    parser.add_argument("--max-pages", type=int, default=100,
                        help="max same-site pages to crawl (default: 100)")
    parser.add_argument("--timeout", type=float, default=10,
                        help="seconds to wait per request (default: 10)")
    parser.add_argument("--delay", type=float, default=0,
                        help="seconds to wait between page fetches, "
                             "to be gentle on small servers (default: 0)")
    parser.add_argument("--workers", type=int, default=10,
                        help="parallel link checks (default: 10)")
    parser.add_argument("--internal-only", action="store_true",
                        help="only check links to the same site, "
                             "skip external links")
    parser.add_argument("--all", action="store_true",
                        help="include working links in the CSV too "
                             "(default: broken links only)")
    parser.add_argument("--insecure", action="store_true",
                        help="skip TLS certificate verification "
                             "(for staging sites with bad certs)")
    parser.add_argument("-o", "--output", default="broken-links.csv",
                        help="CSV file to write (default: broken-links.csv)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    url = args.url
    if not url:
        try:
            url = input("Enter the website URL to check: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nNo URL given, nothing to do.")
            return 2
    start_url = normalize_url(ensure_scheme(url))
    if not start_url:
        print(f"That doesn't look like a valid URL: {url!r}")
        return 2

    opener = make_opener(insecure=args.insecure)

    print(f"Crawling {start_url} (up to {args.max_pages} pages)...")
    try:
        pages, links = crawl(opener, start_url, args.max_pages,
                             args.timeout, args.delay)
    except RuntimeError as e:
        print(f"Error: {e}")
        return 2
    except KeyboardInterrupt:
        print("\nStopped during crawl.")
        return 2

    to_check = sorted(links)
    if args.internal_only:
        base_site = site_key(pages[0])
        to_check = [u for u in to_check if site_key(u) == base_site]

    print(f"\nChecking {len(to_check)} unique links...")
    results = {}
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for result in pool.map(
                lambda u: check_link(opener, u, args.timeout), to_check
            ):
                results[result["url"]] = result
    except KeyboardInterrupt:
        print("\nStopped during link checking.")
        return 2

    broken = [r for r in results.values() if is_broken(r)]

    rows = []
    for result in sorted(results.values(), key=lambda r: r["url"]):
        if not args.all and not is_broken(result):
            continue
        for source in sorted(links[result["url"]]):
            rows.append([
                source,
                result["url"],
                result["status"] if result["status"] is not None else "",
                result["final_url"],
                result["error"],
            ])
    write_csv(args.output, rows)

    print_summary(start_url, pages, results, broken, links, args.output)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
