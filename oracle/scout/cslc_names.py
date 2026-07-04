"""
cslc_names.py — CSLC (Chinese lottery) team-name map, shared by the CSLC scrapers.
Single source of truth for fetch_cslc.py and fetch_cslc_history.py.
"""

# CSLC (abbreviated Chinese) team name -> English canonical name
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
    "挪威": "Norway", "阿根廷": "Argentina", "阿尔及利": "Algeria",
    "阿尔及利亚": "Algeria", "奥地利": "Austria", "约旦": "Jordan",
    "乌拉圭": "Uruguay", "沙特": "Saudi Arabia", "西班牙": "Spain",
    "佛得角": "Cape Verde", "捷克": "Czech Republic", "库拉索": "Curaçao",
    "科特迪瓦": "Ivory Coast", "乌兹别克斯坦": "Uzbekistan",
}


def cslc_to_en(name: str) -> str:
    """CSLC (Chinese) team name -> English canonical."""
    return CSLC_ALIAS.get(name.strip(), name.strip())
