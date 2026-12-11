#!/usr/bin/env python3
"""Builds feed.json for PSC Bullet from the official keralapsc.gov.in pages.

Standard library only, so it runs on a free GitHub Actions runner as is.

  python3 tool/psc_feed_scraper.py feed.json

Output shape (what lib/services/feed_service.dart reads):
  {"fetchedOn": "YYYY-MM-DD", "source": ..., "notices": [
     {post, catNo, dept, lastDate, published, url, qual}, ...]}

The script exits non-zero and leaves the old file untouched when the site
returns nothing usable, so a bad run never wipes the live feed.
"""
import datetime as dt
import html
import json
import re
import subprocess
import sys
import time

BASE = 'https://www.keralapsc.gov.in'
LIST_URL = BASE + '/index.php/notifications'
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/130 Safari/537.36')
KEEP_CLOSED_DAYS = 0      # keep notices whose last date is today or later
MAX_GAZETTES = 12         # newest gazettes to open on each run


def get(url):
    # The site answers 403 to Python's urllib but serves curl with a browser
    # User-Agent, so fetch through curl (present on every GitHub runner).
    last = ''
    for attempt in range(3):
        r = subprocess.run(['curl', '-sSL', '--max-time', '60', '-A', UA, '-H', 'Accept-Language: en',
                            '-w', '\n%{http_code}', url], capture_output=True, text=True, errors='ignore')
        body, _, code = r.stdout.rpartition('\n')
        if r.returncode == 0 and code == '200':
            return body
        last = f'{url}: curl exit {r.returncode}, HTTP {code} {r.stderr.strip()}'
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(last)


def text(s):
    return html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', s))).strip()


def gazettes(page):
    """Rows of the notifications table: (url, title, lastDate)."""
    out = []
    for row in re.findall(r'<tr.*?</tr>', page, flags=re.S):
        a = re.search(r'<a href="([^"]+)"[^>]*>(.*?)</a>', row, flags=re.S)
        d = re.search(r'<time datetime="(\d{4}-\d{2}-\d{2})', row)
        if a and d:
            href = a.group(1)
            out.append((href if href.startswith('http') else BASE + href, text(a.group(2)), d.group(1)))
    return out


def published_from(title):
    m = re.search(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', title)
    if not m:
        return ''
    d, mo, y = (int(x) for x in m.groups())
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return ''


# Rough level from the post name; the app labels it "(estimated)".
_DEGREE = r'professor|lecturer|surgeon|officer gr|engineer|manager|executive|accounts officer|prosecutor|' \
          r'scientist|doctor|medical officer|assistant director|research|statistic|teacher \(|hsst|hsa|' \
          r'secretary|auditor|programmer|analyst|librarian gr i\b|deputy|junior manager|system'
_PLUS2 = r'beat forest|civil police|police constable|excise|fireman|clerk|typist|assistant gr|ldc|lgs?\b|' \
         r'village field|steno|data entry|computer assistant|confidential assistant|cashier'
_TENTH = r'driver|peon|watchman|attender|cook|sweeper|helper|last grade|office attendant|security guard|' \
         r'caretaker|cleaner|night watch|fire and rescue officer \(driver'


def qual_of(post):
    p = post.lower()
    if re.search(_TENTH, p):
        return '10th'
    if re.search(_DEGREE, p):
        return 'degree'
    if re.search(_PLUS2, p):
        return 'plus2'
    return 'other'


def split_post_dept(name):
    """'Post (NCA..)- Dept (x - y) Service' -> post, dept: the first dash that
    is followed by a space and sits outside brackets separates the two."""
    depth = 0
    for i, ch in enumerate(name):
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        elif ch == '-' and depth == 0 and name[i + 1:i + 2] == ' ':
            return name[:i].strip(), name[i + 1:].strip()
    return name.strip(), ''


def notices_in(page, last_date, published):
    out = []
    for href, label in re.findall(r'<a href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page, flags=re.S | re.I):
        label = text(label)
        m = re.match(r'(.*?)\s*\((?:Cat|Category)\.?\s*No\.?\s*:?\s*([^)]+)\)\s*$', label, flags=re.I)
        if not m:
            continue
        name, cat = m.group(1).strip(), m.group(2).strip().replace(' ', '')
        post, dept = split_post_dept(name)
        url = href.replace('http://', 'https://', 1)
        if url.startswith('/'):
            url = BASE + url
        out.append({'post': post.strip(), 'catNo': cat, 'dept': dept.strip(), 'lastDate': last_date,
                    'published': published, 'url': url, 'qual': qual_of(post)})
    return out


def main(dest):
    today = dt.date.today()
    rows = gazettes(get(LIST_URL))
    if not rows:
        sys.exit('notifications table not found (site layout changed?)')
    cutoff = (today - dt.timedelta(days=KEEP_CLOSED_DAYS)).isoformat()
    notices, seen = [], set()
    for url, title, last in rows[:MAX_GAZETTES]:
        if last < cutoff:
            continue
        for n in notices_in(get(url), last, published_from(title)):
            key = (n['catNo'], n['post'])
            if key not in seen:
                seen.add(key)
                notices.append(n)
        time.sleep(1)
    if not notices:
        sys.exit('no open notifications parsed; keeping the previous feed')
    notices.sort(key=lambda n: (n['published'], n['catNo']), reverse=True)
    feed = {'fetchedOn': today.isoformat(), 'source': BASE + '/notifications', 'notices': notices}
    with open(dest, 'w', encoding='utf-8') as f:
        json.dump(feed, f, ensure_ascii=False, indent=1)
    print(f'{len(notices)} open notifications from {len(rows)} gazettes -> {dest}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'feed.json')
