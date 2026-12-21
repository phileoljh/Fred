import os
from dotenv import load_dotenv

# ==========================================
# CONFIGURATION & CONSTANTS
# ==========================================
load_dotenv()
FRED_API_KEY = os.getenv('FRED_API_KEY')
DB_PATH = 'fred_data.db'
HTML_PATH = 'index.html'
AI_HTML_PATH = 'ai_view.html'
COMBINED_HTML_PATH = 'combined.html'

# 【 FRED API 單位 (Units) 定義字典 】
# lin : Levels (原始絕對數值，如總結餘、點數，或直接表示利率如 5.25%)
# chg : Change (絕對變動量，如非農就業本月較上月增減的人數)
# pch : Percent Change (單純百分比變動，通常指 MoM 月增率或 QoQ 季增率)
# pc1 : Percent Change from Year Ago (較去年同期的百分比變動，即 YoY 年增率)
# pca : Percent Change at Annual Rate (年化百分比變動，即 SAAR 季增年率或月增年率)
# Update INDICATORS to include Chinese names and chart config
INDICATORS = [
    # 榮景期指標 (Priority)
    {"id": "ICSA", "name": "初領失業金人數 (Initial Claims)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "lin", "format": "{value}K", "points": 14, "true_freq": "weekly", "scale": 1000, "decimals": 1},
    {"id": "PCEC96", "name": "實質個人消費支出 (Real PCE)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "UMCSENT", "name": "密西根大學消費者信心指數 (U.S. Consumer Sentiment)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "lin", "format": "{value} pts", "points": 12, "true_freq": "monthly"},
    {"id": "BUSINV", "name": "商業庫存 (Business Inventories)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "FPI", "name": "固定私人投資 (Fixed Private Investment)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    {"id": "SLCEC1", "name": "州和地方政府消費支出 (State & Local Gov Consumption)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    {"id": "DRCCLACBS", "name": "信用卡違約率 (Delinquency Rate: Credit Card Loans)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "lin", "format": "{value}%", "points": 4, "true_freq": "quarterly"},
    {"id": "DRBLACBS", "name": "商業貸款違約率 (Delinquency Rate: Business Loans)", "freq": "Priority", "category": "榮景期指標 (Priority)", "units": "lin", "format": "{value}%", "points": 4, "true_freq": "quarterly"},

    # 衰退期指標 (Recession)
    {"id": "PCEC96", "name": "實質個人消費支出 (Real PCE)", "freq": "Recession", "category": "衰退期指標 (Recession)", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "RSXFS", "name": "零售銷售 (Retail Sales)", "freq": "Recession", "category": "衰退期指標 (Recession)", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "FPI", "name": "固定私人投資 (Fixed Private Investment)", "freq": "Recession", "category": "衰退期指標 (Recession)", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    
    # 復甦期指標 (Recovery)
    {"id": "ICSA", "name": "初領失業金人數 (Initial Claims)", "freq": "Recovery", "category": "復甦期指標 (Recovery)", "units": "lin", "format": "{value}K", "points": 14, "true_freq": "weekly", "scale": 1000, "decimals": 1},
    {"id": "PCEDGC96", "name": "實質耐久財消費支出 (Real PCE: Durable Goods)", "freq": "Recovery", "category": "復甦期指標 (Recovery)", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "RSXFS", "name": "零售銷售 (Retail Sales)", "freq": "Recovery", "category": "復甦期指標 (Recovery)", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "NEWORDER", "name": "核心資本財訂單 (Nondefense Capital Goods Orders Excl. Aircraft)", "freq": "Recovery", "category": "復甦期指標 (Recovery)", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "IMPGS", "name": "商品與服務進口 (Imports of Goods & Services)", "freq": "Recovery", "category": "復甦期指標 (Recovery)", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},

    # Daily (1 Month = ~22-30 points)
    {"id": "T10Y3M", "name": "10年期減3個月期公債利差 (10Y-3M Spread)", "freq": "Daily", "category": "Rates & Spreads", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "T10Y2Y", "name": "10年期減2年期公債利差 (10Y-2Y Spread)", "freq": "Daily", "category": "Rates & Spreads", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "SRFTSYD", "name": "常設回購操作利率 (Standing Repo Facility Rate)", "freq": "Daily", "category": "Rates & Spreads", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily", "decimals": 2},
    {"id": "IORB", "name": "準備金餘額利率 (IORB)", "freq": "Daily", "category": "Rates & Spreads", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "SOFR", "name": "擔保隔夜融資利率 (SOFR)", "freq": "Daily", "category": "Rates & Spreads", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "BAMLC0A4CBBB", "name": "美國 BBB 級企業債選擇權調整利差 (US BBB Corporate OAS)", "freq": "Daily", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "BAMLH0A0HYM2", "name": "美國高收益債券利差 (US High Yield OAS)", "freq": "Daily", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "BAMLH0A3HYC", "name": "CCC級及以下高收益債券利差 (CCC High Yield OAS)", "freq": "Daily", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "T10YIE", "name": "10年期平準通膨率 (10-Year Breakeven Inflation Rate)", "freq": "Daily", "category": "Monetary & Inflation", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily"},
    {"id": "VIXCLS", "name": "VIX恐慌指數 (CBOE Volatility Index)", "freq": "Daily", "category": "Consumption & Sentiment", "units": "lin", "format": "{value} pts", "points": 30, "true_freq": "daily"},
    
    # Weekly (3 Months = ~13-14 points)
    {"id": "WEI", "name": "每週經濟指數 (Weekly Economic Index, WEI)", "freq": "Weekly", "category": "Production & Manufacturing", "units": "lin", "format": "{value}%", "points": 14, "true_freq": "weekly", "decimals": 2},
    {"id": "ICSA", "name": "初領失業金人數 (Initial Claims)", "freq": "Weekly", "category": "Labor Market", "units": "lin", "format": "{value}K", "points": 14, "true_freq": "weekly", "scale": 1000, "decimals": 1},
    
    # Monthly (1 Year = 12 points)
    {"id": "PAYEMS", "name": "非農就業人數 (Nonfarm Payrolls)", "freq": "Monthly", "category": "Labor Market", "units": "chg", "format": "{value}K MoM", "points": 12, "true_freq": "monthly", "decimals": 1},
    {"id": "UNRATE", "name": "失業率 (Unemployment Rate)", "freq": "Monthly", "category": "Labor Market", "units": "lin", "format": "{value}%", "points": 12, "true_freq": "monthly"},
    {"id": "ADPMNUSNERSA", "name": "ADP小非農就業人數 (ADP Employment)", "freq": "Monthly", "category": "Labor Market", "units": "chg", "format": "{value}K MoM", "points": 12, "true_freq": "monthly", "scale": 1000, "decimals": 1},
    {"id": "UEMPLT5", "name": "短期失業人數 (Unemployed <5 Weeks)", "freq": "Monthly", "category": "Labor Market", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "JTSJOL", "name": "JOLTS 職缺數 (Job Openings)", "freq": "Monthly", "category": "Labor Market", "units": "lin", "format": "{value}M", "points": 12, "true_freq": "monthly", "scale": 1000, "decimals": 2},
    {"id": "CIVPART", "name": "勞動參與率 (Labor Force Participation Rate)", "freq": "Monthly", "category": "Labor Market", "units": "lin", "format": "{value}%", "points": 12, "true_freq": "monthly"},
    {"id": "SAHMREALTIME", "name": "薩姆規則衰退指標 (Sahm Rule Indicator)", "freq": "Monthly", "category": "Labor Market", "units": "lin", "format": "{value} pts", "points": 12, "true_freq": "monthly"},
    {"id": "UMCSENT", "name": "密西根大學消費者信心指數 (U.S. Consumer Sentiment)", "freq": "Monthly", "category": "Consumption & Sentiment", "units": "lin", "format": "{value} pts", "points": 12, "true_freq": "monthly"},
    {"id": "RSXFS", "name": "零售銷售 (Retail Sales)", "freq": "Monthly", "category": "Consumption & Sentiment", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "DSPIC96", "name": "實質可支配個人所得 (Real Disposable Personal Income)", "freq": "Monthly", "category": "Consumption & Sentiment", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "PCEC96", "name": "實質個人消費支出 (Real PCE)", "freq": "Monthly", "category": "Consumption & Sentiment", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "PCEDGC96", "name": "實質耐久財消費支出 (Real PCE: Durable Goods)", "freq": "Monthly", "category": "Consumption & Sentiment", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "NEWORDER", "name": "核心資本財訂單 (Nondefense Capital Goods Orders Excl. Aircraft)", "freq": "Monthly", "category": "Production & Manufacturing", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "INDPRO", "name": "工業生產指數 (Industrial Production)", "freq": "Monthly", "category": "Production & Manufacturing", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "BUSINV", "name": "商業庫存 (Business Inventories)", "freq": "Monthly", "category": "Production & Manufacturing", "units": "pc1", "format": "{value}% YoY", "points": 12, "true_freq": "monthly"},
    {"id": "ISRATIO", "name": "存銷比 (Inventory to Sales Ratio)", "freq": "Monthly", "category": "Production & Manufacturing", "units": "lin", "format": "{value}", "points": 12, "true_freq": "monthly"},
    # CUSR0000SASL2RS：超級核心 CPI（剔除住房租金之服務業 CPI，經季調 SA），採月增率 MoM%（pch）。
    # 置於月頻 Monetary & Inflation 首位，讓卡片於畫面上緊接日頻 T10YIE 之後，便於對照市場通膨預期與服務業實質通膨。
    {"id": "CUSR0000SASL2RS", "name": "超級核心 CPI (Supercore CPI)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly", "decimals": 2},
    {"id": "REAINTRATREARAT1MO", "name": "1個月期實質利率 (1-Month Real Interest Rate)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "lin", "format": "{value}%", "points": 12, "true_freq": "monthly"},
    # PALLFNFINDEXM：IMF 主要大宗商品價格指數月頻版本，顯示原始指數絕對水準（2016=100 基期）。
    # 月報頻率，設定回溯顯示 18 筆（18 個月）以利對比圖 X 軸對齊，作為通膨上游傳導壓力的觀察參考指標，不計入評分模型。
    {"id": "PALLFNFINDEXM", "name": "IMF 全球大宗商品價格指數 (Global Commodity Price Index)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "lin", "format": "{value} pts", "points": 18, "true_freq": "monthly", "decimals": 2},
    {"id": "CPIAUCSL", "name": "消費者物價指數 (CPI)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "PCEPILFE", "name": "核心個人消費支出物價指數 (Core PCE Price Index)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "PPIACO", "name": "生產者物價指數 (PPI)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "PPIFES", "name": "核心生產者物價指數 (Core PPI)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "CES0500000003", "name": "平均每小時薪資 (Average Hourly Earnings)", "freq": "Monthly", "category": "Labor Market", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly"},
    {"id": "RTWEXBGS", "name": "實質廣義美元指數 (Real Broad Dollar Index)", "freq": "Monthly", "category": "Monetary & Inflation", "units": "lin", "format": "{value} pts", "points": 12, "true_freq": "monthly"},
    {"id": "PERMIT", "name": "營建許可 (Building Permits)", "freq": "Monthly", "category": "GDP Output", "units": "lin", "format": "{value}M", "points": 12, "true_freq": "monthly", "scale": 1000, "decimals": 3},
    {"id": "HOUST", "name": "新屋開工 (Housing Starts)", "freq": "Monthly", "category": "GDP Output", "units": "lin", "format": "{value}M", "points": 12, "true_freq": "monthly", "scale": 1000, "decimals": 3},
    {"id": "EXHOSLUSM495S", "name": "成屋銷售 (Existing Home Sales)", "freq": "Monthly", "category": "GDP Output", "units": "lin", "format": "{value}M", "points": 12, "true_freq": "monthly", "scale": 1000000, "decimals": 3},
    
    # Quarterly (1 Year = 4 points)
    {"id": "GDPC1", "name": "實質國內生產毛額 (Real GDP)", "freq": "Quarterly", "category": "GDP Output", "units": "pca", "format": "{value}% SAAR", "points": 4, "true_freq": "quarterly"},
    {"id": "FPI", "name": "固定私人投資 (Fixed Private Investment)", "freq": "Quarterly", "category": "GDP Output", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    {"id": "PRFI", "name": "私人住宅固定投資 (Private Residential Fixed Investment)", "freq": "Quarterly", "category": "GDP Output", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    {"id": "SLCEC1", "name": "州和地方政府消費支出 (State & Local Gov Consumption)", "freq": "Quarterly", "category": "GDP Output", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},
    {"id": "DRBLACBS", "name": "商業貸款違約率 (Delinquency Rate: Business Loans)", "freq": "Quarterly", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 4, "true_freq": "quarterly"},
    {"id": "DRCCLACBS", "name": "信用卡違約率 (Delinquency Rate: Credit Card Loans)", "freq": "Quarterly", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 4, "true_freq": "quarterly"},
    # DGS3：美國 3 年期公債殖利率（日頻），置於 Credit Risk 區塊最末格作為三大利差之無風險利率基礎，同時維持首排三大利差完整並列。
    {"id": "DGS3", "name": "3年期美債殖利率 (3-Year Treasury Yield)", "freq": "Daily", "category": "Credit Risk", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily", "decimals": 2},
    {"id": "IMPGS", "name": "商品與服務進口 (Imports of Goods & Services)", "freq": "Quarterly", "category": "GDP Output", "units": "pc1", "format": "{value}% YoY", "points": 4, "true_freq": "quarterly"},

    # Liquidity & Money Supply
    # 按照更新時效特性由快到慢排列：日頻 (Daily) ➔ 週頻 (Weekly) ➔ 月頻 (Monthly) ➔ 季頻 (Quarterly)
    
    # 【日頻 Daily】
    {"id": "RRPONTSYD", "name": "隔夜逆回購 (Reverse Repo)", "freq": "Daily", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}B", "points": 30, "true_freq": "daily", "scale": 1, "decimals": 2},
    
    # 【週頻 Weekly】
    {"id": "WALCL", "name": "聯準會總資產 (Fed Balance Sheet)", "freq": "Weekly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}T", "points": 14, "true_freq": "weekly", "scale": 1000000, "decimals": 2},
    {"id": "WTREGEN", "name": "財政部一般帳戶 (TGA Balance)", "freq": "Weekly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}B", "points": 14, "true_freq": "weekly", "scale": 1000, "decimals": 2},
    # WRBWFRBL：商業銀行在聯準會準備金存款 (Reserve Balances with Federal Reserve Banks: Wednesday Level)。
    # 原始單位為百萬美元 (Millions of Dollars)，設定 scale 1,000,000 轉為兆美元 (Trillions)，format 設為 "{value}T"，小數點兩位。
    {"id": "WRBWFRBL", "name": "銀行準備金餘額 (Reserve Balances)", "freq": "Weekly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}T", "points": 14, "true_freq": "weekly", "scale": 1000000, "decimals": 2},
    
    # 【月頻 Monthly】
    {"id": "M2SL", "name": "M2 貨幣供給量 (M2 Money Supply)", "freq": "Monthly", "category": "Liquidity & Money Supply", "units": "pch", "format": "{value}% MoM", "points": 12, "true_freq": "monthly", "decimals": 2},
    
    # 【季頻 Quarterly】
    # GFDEBTN：美國聯邦政府的總公共債務 (Federal Debt: Total Public Debt)。
    # 由於 FRED 的原始數值單位為「百萬美元 (Millions of Dollars)」，
    # 我們設定 scale 為 1,000,000 以將數值轉換成「兆美元 (Trillions)」，
    # format 設為 "{value}T"，並保留兩位小數。
    # 該指標的發布頻率為季報 (Quarterly)，在此設定回溯顯示點數為 4 季。
    {"id": "GFDEBTN", "name": "聯邦債務：總公共債務 (Federal Debt: Total Public Debt)", "freq": "Quarterly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}T", "points": 4, "true_freq": "quarterly", "scale": 1000000, "decimals": 2},
    {"id": "A091RC1Q027SBEA", "name": "聯邦利息支出 (Federal Interest Payments)", "freq": "Quarterly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}T", "points": 24, "true_freq": "quarterly", "scale": 1000, "decimals": 2},
    {"id": "FGRECPT", "name": "聯邦財政收入 (Federal Government Current Receipts)", "freq": "Quarterly", "category": "Liquidity & Money Supply", "units": "lin", "format": "{value}T", "points": 24, "true_freq": "quarterly", "scale": 1000, "decimals": 2},
    
    # Benchmarks (No Score - 歸類於 Market Benchmark，不在 index.html 顯示卡片，僅供大盤總覽與 combined.html 對照使用)
    {"id": "SP500", "name": "S&P 500 指數 (SP500)", "freq": "Daily", "category": "Market Benchmark", "units": "lin", "format": "{value}", "points": 30, "true_freq": "daily", "decimals": 2},
    # NASDAQ100：那斯達克 100 指數（對應 QQQ），與 SP500、DJIA、NASDAQNQUSS 組成美股四大指數走勢對比圖。
    {"id": "NASDAQ100", "name": "那斯達克 100 指數 (NASDAQ100)", "freq": "Daily", "category": "Market Benchmark", "units": "lin", "format": "{value}", "points": 30, "true_freq": "daily", "decimals": 2},
    # DJIA：道瓊工業平均指數（對應 DIA），與 SP500、NASDAQ100、NASDAQNQUSS 組成美股四大指數走勢對比圖。
    {"id": "DJIA", "name": "道瓊工業指數 (DJIA)", "freq": "Daily", "category": "Market Benchmark", "units": "lin", "format": "{value}", "points": 30, "true_freq": "daily", "decimals": 2},
    # NASDAQNQUSS：Nasdaq 美國小型股指數（作為 Russell 2000 / IWM 之 FRED 官方替代指標），與 SP500、NASDAQ100、DJIA 組成美股四大指數走勢對比圖。
    {"id": "NASDAQNQUSS", "name": "美國小型股指數 (NASDAQ US Small Cap, IWM替代)", "freq": "Daily", "category": "Market Benchmark", "units": "lin", "format": "{value}", "points": 30, "true_freq": "daily", "decimals": 2},
    # BAMLH0A3HYCEY：ICE BofA 美國 CCC 級及以下高收益債有效殖利率 (Effective Yield)，比對信用壓力與股債見頂背離。
    {"id": "BAMLH0A3HYCEY", "name": "CCC級高收益債有效殖利率 (CCC High Yield Effective Yield)", "freq": "Daily", "category": "Market Benchmark", "units": "lin", "format": "{value}%", "points": 30, "true_freq": "daily", "decimals": 2},
]

# ==========================================
# CHART GROUPS (Multi-series Comparative Analysis)
# ==========================================
CHART_GROUPS = [
    {"name": "實質收入與支出 (Real Income vs. PCE)", "members": ["DSPIC96", "PCEC96"]},
    {"name": "就業市場動能 (Labor Market Dynamics)", "members": ["PAYEMS", "ADPMNUSNERSA"]},
    {"name": "信用利差對比 (Credit Spreads Comparison)", "members": ["BAMLC0A4CBBB", "BAMLH0A0HYM2", "BAMLH0A3HYC"]},
    {"name": "違約風險對比 (Delinquency Rates)", "members": ["DRCCLACBS", "DRBLACBS"]},
    {"name": "通膨指標對比 (Inflation: CPI vs. PPI)", "members": ["CPIAUCSL", "PPIACO"]},
    {"name": "核心通膨對比 (Core Inflation: PCE vs. PPI)", "members": ["PCEPILFE", "PPIFES"]},
    {"name": "殖利率曲線對比 (Yield Curve Comparison)", "members": ["T10Y2Y", "T10Y3M"]},
    {"name": "貨幣市場利率走廊對比 (Money Market Rate Corridor)", "members": ["SRFTSYD", "SOFR", "IORB"]},
    # {"name": "生產流水線動能 (Manufacturing Pipeline)", "members": ["NEWORDER", "INDPRO", "BUSINV"]},
    {"name": "房地產熱度對比 (Housing Market Activity)", "members": ["PERMIT","HOUST", "EXHOSLUSM495S"]},
    {"name": "聯邦利息支出佔收入比 (Federal Interest to Receipts Ratio)", "members": ["FED_INTEREST_TO_RECEIPTS_RATIO"]},
    # 觀察實質利率（貨幣緊縮程度）與全球大宗商品 YoY% 之間的相關性（兩者皆以 % 呈現）：實質利率上升通常壓制商品需求，反之亦然。
    {"name": "實質利率與大宗商品指數對比 (Real Rate vs. Commodity Index)", "members": ["REAINTRATREARAT1MO", "PALLFNFINDEXM"]},
]

# ==========================================
# SCORE TIERS (Graduated Multipliers)
# ==========================================
# 定義變動幅度的判定門檻與對應的得分乘數 (Multiplier)。
# 分為兩種判定機制以過濾雜訊：
# 1. 「總量型指標」(如資產規模、總人數)：採用 limit_pct (百分比變動)，因為總量龐大。
# 2. 「比率/利差/變動率型指標」(如各類利率、MoM%變動)：採用 limit_abs (絕對數值差值)。
#    這是因為這類指標基準值常趨近於 0，若使用百分比會引發「數學發散」
#    (例如利差 0.01% 變為 0.02%，差距 1 bps 但百分比高達 100%)，因此直接評估絕對差距。

# 專為高頻指標設計 (日報/週報)
FAST_SCORE_TIERS = [
    {"limit_pct": 0.00, "limit_abs": 0.00, "multiplier": 0.0, "label": "平穩 (Stable)"},
    {"limit_pct": 0.05, "limit_abs": 0.02, "multiplier": 0.2, "label": "微弱 (Weak)"},      # 利差變動 2 bps (0.02%)
    {"limit_pct": 0.20, "limit_abs": 0.05, "multiplier": 0.6, "label": "溫和 (Moderate)"},  # 利差變動 5 bps (0.05%)
    {"limit_pct": 0.50, "limit_abs": 0.10, "multiplier": 1.0, "label": "顯著 (Significant)"}# 利差變動 10 bps (0.10%)
]

# 專為宏觀指標設計 (月報/季報) - 門檻較寬，確保趨勢明朗才給滿分
MACRO_SCORE_TIERS = [
    {"limit_pct": 0.00, "limit_abs": 0.00, "multiplier": 0.0, "label": "平穩 (Stable)"},
    {"limit_pct": 0.20, "limit_abs": 0.10, "multiplier": 0.3, "label": "微弱 (Weak)"},      # 絕對變動 0.1% 或是 10 bps
    {"limit_pct": 0.50, "limit_abs": 0.25, "multiplier": 0.7, "label": "溫和 (Moderate)"},  # 絕對變動 0.25%
    {"limit_pct": 1.00, "limit_abs": 0.50, "multiplier": 1.0, "label": "顯著 (Significant)"}# 絕對變動 0.50% 以上
]

# ==========================================
# MACRO SCORE MODEL (Two-Tier Weighting System)
# ==========================================
# Defines the multi-tiered scoring system for building the Composite Index.
MACRO_SCORE_MODEL = {
    "Liquidity_and_Credit": {
        "name": "流動性與信用風險",
        "weight": 0.30,
        "indicators": {
            "NET_LIQUIDITY": {"polarity": "positive", "sub_weight": 0.4},  # 市場淨流動性 (合成指標)
            "WALCL": {"polarity": "positive", "sub_weight": 0.0},         # 已併入淨流動性
            "WTREGEN": {"polarity": "negative", "sub_weight": 0.0},       # 已併入淨流動性
            "RRPONTSYD": {"polarity": "negative", "sub_weight": 0.0},     # 已併入淨流動性
            "WRBWFRBL": {"polarity": "positive", "sub_weight": 0.0},      # 銀行準備金餘額 (備查不重複計分)
            "M2SL": {"polarity": "positive", "sub_weight": 0.4},          # M2貨幣供給
            "DRCCLACBS": {"polarity": "negative", "sub_weight": 0.1},     # 信用卡違約率
            "DRBLACBS": {"polarity": "negative", "sub_weight": 0.1},      # 商業貸款違約率
        }
    },
    "Inflation_and_Rates": {
        "name": "通膨與利率",
        "weight": 0.25,
        "indicators": {
            "PCEPILFE": {"polarity": "negative", "sub_weight": 0.5},      # 核心PCE (Fed最青睞)
            "CPIAUCSL": {"polarity": "negative", "sub_weight": 0.3},      # CPI (市場情緒最快)
            "PPIFES": {"polarity": "negative", "sub_weight": 0.2},        # 核心PPI (保留核心剔除雜訊)
            "CUSR0000SASL2RS": {"polarity": "negative", "sub_weight": 0.0}, # 超級核心 CPI MoM% (剔除房租滯後雜訊, 留查不計分)
            "PPIACO": {"polarity": "negative", "sub_weight": 0.0},        # PPI (留查不計分)
            "REAINTRATREARAT1MO": {"polarity": "negative", "sub_weight": 0.0},      # 1個月期實質利率 (屬落後結果結果, 留查不計分)
            "RTWEXBGS": {"polarity": "negative", "sub_weight": 0.0},      # 廣義美元指數 (留查不計分)
            "PALLFNFINDEXM": {"polarity": "negative", "sub_weight": 0.0}, # IMF全球大宗商品指數YoY% (上游通膨壓力觀察, 留查不計分)
        }
    },
    "Labor_Market": {
        "name": "勞動力市場",
        "weight": 0.25,
        "indicators": {
            "ICSA": {"polarity": "negative", "sub_weight": 0.4},          # 初領失業金
            "PAYEMS": {"polarity": "positive", "sub_weight": 0.3},        # 非農就業
            "UNRATE": {"polarity": "negative", "sub_weight": 0.2},        # 失業率
            "SAHMREALTIME": {"polarity": "negative", "sub_weight": 0.1},  # 薩姆規則
            "CES0500000003": {"polarity": "negative", "sub_weight": 0.0}, # 平均時薪 (留查不計分)
            "ADPMNUSNERSA": {"polarity": "positive", "sub_weight": 0.0},  # ADP就業 (留查不計分)
            "JTSJOL": {"polarity": "positive", "sub_weight": 0.0},        # JOLTS職缺 (留查不計分)
            "CIVPART": {"polarity": "positive", "sub_weight": 0.0},       # 勞動參與率 (留查不計分)
            "UEMPLT5": {"polarity": "negative", "sub_weight": 0.0},       # 短期失業 (留查不計分)
        }
    },
    "GDP_and_Consumption": {
        "name": "經濟產出與消費",
        "weight": 0.20,
        "indicators": {
            "RSXFS": {"polarity": "positive", "sub_weight": 0.4},         # 零售銷售
            "GDPC1": {"polarity": "positive", "sub_weight": 0.2},         # 實質GDP
            "PCEC96": {"polarity": "positive", "sub_weight": 0.2},        # 實質PCE
            "INDPRO": {"polarity": "positive", "sub_weight": 0.1},        # 工業生產
            "NEWORDER": {"polarity": "positive", "sub_weight": 0.1},      # 核心資本財訂單
            "WEI": {"polarity": "positive", "sub_weight": 0.0},           # 每週經濟指數 (高頻領先動能, 留查不計分)
            "DSPIC96": {"polarity": "positive", "sub_weight": 0.0},       # 實質可支配所得 (留查不計分)
            "PCEDGC96": {"polarity": "positive", "sub_weight": 0.0},      # 耐久財消費 (留查不計分)
            "UMCSENT": {"polarity": "positive", "sub_weight": 0.0},       # 消費者信心 (留查不計分)
            "BUSINV": {"polarity": "neutral", "sub_weight": 0.0},         # 商業庫存 (留查不計分)
            "ISRATIO": {"polarity": "neutral", "sub_weight": 0.0},        # 存銷比 (留查不計分)
            "PERMIT": {"polarity": "positive", "sub_weight": 0.0},        # 營建許可 (留查不計分)
            "HOUST": {"polarity": "positive", "sub_weight": 0.0},         # 新屋開工 (留查不計分)
            "EXHOSLUSM495S": {"polarity": "positive", "sub_weight": 0.0}, # 成屋銷售 (留查不計分)
            "FPI": {"polarity": "positive", "sub_weight": 0.0},           # 固定私人投資 (留查不計分)
            "PRFI": {"polarity": "positive", "sub_weight": 0.0},          # 私人住宅投資 (留查不計分)
            "SLCEC1": {"polarity": "positive", "sub_weight": 0.0},        # 州地方政府支出 (留查不計分)
            "IMPGS": {"polarity": "neutral", "sub_weight": 0.0},          # 進口 (留查不計分)
        }
    }
}

# ==========================================
# FAST MACRO SCORE MODEL (High-Frequency Indicators)
# ==========================================
# Logic: Weekly compares to previous value; Daily compares to average of last 3 records.
FAST_MACRO_SCORE_MODEL = {
    "Liquidity_Rates": {
        "name": "流動性與利率 (Liquidity & Rates)",
        "weight": 0.40,
        "indicators": {
            "NET_LIQUIDITY": {"polarity": "positive", "sub_weight": 0.4}, # 市場淨流動性 (合成指標)
            "WALCL": {"polarity": "positive", "sub_weight": 0.0},        # 已併入淨流動性
            "WTREGEN": {"polarity": "negative", "sub_weight": 0.0},      # 已併入淨流動性
            "RRPONTSYD": {"polarity": "negative", "sub_weight": 0.0},    # 已併入淨流動性
            "WRBWFRBL": {"polarity": "positive", "sub_weight": 0.0},     # 銀行準備金餘額 (備查不重複計分)
            "IORB": {"polarity": "negative", "sub_weight": 0.2},         # 準備金利率 (日)
            "SOFR": {"polarity": "negative", "sub_weight": 0.2},         # 隔夜利率 (日)
            "SRFTSYD": {"polarity": "negative", "sub_weight": 0.0},      # 常設回購利率 (日, 走廊天花板留查不重複計分)
            "T10YIE": {"polarity": "negative", "sub_weight": 0.2},       # 通膨預期 (日): 下降有利於減輕 Fed 緊縮壓力
        }
    },
    "Credit_Risk": {
        "name": "信用與市場風險 (Credit & Risk)",
        "weight": 0.30,
        "indicators": {
            "VIXCLS": {"polarity": "negative", "sub_weight": 0.4},       # VIX (日)
            "BAMLH0A0HYM2": {"polarity": "negative", "sub_weight": 0.2}, # 高收益利差 (日)
            "BAMLH0A3HYC": {"polarity": "negative", "sub_weight": 0.2},  # CCC級利差 (日)
            "BAMLC0A4CBBB": {"polarity": "negative", "sub_weight": 0.2}, # BBB級利差 (日)
        }
    },
    "Labor_Spreads": {
        "name": "就業與利差 (Labor & Spreads)",
        "weight": 0.30,
        "indicators": {
            "ICSA": {"polarity": "negative", "sub_weight": 0.5},         # 初領失業金 (週)
            "WEI": {"polarity": "positive", "sub_weight": 0.0},          # 每週經濟指數 (週, 景氣動能留查不計分)
            "T10Y2Y": {"polarity": "positive", "sub_weight": 0.25},      # 10Y-2Y (利差擴大通常有利)
            "T10Y3M": {"polarity": "positive", "sub_weight": 0.25},      # 10Y-3M (利差擴大通常有利)
        }
    }
}

# ==========================================
# INDICATOR EXPLANATIONS (Documentation)
# ==========================================
# < Daily >
# T10Y2Y / T10Y3M: 10年期減2年/3個月期公債利差，被稱為殖利率曲線倒掛與否的關鍵指標，通常領先衰退1年左右。
# SRFTSYD: 常設回購操作利率 (Standing Repo Facility Rate)。聯準會短端貨幣市場的常備流動性後盾，為隔夜利率走廊天花板。
# IORB: 準備金餘額利率。影響銀行拆款的關鍵利率下限。
# SOFR: 擔保隔夜融資利率。市場上真實的短期無風險借貸成本。
# DGS3: 3年期美國公債殖利率。貼近高收益債與 CCC 債券有效存續期間（約 3 年），作為信用利差之無風險利率基礎。
# BAMLH0A0HYM2 / BAMLH0A3HYC / BAMLC0A4CBBB: 高收益債與各級企業債利差，衡量市場恐慌與企業違約風險的信用擴張程度，BBB級為觀察「墮落天使」的重要切入點。
# T10YIE: 10年期平準通膨率，反映債券市場(TIPS)對未來十年平均通膨的市場預期。
# VIXCLS: 恐慌指數，反映市場對未來 30 天 S&P 500 波動率的預期。
#
# < Weekly >
# WEI: 每週經濟指數 (Weekly Economic Index)。達拉斯與紐約聯準銀整合10項高頻實體活動數據萃取之第一主成分，尺度等同於實質 GDP 4季年增率%，為高頻景氣動能之晴雨表。
# ICSA: 初領失業救濟金人數。最即時反映就業市場榮枯的高頻數據。
# WALCL: 聯準會總資產（資產負債表規模）。QE/QT 操作的直接觀察指標，數字縮減代表聯準會正在收緊流動性。
#
# < Monthly >
# PAYEMS / ADPMNUSNERSA: (大/小)非農就業人數，觀察就業市場新增動能的核心指標 (MoM 月增減)。
# UNRATE: 失業率。勞動市場最核心的落後指標，但也最容易被一般大眾理解，上升代表景氣放緩。
# UEMPLT5: 短期失業人數，當經濟剛轉弱時，這數據會率先攀升。
# SAHMREALTIME: 薩姆規則衰退指標，當失業率三個月移動平均比過去12個月低點高出 0.5% 時，通常代表經濟已進入衰退。
# CES0500000003: 平均每小時薪資月增率 (MoM)。觀察有無「薪資-物價螺旋上升」的關鍵指標，也是服務業通膨的重點。
# JTSJOL: 職缺數。勞動力市場的「需求面」，以百萬(M)人計。
# CIVPART: 勞動參與率。就業市場結構健康的指標，影響失業率解讀。
# RSXFS / PCEC96 / PCEDGC96 / DSPIC96: 零售銷售、實質/耐久財消費支出及實質可支配所得，由於美國是消費大國，反映民眾最真實的收入與消費狀況。
# UMCSENT: 密大消費者信心，先行反映消費者未來的消費意願與通膨預期。
# NEWORDER / INDPRO / BUSINV: 涵蓋生產流水線：下單(NEWORDER) -> 製造(INDPRO) -> 堆貨庫存(BUSINV)。
# ISRATIO: 存銷比 (Inventory to Sales Ratio)，衡量企業庫存與銷售的關係，通常為反向指標。
# CUSR0000SASL2RS: 超級核心 CPI (Services less rent of shelter, SA)，剔除住房租金一年一簽的滯後雜訊，以月增率 (MoM%) 精準追蹤服務業核心通膨壓力。
# REAINTRATREARAT1MO: 1個月期實質利率 (實質國庫券利率)。由克里夫蘭聯邦準備銀行估算，反映扣除預期通膨後的極短期真實無風險借貸成本。正值上升代表實質緊縮，負值代表實質寬鬆。
# PALLFNFINDEXM: IMF 全球大宗商品價格指數 YoY%（月報）。採年增率與「1個月期實質利率」單位統一（皆為 %），便於對比觀察。商品價格上漲通常領先消費端通膨 2~4 個月，實質利率上升則反向壓制商品需求。
# CPIAUCSL / PCEPILFE / PPIACO / PPIFES: 觀察美國消費者物價及聯準會最看重的核心PCE(月增率MoM)，與生產端出廠物價的變化。
# RTWEXBGS: 實質廣義美元指數。衡量美元相對主要貿易夥伴貨幣的強弱，美元走強通常壓制大宗商品與新興市場。
# M2SL: M2 貨幣供給量。廣義貨幣總量，觀察貨幣寬鬆或緊縮的長期趨勢。
# HOUST / PERMIT: 新屋開工與營建許可。房市的先行指標，帶動後續的一連串住宅相關消費跟銀行貸款。
# EXHOSLUSM495S: 成屋銷售。佔據房地產市場大宗交易，了解整體房價熱度與庫存去化速度。
#
# < Quarterly >
# GDPC1: 實質GDP，代表國家整體生產力與經濟成長最終結果。
# FPI / PRFI / SLCEC1: 分別代表固定私人投資、住宅投資與地方政府支出，為 GDP 組成的重要區塊。
# DRBLACBS / DRCCLACBS: 信用卡與商業貸款違約發生率，延遲反映消費與企業的財務健康體質惡化程度。
# IMPGS: 進口實質年增率。國內經濟過熱時進口需求通常強勁，衰退時萎靡。
