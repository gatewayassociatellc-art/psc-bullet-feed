#!/usr/bin/env python3
"""Builds upsc_feed.json for UPSC Bullet from the official upsc.gov.in pages.

Standard library only (plus curl), so it runs on a free GitHub Actions runner.

  python3 upsc_feed_scraper.py upsc_feed.json

Source: https://www.upsc.gov.in/active-examinations/ (table of exams) and each
exam's detail page (date of notification + notification PDF).

Output shape (what UPSC lib/services/feed_service.dart reads):
  {"fetchedOn": "YYYY-MM-DD", "source": ..., "notices": [
     {post, catNo, dept, lastDate, published, url, qual}, ...]}

Only exams whose application window is still open (last date today or later)
are written. The script exits non-zero and leaves the old file untouched when
the site returns nothing usable, so a bad run never wipes the live feed.
"""
import datetime as dt
import html
import json
import re
import subprocess
import sys
import time

BASE = 'https://www.upsc.gov.in'
LIST_URL = BASE + '/active-examinations/'
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/130 Safari/537.36')
MONTHS = {m: i + 1 for i, m in enumerate(
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'])}


def get(url):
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


def iso(s):
    """'22 Dec 2026, 06:00 PM' or '2 Dec 2026' -> '2026-12-22'; '' if not a date."""
    m = re.search(r'(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})', s or '')
    if not m:
        return ''
    d, mon, y = int(m.group(1)), MONTHS.get(m.group(2).lower()), int(m.group(3))
    try:
        return dt.date(y, mon, d).isoformat() if mon else ''
    except ValueError:
        return ''


def exams(page):
    """Rows of the active examinations table: (detail_url, name, notice_no, last_date)."""
    out = []
    table = re.search(r'<table.*?</table>', page, flags=re.S)
    if not table:
        return out
    for row in re.findall(r'<tr[^>]*>.*?</tr>', table.group(0), flags=re.S):
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, flags=re.S)
        a = re.search(r'href="([^"]+)"', row)
        if len(cells) < 4 or not a:
            continue
        href = a.group(1)
        out.append((href if href.startswith('http') else BASE + href,
                    text(cells[0]), text(cells[1]), iso(text(cells[3]))))
    return out


def detail(page):
    """(date_of_notification, english_pdf_url) from an exam's detail page."""
    flat = text(re.sub(r'<script.*?</script>|<style.*?</style>', ' ', page, flags=re.S))
    m = re.search(r'Date of Notification\s+(\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4})', flat)
    published = iso(m.group(1)) if m else ''
    pdfs = []
    for u in re.findall(r'https?://[^"\'\\\s<>]+?\.pdf', page, flags=re.I):
        u = u.replace('http://', 'https://', 1)
        if u not in pdfs:
            pdfs.append(u)
    english = [u for u in pdfs if 'hindi' not in u.lower()]
    return published, (english or pdfs or [''])[0]


# Who the exam recruits for; the app shows this under the exam name.
_DEPT = [
    (r'combined defence services', 'IMA, INA, AFA & OTA (Ministry of Defence)'),
    (r'national defence academy', 'NDA & Indian Naval Academy (Ministry of Defence)'),
    (r'\bcisf\b', 'Central Industrial Security Force (Ministry of Home Affairs)'),
    (r'central armed police|capf', 'Central Armed Police Forces (Ministry of Home Affairs)'),
    (r'civil services', 'IAS, IPS, IFS and Central Services'),
    (r'indian forest service', 'Indian Forest Service (Ministry of Environment)'),
    (r'engineering services', 'Indian Engineering Services (Railways, CPWD and others)'),
    (r'combined medical services', 'Central Health Services, Railways and others'),
    (r'geo-?scientist', 'Geological Survey of India & Central Ground Water Board'),
    (r'economic service|statistical service', 'Indian Economic Service / Indian Statistical Service'),
    (r'section officers|stenographers', 'Central Secretariat (DoPT), departmental exam'),
]


def dept_of(name):
    n = name.lower()
    for pat, dept in _DEPT:
        if re.search(pat, n):
            return dept
    return 'Union Public Service Commission'


def qual_of(name):
    # NDA is the only regular UPSC exam open after 10+2; the app labels this level.
    return 'plus2' if re.search(r'national defence academy', name, flags=re.I) else 'degree'


def main(dest):
    today = dt.date.today().isoformat()
    rows = exams(get(LIST_URL))
    if not rows:
        sys.exit('active examinations table not found (site layout changed?)')
    notices = []
    for url, name, notice_no, last in rows:
        if not last or last < today:
            continue                      # applications closed or no last date
        published, pdf = detail(get(url))
        cat = notice_no if re.search(r'\d', notice_no or '') else name
        notices.append({'post': name, 'catNo': cat, 'dept': dept_of(name), 'lastDate': last,
                        'published': published, 'url': pdf or url, 'qual': qual_of(name)})
        time.sleep(1)
    if not notices:
        sys.exit('no open examinations parsed; keeping the previous feed')
    notices.sort(key=lambda n: (n['published'], n['catNo']), reverse=True)
    feed = {'fetchedOn': today, 'source': LIST_URL, 'notices': notices}
    with open(dest, 'w', encoding='utf-8') as f:
        json.dump(feed, f, ensure_ascii=False, indent=1)
    print(f'{len(notices)} open examinations from {len(rows)} listed -> {dest}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'upsc_feed.json')
