"""
体彩竞彩赔率抓取脚本
=====================
抓取当前开售的世界杯胜平负赔率。

用法:
  python fetch_cslc.py           # 打印赔率
  python fetch_cslc.py --save    # 保存到 data/cslc_odds.csv
"""

import sys, csv, json, os, re
from datetime import date
from playwright.sync_api import sync_playwright

OUT = "data/cslc_odds.csv"
os.makedirs("data", exist_ok=True)

URL = "https://www.sporttery.cn/jc/jsq/zqspf/"

# 体彩球队名 → 英文标准名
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
    """从页面文字解析世界杯赔率"""
    results = []

    def split_odds(s):
        """把 '1.924.052.77' 拆成 ['1.92', '4.05', '2.77']"""
        return re.findall(r'[1-9]\d*\.\d{2}', s)

    lines = [l.strip() for l in body.split('\n') if l.strip()]

    i = 0
    while i < len(lines):
        line = lines[i]

        # 找比赛行: "045\t世界杯\t06-24" 格式
        if '\t世界杯\t' in line:
            parts = line.split('\t')
            match_no = parts[0].strip()
            match_date = parts[2].strip() if len(parts) > 2 else ""

            # 下一行是时间+球队: "01:00\t[K组3]葡萄牙VS乌兹别克[K组4]"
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

            # 往后找让球值和赔率行
            h_odds = d_odds = a_odds = ""
            hh_odds = hd_odds = ha_odds = ""
            handicap_str = "0"
            handicap2_str = ""

            for j in range(i+2, min(i+12, len(lines))):
                l = lines[j]
                # 让球值行: "0", "+1", "-2" 等
                if re.match(r'^[+-]?\d$', l):
                    if not h_odds:
                        handicap_str = l
                    else:
                        handicap2_str = l
                # 赔率行: "1.924.052.77" 或 "6.904.301.33"
                elif re.match(r'^[1-9]\d*\.\d{2}', l) and '------' not in l:
                    nums = split_odds(l)
                    if len(nums) >= 3:
                        if not h_odds:
                            h_odds, d_odds, a_odds = nums[0], nums[1], nums[2]
                        elif not hh_odds:
                            hh_odds, hd_odds, ha_odds = nums[0], nums[1], nums[2]
                # 遇到下一场比赛停止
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
        print(f"打开 {URL} ...")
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
    print(f"已保存 {len(results)} 场 → {OUT}")


if __name__ == "__main__":
    save_flag = "--save" in sys.argv
    print(f"体彩竞彩赔率抓取 ({date.today()})\n")

    results = fetch()

    if not results:
        print("未解析到数据, 请检查页面结构")
    else:
        # 只显示世界杯
        wc = [r for r in results if r["H"]]
        print(f"找到 {len(wc)} 场世界杯比赛:\n")
        print(f'{"编号":>4} {"主队":<12} {"客队":<12} {"胜":>6} {"平":>6} {"负":>6}  {"让球":>4} {"让胜":>6} {"让平":>6} {"让负":>6}')
        print("-" * 80)
        for r in wc:
            print(f'{r["matchNo"]:>4} {r["homeTeam_cn"]:<12} {r["awayTeam_cn"]:<12} '
                  f'{r["H"]:>6} {r["D"]:>6} {r["A"]:>6}  '
                  f'{r["handicap"]:>+4} {r["HH"]:>6} {r["HD"]:>6} {r["HA"]:>6}')

        if save_flag:
            save(results)
        else:
            print(f"\n加 --save 参数保存到 {OUT}")