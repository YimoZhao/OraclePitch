"""
CSLC historical odds bulk scraper v4
====================================
Usage:
  python oracle/io/fetch_cslc_history.py          # incremental
  python oracle/io/fetch_cslc_history.py --fresh  # wipe and re-scrape
  python oracle/io/fetch_cslc_history.py --debug  # only the first match

Note: the Chinese string literals below (发布时间 / 让球胜平负固定奖金 / 前七天 ...)
are matched against the live Chinese lottery page and must stay in Chinese.
"""

import sys, csv, os, re, time, random
from playwright.sync_api import sync_playwright

OUT = "data/cslc_history.csv"
BASE_URL = "https://www.sporttery.cn/zqlszl/?showType=1&uniformLeagueId=2308&seasonId=14110"
os.makedirs("data", exist_ok=True)

CN_ALIAS = {
    "葡萄牙": "Portugal", "乌兹别克": "Uzbekistan", "英格兰": "England",
    "加纳": "Ghana", "巴拿马": "Panama", "克罗地亚": "Croatia",
    "哥伦比亚": "Colombia", "刚果金": "DR Congo", "瑞士": "Switzerland",
    "加拿大": "Canada", "波黑": "Bosnia and Herzegovina", "卡塔尔": "Qatar",
    "苏格兰": "Scotland", "巴西": "Brazil", "摩洛哥": "Morocco",
    "海地": "Haiti", "南非": "South Africa", "韩国": "South Korea",
    "厄瓜多尔": "Ecuador", "德国": "Germany", "突尼斯": "Tunisia",
    "荷兰": "Netherlands", "日本": "Japan", "瑞典": "Sweden",
    "巴拉圭": "Paraguay", "土耳其": "Turkey", "美国": "United States",
    "澳大利亚": "Australia", "墨西哥": "Mexico", "伊朗": "Iran",
    "新西兰": "New Zealand", "比利时": "Belgium", "埃及": "Egypt",
    "法国": "France", "塞内加尔": "Senegal", "伊拉克": "Iraq",
    "挪威": "Norway", "阿根廷": "Argentina", "阿尔及利": "Algeria",
    "阿尔及利亚": "Algeria", "奥地利": "Austria", "约旦": "Jordan",
    "乌拉圭": "Uruguay", "沙特": "Saudi Arabia", "西班牙": "Spain",
    "佛得角": "Cape Verde", "捷克": "Czech Republic", "库拉索": "Curaçao",
    "科特迪瓦": "Ivory Coast", "乌兹别克斯坦": "Uzbekistan",
}

def cn(name):
    return CN_ALIAS.get(name.strip(), name.strip())

def split_odds(s):
    return re.findall(r'[1-9]\d*\.\d{2}', s)

# ── parsers ─────────────────────────────────────────────────

def parse_odds_table(lines, start_idx, stop_on_hspf=False):
    STOP = ['比分固定奖金', '总进球', '半全场', '注：固定奖金']
    if stop_on_hspf:
        STOP.append('让球胜平负固定奖金')
    results = []
    i = start_idx
    while i < len(lines):
        line = lines[i]
        if any(kw in line for kw in STOP):
            break
        ts = re.search(r'(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})', line)
        if ts:
            nums = split_odds(line)
            # filter outliers: real odds are 1.01~15.00; larger values are fixed-payout amounts
            nums = [n for n in nums if 1.01 <= float(n) <= 15.0]
            if len(nums) >= 3:
                results.append((f"{ts.group(1)} {ts.group(2)}", nums[0], nums[1], nums[2]))
        i += 1
    return results, i

def _find_header(lines, start, end):
    """Find the line containing '发布时间' in [start, end); -1 if not found."""
    for j in range(start, min(end, len(lines))):
        if '发布时间' in lines[j]:
            return j
    return -1

def _find_handicap(lines, start, end):
    for j in range(start, min(end, len(lines))):
        hm = re.search(r'让球\s*[\n\t]*\s*([+-]?\d+)', '\n'.join(lines[j:j+3]))
        if hm:
            return int(hm.group(1))
        if re.match(r'^[+-]?\d+$', lines[j].strip()):
            return int(lines[j].strip())
    return 0

def parse_detail(body, debug=False):
    lines = [l.strip() for l in body.split('\n') if l.strip()]

    if debug:
        for i, l in enumerate(lines[:120]):
            print(f"  {i:3}: {l}")

    spf_rows, hspf_rows = [], (0, [])
    i = 0
    while i < len(lines):
        line = lines[i]

        if '胜平负固定奖金' in line and '让球' not in line and not spf_rows:
            # SPF header search window: up to "让球胜平负固定奖金", don't read into HSPF data
            hspf_start = next(
                (k for k in range(i + 1, min(i + 15, len(lines)))
                 if '让球胜平负固定奖金' in lines[k]),
                i + 15
            )
            hdr = _find_header(lines, i, hspf_start)
            if debug:
                print(f"  [SPF] block@{i}, hspf boundary@{hspf_start}, header@{hdr}")
            if hdr >= 0:
                rows, _ = parse_odds_table(lines, hdr + 1, stop_on_hspf=True)
                if debug:
                    print(f"  [SPF] parsed {len(rows)} rows")
                if rows:
                    spf_rows = rows

        elif '让球胜平负固定奖金' in line and not hspf_rows[1]:
            hc = _find_handicap(lines, i, i + 12)
            hdr = _find_header(lines, i, i + 15)
            if debug:
                print(f"  [HSPF] block@{i}, handicap={hc}, header@{hdr}")
            if hdr >= 0:
                rows, _ = parse_odds_table(lines, hdr + 1)
                if debug:
                    print(f"  [HSPF] parsed {len(rows)} rows")
                if rows:
                    hspf_rows = (hc, rows)

        i += 1

    return spf_rows, hspf_rows

# ── incremental storage ─────────────────────────────────────

COLS = ["matchDate","matchTime","homeTeam_cn","awayTeam_cn",
        "homeTeam","awayTeam","score","mid",
        "type","handicap","timestamp","H","D","A"]

def load_existing():
    if not os.path.exists(OUT):
        return set(), {}
    existing = {}
    with open(OUT, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            key = (r["mid"], r["type"], r["timestamp"])
            existing[key] = r
    mids = set(r["mid"] for r in existing.values())
    return mids, existing

def save_incremental(new_rows, existing):
    for r in new_rows:
        key = (str(r["mid"]), r["type"], r["timestamp"])
        existing[key] = {c: r.get(c, "") for c in COLS}

    # drop fixed-payout data: SPF rows with A>11 are payout amounts, not real odds
    all_rows = {k: v for k, v in existing.items()
                if not (v["type"] == "spf" and float(v["A"]) > 11)}
    removed = len(existing) - len(all_rows)
    if removed:
        print(f"  filtered fixed-payout rows: {removed}")

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_rows.values())
    matches = len(set((r["matchDate"], r["homeTeam"], r["awayTeam"]) for r in all_rows.values()))
    spf  = sum(1 for r in all_rows.values() if r["type"] == "spf")
    hspf = sum(1 for r in all_rows.values() if r["type"] == "hspf")
    print(f"\ndone: {matches} matches / SPF {spf} / HSPF {hspf} -> {OUT}")

# ── match list (auto-paging) ────────────────────────────────

def get_all_matches(page):
    collected = {}

    def scan(data):
        if isinstance(data, dict):
            if "gmMatchId" in data and "homeAbbCnName" in data:
                score = data.get("sectionsNo999", "") or data.get("score", "")
                sc = data.get("wbsjMatchSc", "") or data.get("matchStatus", "")
                if sc == "Played" or score:
                    mid = str(data["gmMatchId"])
                    if mid not in collected:
                        collected[mid] = {
                            "mid": mid,
                            "matchDate": data.get("matchDate", ""),
                            "matchTime": data.get("matchTime", ""),
                            "home_cn": data["homeAbbCnName"],
                            "away_cn": data.get("awayAbbCnName", ""),
                            "home": cn(data["homeAbbCnName"]),
                            "away": cn(data.get("awayAbbCnName", "")),
                            "score": score,
                        }
            else:
                for v in data.values():
                    if isinstance(v, (dict, list)):
                        scan(v)
        elif isinstance(data, list):
            for item in data:
                if isinstance(item, (dict, list)):
                    scan(item)

    def on_resp(r):
        if "json" in r.headers.get("content-type", ""):
            try:
                scan(r.json())
            except:
                pass

    page.on("response", on_resp)
    page.goto(BASE_URL, wait_until="networkidle", timeout=30000)
    page.wait_for_timeout(2000)

    prev_count = 0
    for _ in range(20):
        current_count = len(collected)
        if current_count == prev_count and _ > 0:
            break
        prev_count = current_count
        try:
            btn = page.query_selector("text=前七天") or page.query_selector("text=上一周")
            if btn:
                btn.click()
                page.wait_for_timeout(2000)
            else:
                break
        except:
            break

    print(f"found {len(collected)} finished matches")
    return list(collected.values())

# ── main ────────────────────────────────────────────────────

def fetch_all():
    debug = "--debug" in sys.argv
    fresh = "--fresh" in sys.argv

    existing_mids, existing_rows = load_existing()
    if fresh:
        existing_mids, existing_rows = set(), {}
        print("--fresh: wipe and re-scrape")
    elif existing_mids:
        print(f"have {len(existing_mids)} matches, incremental update...")

    new_rows = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"]
        )
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="zh-CN",
        )
        page = ctx.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        print("fetching match list (auto-paging)...")
        matches = get_all_matches(page)

        if debug:
            matches = matches[:1]

        todo = [m for m in matches if m["mid"] not in existing_mids]
        print(f"to fetch: {len(todo)} (skipping {len(matches)-len(todo)} existing)\n")

        for idx, m in enumerate(todo):
            url = f"https://www.sporttery.cn/jc/zqdz/?showType=3&mid={m['mid']}"
            print(f"[{idx+1}/{len(todo)}] {m['matchDate']} {m['home']} vs {m['away']}", end=" ... ")

            try:
                page.goto(url, wait_until="networkidle", timeout=20000)
                page.wait_for_timeout(1000)
                try:
                    page.click("text=固定奖金", timeout=2000)
                    page.wait_for_timeout(800)
                except:
                    pass

                body = page.inner_text("body")
                spf_rows, (hc, hspf_rows) = parse_detail(body, debug=debug)
                print(f"SPF={len(spf_rows)} HSPF={len(hspf_rows)}(hcap{hc:+d})")

                for ts, h, d, a in spf_rows:
                    new_rows.append({
                        "matchDate": m["matchDate"], "matchTime": m["matchTime"],
                        "homeTeam_cn": m["home_cn"], "awayTeam_cn": m["away_cn"],
                        "homeTeam": m["home"], "awayTeam": m["away"],
                        "score": m["score"], "mid": m["mid"],
                        "type": "spf", "handicap": 0,
                        "timestamp": ts, "H": h, "D": d, "A": a,
                    })
                for ts, h, d, a in hspf_rows:
                    new_rows.append({
                        "matchDate": m["matchDate"], "matchTime": m["matchTime"],
                        "homeTeam_cn": m["home_cn"], "awayTeam_cn": m["away_cn"],
                        "homeTeam": m["home"], "awayTeam": m["away"],
                        "score": m["score"], "mid": m["mid"],
                        "type": "hspf", "handicap": hc,
                        "timestamp": ts, "H": h, "D": d, "A": a,
                    })
            except Exception as e:
                print(f"error: {e}")

            if not debug:
                time.sleep(random.uniform(0.8, 1.5))

        browser.close()

    if new_rows:
        save_incremental(new_rows, existing_rows)
    else:
        print("no new data")

if __name__ == "__main__":
    fetch_all()
