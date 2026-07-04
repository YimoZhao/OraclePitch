"""
CSLC (China Sports Lottery) odds scraper
========================================
Fetches the currently-open World Cup win/draw/loss odds.

Usage:
  python oracle/io/fetch_cslc.py           # print odds
  python oracle/io/fetch_cslc.py --save    # save to data/cslc_odds.csv

Note: the Chinese string literals below (团队名 / 世界杯 / 周二 ...) are matched
against the live Chinese lottery page and must stay in Chinese.
"""

import sys, csv, json, os, re
from datetime import date
from playwright.sync_api import sync_playwright

OUT = "data/cslc_odds.csv"
os.makedirs("data", exist_ok=True)

URL = "https://www.sporttery.cn/jc/jsq/zqspf/"

# CSLC (Chinese) team name -> English canonical name
CSLC_ALIAS = {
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
    "挪威": "Norway", "阿根廷": "Argentina", "阿尔及利亚": "Algeria",
    "奥地利": "Austria", "约旦": "Jordan", "乌拉圭": "Uruguay",
    "沙特": "Saudi Arabia", "西班牙": "Spain", "佛得角": "Cape Verde",
    "捷克": "Czech Republic", "乌兹别克斯坦": "Uzbekistan",
}

def cn_to_en(name):
    name = name.strip()
    return CSLC_ALIAS.get(name, name)


def parse_body(body):
    """Parse World Cup odds from the page text."""
    results = []

    def split_odds(s):
        """Split '1.924.052.77' into ['1.92', '4.05', '2.77']."""
        return re.findall(r'[1-9]\d*\.\d{2}', s)

    lines = [l.strip() for l in body.split('\n') if l.strip()]

    i = 0
    while i < len(lines):
        line = lines[i]

        # match row, format: "045\t世界杯\t06-24"
        if '\t世界杯\t' in line:
            parts = line.split('\t')
            match_no = parts[0].strip()
            match_date = parts[2].strip() if len(parts) > 2 else ""

            # next line is time + teams: "01:00\t[K组3]葡萄牙VS乌兹别克[K组4]"
            teams_line = lines[i+1] if i+1 < len(lines) else ""
            if '\t' in teams_line:
                teams_part = teams_line.split('\t')[-1]
            else:
                teams_part = teams_line

            teams_clean = re.sub(r'\[.*?\]', '', teams_part).strip()
            if 'VS' not in teams_clean:
                i += 1
                continue

            home_cn, away_cn = teams_clean.split('VS', 1)
            home_cn = home_cn.strip()
            away_cn = away_cn.strip()
            home = cn_to_en(home_cn)
            away = cn_to_en(away_cn)

            # scan ahead for handicap value and odds rows
            h_odds = d_odds = a_odds = ""
            hh_odds = hd_odds = ha_odds = ""
            handicap_str = "0"
            handicap2_str = ""

            for j in range(i+2, min(i+12, len(lines))):
                l = lines[j]
                # handicap row: "0", "+1", "-2", ...
                if re.match(r'^[+-]?\d$', l):
                    if not h_odds:
                        handicap_str = l
                    else:
                        handicap2_str = l
                # odds row: "1.924.052.77" or "6.904.301.33"
                elif re.match(r'^[1-9]\d*\.\d{2}', l) and '------' not in l:
                    nums = split_odds(l)
                    if len(nums) >= 3:
                        if not h_odds:
                            h_odds, d_odds, a_odds = nums[0], nums[1], nums[2]
                        elif not hh_odds:
                            hh_odds, hd_odds, ha_odds = nums[0], nums[1], nums[2]
                # stop at the next match
                elif '\t世界杯\t' in l or '芬超' in l or '周二' in l or '周三' in l:
                    break

            if h_odds:
                try:
                    hc = int(handicap2_str) if handicap2_str else int(handicap_str)
                except:
                    hc = 0
                results.append({
                    "matchNo": match_no,
                    "matchDate": match_date,
                    "homeTeam_cn": home_cn,
                    "awayTeam_cn": away_cn,
                    "homeTeam": home,
                    "awayTeam": away,
                    "H": h_odds, "D": d_odds, "A": a_odds,
                    "handicap": hc,
                    "HH": hh_odds, "HD": hd_odds, "HA": ha_odds,
                })

        i += 1

    return results


def fetch():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36",
            locale="zh-CN",
        )
        page = ctx.new_page()
        print(f"Opening {URL} ...")
        page.goto(URL, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2000)
        body = page.inner_text("body")
        browser.close()

    results = parse_body(body)
    return results


def save(results):
    cols = ["matchNo","matchDate","homeTeam_cn","awayTeam_cn",
            "homeTeam","awayTeam","H","D","A","handicap","HH","HD","HA"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(results)
    print(f"Saved {len(results)} matches -> {OUT}")


if __name__ == "__main__":
    save_flag = "--save" in sys.argv
    print(f"CSLC odds fetch ({date.today()})\n")

    results = fetch()

    if not results:
        print("No data parsed; check the page structure")
    else:
        # World Cup only
        wc = [r for r in results if r["H"]]
        print(f"Found {len(wc)} World Cup matches:\n")
        print(f'{"No":>4} {"Home":<14} {"Away":<14} {"W":>6} {"D":>6} {"L":>6}  {"Hcap":>4} {"HW":>6} {"HD":>6} {"HL":>6}')
        print("-" * 84)
        for r in wc:
            print(f'{r["matchNo"]:>4} {r["homeTeam"]:<14} {r["awayTeam"]:<14} '
                  f'{r["H"]:>6} {r["D"]:>6} {r["A"]:>6}  '
                  f'{r["handicap"]:>+4} {r["HH"]:>6} {r["HD"]:>6} {r["HA"]:>6}')

        if save_flag:
            save(results)
        else:
            print(f"\nAdd --save to write {OUT}")
