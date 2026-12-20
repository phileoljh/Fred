import html
import sqlite3
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from config import DB_PATH, HTML_PATH, AI_HTML_PATH, INDICATORS, COMBINED_HTML_PATH


def _safe_json_for_script(obj):
    """將物件序列化為可安全內嵌於 <script> 的緊湊 JSON，轉義特殊字元以防止標籤提早閉合。"""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
    )

# ==========================================
# MODULE-LEVEL CONSTANTS (shared by all generators)
# ==========================================
CATEGORIES = [
    "榮景期指標 (Priority)",
    "衰退期指標 (Recession)",
    "復甦期指標 (Recovery)",
    "Labor Market",
    "Credit Risk",
    "Production & Manufacturing",
    "Consumption & Sentiment",
    "Credit Delinquency",
    "Rates & Spreads",
    "Monetary & Inflation",
    "Liquidity & Money Supply",
    "Investment & Gov",
    "GDP Output"
]

CAT_ZH = {
    "榮景期指標 (Priority)": "🌟 榮景期指標",
    "衰退期指標 (Recession)": "📉 衰退期指標",
    "復甦期指標 (Recovery)": "🌱 復甦期指標",
    "Labor Market": "就業與勞動市場 (Labor Market)",
    "Rates & Spreads": "殖利率與利差 (Rates & Spreads)",
    "Consumption & Sentiment": "消費與信心 (Consumption & Sentiment)",
    "Production & Manufacturing": "生產與庫存製造 (Production & Manufacturing)",
    "Monetary & Inflation": "貨幣與通膨 (Monetary & Inflation)",
    "Liquidity & Money Supply": "流動性與貨幣供給 (Liquidity & Money Supply)",
    "Investment & Gov": "投資與政府支出 (Investment & Gov)",
    "Credit Risk": "信用風險 (Credit Risk)",
    "Credit Delinquency": "違約率 (Credit Delinquency)",
    "GDP Output": "國內生產毛額與貿易 (GDP Output & Trade)"
}

def get_data_for_ui():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    ui_data = []
    
    # Custom SOFR_IORB_SPREAD indicator info
    spread_info = {
        "id": "SOFR_IORB_SPREAD", 
        "name": "流動性利差 (SOFR - IORB Spread)", 
        "freq": "Daily", 
        "category": "Rates & Spreads",
        "units": "lin",
        "format": "{value}%",
        "points": 30
    }
    
    # Custom NET_LIQUIDITY indicator info
    net_liq_info = {
        "id": "NET_LIQUIDITY",
        "name": "市場淨流動性 (Net Liquidity)",
        "freq": "Weekly",
        "category": "Liquidity & Money Supply",
        "units": "lin",
        "format": "{value}T",
        "points": 14,
        "scale": 1,
        "decimals": 2
    }
    # Custom FEAR_GREED_INDEX indicator info
    fear_greed_info = {
        "id": "FEAR_GREED_INDEX",
        "name": "CNN 貪婪指數 (Fear & Greed Index)",
        "freq": "Daily",
        "category": "Consumption & Sentiment",
        "units": "lin",
        "format": "{value} pts",
        "points": 30,
        "true_freq": "daily",
        "decimals": 0
    }
    
    all_indicators = INDICATORS.copy()
    # 保持 SOFR_IORB_SPREAD 在 Rates & Spreads 分類的最前面
    rates_idx = next((i for i, item in enumerate(all_indicators) if item.get('category') == 'Rates & Spreads'), None)
    if rates_idx is not None:
        all_indicators.insert(rates_idx, spread_info)
    else:
        all_indicators.append(spread_info)
    
    # Insert Net Liquidity
    all_indicators.append(net_liq_info)
    
    # 強制調整流動性指標順序（更新快在前：日頻 ➔ 週頻 ➔ 月頻 ➔ 季頻）
    liq_order = [
        "RRPONTSYD",        # 日頻：隔夜逆回購
        "NET_LIQUIDITY",    # 週頻：市場淨流動性 (合成指標)
        "WALCL",            # 週頻：聯準會總資產
        "WTREGEN",          # 週頻：財政部一般帳戶 (TGA)
        "WRBWFRBL",         # 週頻：銀行準備金餘額
        "M2SL",             # 月頻：M2 貨幣供給量
        "GFDEBTN",          # 季頻：聯邦債務：總公共債務
        "A091RC1Q027SBEA",  # 季頻：聯邦利息支出
        "FGRECPT"           # 季頻：聯邦財政收入
    ]
    # 先把這些指標從列表中移除
    liq_items = [item for item in all_indicators if item['id'] in liq_order]
    other_items = [item for item in all_indicators if item['id'] not in liq_order]
    
    # 按照指定順序重組流動性類別
    sorted_liq = sorted(liq_items, key=lambda x: liq_order.index(x['id']))
    
    # 這裡將流動性指標放在最後（或者您可以根據類別排序邏輯放置）
    all_indicators = other_items + sorted_liq
    
    # 尋找第一個分類為 "Consumption & Sentiment" 的指標索引，並插在最前面
    insert_idx = next((i for i, item in enumerate(all_indicators) if item.get('category') == 'Consumption & Sentiment'), None)
    if insert_idx is not None:
        all_indicators.insert(insert_idx, fear_greed_info)
    else:
        all_indicators.append(fear_greed_info)
    
    for idx, item in enumerate(all_indicators):
        try:
            # Query exactly 18 months of history from database context
            c.execute("SELECT value, date, updated_at FROM observations WHERE series_id=? AND date >= date('now', '-18 months') ORDER BY date DESC", (item['id'],))
            rows = c.fetchall()
        except sqlite3.OperationalError:
            rows = []
        
        history = []
        history_baseline = []
        baseline_display = ""
        display_val = "N/A"
        date_val = "N/A"
        latest_updated_at = None
        val_float = None
        
        if rows:
            # Most recent for the big card
            latest_val, latest_date, latest_updated_at = rows[0]
            try:
                val_float = float(latest_val)
                scale = item.get('scale', 1)
                decimals = item.get('decimals', 2)
                display_val = item['format'].format(value=f"{val_float / scale:.{decimals}f}")
            except ValueError:
                display_val = latest_val
            date_val = latest_date
            
            # Format history for chart (oldest to newest)
            for row in reversed(rows):
                try:
                    raw_y = float(row[0]) / item.get('scale', 1)
                    history.append({'x': row[1], 'y': raw_y})
                except Exception:
                    pass
            
            # Special handling for NET_LIQUIDITY: synthesize from components
        if item['id'] == 'NET_LIQUIDITY':
            components = ['WALCL', 'WTREGEN', 'RRPONTSYD']
            comp_data = {}
            for cid in components:
                c.execute("SELECT value, date FROM observations WHERE series_id=? AND date >= date('now', '-18 months') ORDER BY date ASC", (cid,))
                comp_data[cid] = {r[1]: float(r[0]) for r in c.fetchall()}
            
            # Align dates using WALCL as base (Weekly)
            history = []
            walcl_dates = sorted(comp_data.get('WALCL', {}).keys())
            for d in walcl_dates:
                try:
                    v_assets = comp_data['WALCL'][d] # In Millions
                    # For TGA and RRP (Daily/Weekly), find the nearest or same date
                    v_tga = comp_data.get('WTREGEN', {}).get(d)
                    v_rrp = comp_data.get('RRPONTSYD', {}).get(d)
                    
                    if v_tga is None or v_rrp is None:
                        # Fallback: search for latest available before or on this date
                        if v_tga is None:
                            t_dates = [dt for dt in comp_data.get('WTREGEN', {}).keys() if dt <= d]
                            if t_dates: v_tga = comp_data['WTREGEN'][max(t_dates)]
                        if v_rrp is None:
                            r_dates = [dt for dt in comp_data.get('RRPONTSYD', {}).keys() if dt <= d]
                            if r_dates: v_rrp = comp_data['RRPONTSYD'][max(r_dates)]
                    
                    if v_assets and v_tga is not None and v_rrp is not None:
                        # Net Liq (T) = Assets(M)/1,000,000 - TGA(M)/1,000,000 - RRP(B)/1,000
                        net_val = (v_assets / 1000000.0) - (v_tga / 1000000.0) - (v_rrp / 1000.0)
                        history.append({'x': d, 'y': net_val})
                except:
                    pass
            
            if history:
                latest = history[-1]
                val_float = latest['y']
                display_val = f"{val_float:.2f}T"
                date_val = latest['x']
                # Re-reverse for consistency if needed, but get_data_for_ui expects history to be oldest-to-newest for chart
        
        # 統一管理三種基準線模式：
        #   "zero" → 只顯示 0 軸紅實線（取代均線）
        #   "dual" → 同時顯示 18 月均線（灰虛線）+ 單條或多條門檻實線（預設 0 軸，可自訂數值、顏色與標籤）
        #   "avg"  → 只顯示 18 月均線（其餘所有指標預設值）
        BASELINE_MODE_MAP = {
            "SOFR_IORB_SPREAD": "zero",
            "T10Y2Y":           "dual",
            "T10Y3M":           "dual",
            "T10YIE":           "dual",
            "WEI":              "dual",
            "SAHMREALTIME":     "dual",
            "VIXCLS":           "dual",
            "BAMLC0A4CBBB":     "dual",
            "BAMLH0A0HYM2":     "dual",
            "BAMLH0A3HYC":      "dual",
            "ICSA":             "dual",
            "FEAR_GREED_INDEX": "dual",
        }
        RED_LINE_COLOR = "rgba(248, 81, 73, 0.7)"
        RED_BADGE_COLOR = "#f85149"
        GREEN_LINE_COLOR = "rgba(63, 185, 80, 0.7)"
        GREEN_BADGE_COLOR = "#3fb950"
        # 琥珀色（橘黃色）用於過熱／警戒等級之輔助門檻線，與紅色衰退／恐慌線區隔
        AMBER_LINE_COLOR = "rgba(210, 153, 34, 0.75)"
        AMBER_BADGE_COLOR = "#d29922"
        DEFAULT_DUAL_THRESHOLDS = [
            {"value": 0.0, "label": "0 軸", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR}
        ]
        # dual 模式之自訂門檻線設定（支援單條或多條門檻線；未列於此表者預設為 0 軸）
        DUAL_THRESHOLD_MAP = {
            "WEI": [
                {"value": 3.5, "label": "3.5% 過熱", "color": AMBER_LINE_COLOR, "badge_color": AMBER_BADGE_COLOR},
                {"value": 0.0, "label": "0 軸", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR},
            ],
            "T10YIE": [
                {"value": 2.5, "label": "2.5% 警戒", "color": AMBER_LINE_COLOR, "badge_color": AMBER_BADGE_COLOR},
                {"value": 2.0, "label": "2.0% 目標", "color": GREEN_LINE_COLOR, "badge_color": GREEN_BADGE_COLOR},
            ],
            "SAHMREALTIME": [
                {"value": 0.5, "label": "0.5 門檻", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR}
            ],
            "VIXCLS": [
                {"value": 20.0, "label": "20 警戒", "color": AMBER_LINE_COLOR, "badge_color": AMBER_BADGE_COLOR},
                {"value": 30.0, "label": "30 恐慌", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR},
            ],
            "BAMLC0A4CBBB": [
                {"value": 2.0, "label": "2% 門檻", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR}
            ],
            "BAMLH0A0HYM2": [
                {"value": 5.0, "label": "5% 門檻", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR}
            ],
            "BAMLH0A3HYC": [
                {"value": 10.0, "label": "10% 門檻", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR}
            ],
            "ICSA": [
                {"value": 250.0, "label": "250K 警戒", "color": AMBER_LINE_COLOR, "badge_color": AMBER_BADGE_COLOR},
                {"value": 300.0, "label": "300K 衰退", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR},
            ],
            "FEAR_GREED_INDEX": [
                {"value": 75.0, "label": "75", "color": GREEN_LINE_COLOR, "badge_color": GREEN_BADGE_COLOR},
                {"value": 25.0, "label": "25", "color": RED_LINE_COLOR, "badge_color": RED_BADGE_COLOR},
            ],
        }
        baseline_mode = BASELINE_MODE_MAP.get(item['id'], "avg")
        thresholds = (
            DUAL_THRESHOLD_MAP.get(item['id'], DEFAULT_DUAL_THRESHOLDS)
            if baseline_mode == "dual"
            else []
        )
        primary_threshold_val = float(thresholds[0]["value"]) if thresholds else 0.0
        
        # Calculate baseline (0-axis or 18-mo avg)
        baseline_val = None
        if history:
            y_vals = [h['y'] for h in history]
            baseline_val = 0.0 if baseline_mode == "zero" else sum(y_vals) / len(y_vals)
                
        history_baseline = [{'x': h['x'], 'y': baseline_val} for h in history] if baseline_val is not None else []
        
        # dual 模式才需要額外的門檻基準線資料陣列（zero / avg 模式維持空陣列）
        history_zero_baseline = (
            [{'x': h['x'], 'y': primary_threshold_val} for h in history]
            if baseline_mode == "dual" and history
            else []
        )
        
        baseline_display = ""
        if baseline_val is not None:
            decimals = item.get('decimals', 2)
            num_str = "0.00" if baseline_val == 0.0 else f"{baseline_val:.{decimals}f}"
            baseline_display = item['format'].format(value=num_str)
        
        # Split English and Chinese for cleaner UI
        full_name = item['name']
        name_zh = full_name
        name_en = ""
        
        # Determine frequency for label display
        freq_label = item.get('true_freq', item['freq'].lower())
        # For the Priority/Recession/Recovery display categories, freq is the category name,
        # so we fall back to true_freq (already set in config) for these groups.
        if " (" in full_name and full_name.endswith(")"):
            parts = full_name.split(" (")
            name_zh = parts[0]
            name_en = parts[1].replace(")", "")
            name_en = f"{name_en} ({freq_label})"
            
        new_badge_html = ""
        if latest_updated_at:
            try:
                # Strip out any timezone info or fractional seconds to make it compatible with older Python fromisoformat
                clean_updated = str(latest_updated_at)
                if '+' in clean_updated:
                    clean_updated = clean_updated.rsplit('+', 1)[0]
                # Sometimes timezone is represented as "-06" at the end of the string
                # ISO format ends with HH:MM:SS or HH:MM:SS.ffffff. If there's another "-" after the time, that's timezone
                if clean_updated.count('-') > 2 and ' ' in clean_updated:
                    time_part = clean_updated.split(' ')[1]
                    if '-' in time_part:
                        clean_updated = clean_updated.rsplit('-', 1)[0]
                elif clean_updated.count('-') > 2 and 'T' in clean_updated:
                    time_part = clean_updated.split('T')[1]
                    if '-' in time_part:
                        clean_updated = clean_updated.rsplit('-', 1)[0]
                
                if clean_updated.endswith('Z'):
                    clean_updated = clean_updated[:-1]

                updated_at_dt = datetime.fromisoformat(clean_updated.strip())
                days_diff = (datetime.now() - updated_at_dt).days
                
                show_badge = False
                if freq_label not in ["daily", "weekly"] and days_diff <= 7:
                    show_badge = True
                elif freq_label == "weekly" and days_diff <= 3:
                    show_badge = True
                    
                if show_badge:
                    day_str = f"NEW ({days_diff}d)"
                    if days_diff <= 1:
                        new_badge_html = f'<span class="badge-new-1d">{day_str}</span>'
                    elif days_diff <= 3:
                        new_badge_html = f'<span class="badge-new-3d">{day_str}</span>'
                    else:
                        new_badge_html = f'<span class="badge-new-7d">{day_str}</span>'
            except (ValueError, TypeError):
                pass

        ui_data.append({
            **item, 
            'name_zh': name_zh,
            'name_en': name_en,
            'new_badge_html': new_badge_html,
            'display_val': display_val, 
            'date': date_val, 
            'raw_val': val_float,
            'history': history,
            'history_baseline': history_baseline,
            'history_zero_baseline': history_zero_baseline,
            'baseline_mode': baseline_mode,
            'thresholds': thresholds,
            'baseline_val': baseline_val,
            'baseline_display_val': baseline_display,
            'chart_id': f"chart_{idx}_{item['id'].replace('-', '_')}"
        })
        
    conn.close()
    return ui_data


# 美股三大指數（FRED 官方日線代碼，對應 SPY / QQQ / DIA）
MARKET_INDEX_SPECS = [
    {"id": "SP500",     "label": "S&P 500 (SPY)",    "color": "#58a6ff", "yAxisID": "y"},
    {"id": "NASDAQ100", "label": "Nasdaq 100 (QQQ)", "color": "#a371f7", "yAxisID": "y2"},
    {"id": "DJIA",      "label": "道瓊工業 (DIA)",    "color": "#3fb950", "yAxisID": "y3", "hidden": True},
]


def get_market_index_data():
    """從 SQLite 讀取美股三大指數（SP500、NASDAQ100、DJIA）近 18 個月日線收盤價，對齊日期供多軸折線圖呈現。"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    raw_by_id = {}
    all_dates = set()
    for spec in MARKET_INDEX_SPECS:
        try:
            c.execute(
                "SELECT date, value FROM observations WHERE series_id=? AND date >= date('now', '-18 months') ORDER BY date ASC",
                (spec["id"],)
            )
            rows = c.fetchall()
        except sqlite3.OperationalError:
            rows = []

        date_map = {}
        for dt, val_str in rows:
            try:
                val = float(val_str)
                date_map[dt] = round(val, 2)
                all_dates.add(dt)
            except (ValueError, TypeError):
                continue
        raw_by_id[spec["id"]] = date_map

    conn.close()

    sorted_dates = sorted(all_dates)
    if not sorted_dates:
        return None

    datasets = []
    for spec in MARKET_INDEX_SPECS:
        date_map = raw_by_id.get(spec["id"], {})
        if not date_map:
            continue
        datasets.append({
            "label": spec["label"],
            "data": [date_map.get(dt) for dt in sorted_dates],
            "borderColor": spec["color"],
            "yAxisID": spec["yAxisID"],
            "hidden": bool(spec.get("hidden", False)),
        })

    if not datasets:
        return None

    return {"labels": sorted_dates, "datasets": datasets}


def generate_html(data, market_indices=None):
    if market_indices is None:
        market_indices = get_market_index_data()

    grouped = {cat: [] for cat in CATEGORIES}

    for item in data:
        cat = item['category']
        grouped.setdefault(cat, []).append(item)

    html_content = f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <meta name="color-scheme" content="dark">
        <title>FRED 總體經濟數據儀表板 (Macroeconomic Dashboard)</title>
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700&family=Noto+Sans+TC:wght@400;500;700&display=swap" rel="stylesheet">
        <!-- Include Chart.js -->
        <meta name="referrer" content="strict-origin-when-cross-origin">
        <script src="https://cdn.jsdelivr.net/npm/chart.js@4.6.3/dist/chart.umd.min.js" integrity="sha384-15+MaZPOQzB6LgzespevqKOM2SRE6r5627BhWsFOtm0OQQS0adbw35Gsmt3mxPVE" defer crossorigin="anonymous" referrerpolicy="no-referrer"></script>
        <style>
            @property --nav-fade-start {{
                syntax: "<length>";
                inherits: false;
                initial-value: 0px;
            }}

            @property --nav-fade-end {{
                syntax: "<length>";
                inherits: false;
                initial-value: 0px;
            }}

            :root {{
                color-scheme: dark;
                --bg-color: #0d1117;
                --surface-color: #161b22;
                --border-color: #30363d;
                --text-main: #c9d1d9;
                --text-muted: #8b949e;
                --accent: #58a6ff;
                --positive: #3fb950;
                --negative: #f85149;
                --card-bg: rgba(22, 27, 34, 0.7);
            }}

            *, *::before, *::after {{
                box-sizing: border-box;
            }}
            
            body {{
                font-family: 'Inter', 'Noto Sans TC', sans-serif;
                background-color: var(--bg-color);
                color: var(--text-main);
                margin: 0;
                padding: 40px 20px;
                line-height: 1.6;
            }}
            
            .container {{
                max-width: 1400px;
                margin: 0 auto;
            }}
            
            header {{
                text-align: center;
                margin-bottom: 60px;
            }}
            
            h1 {{
                font-size: 2.5rem;
                font-weight: 700;
                margin-bottom: 10px;
                background: -webkit-linear-gradient(45deg, #58a6ff, #a371f7);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
                text-wrap: balance;
            }}
            
            p.subtitle {{
                color: var(--text-muted);
                font-size: 1.1rem;
            }}
            
            .frequency-section {{
                scroll-margin-top: 100px; /* 確保點擊連結跳轉後區段標題不會被導航列遮住 */
                margin-bottom: 60px;
            }}

            .frequency-section:focus:not(:focus-visible) {{
                outline: none;
            }}
            
            .frequency-title {{
                font-size: 1.8rem;
                border-bottom: 2px solid var(--border-color);
                padding-bottom: 10px;
                margin-bottom: 30px;
                color: #fff;
                text-wrap: balance;
            }}
            
            .category-title {{
                font-size: 1.2rem;
                color: var(--accent);
                margin-bottom: 20px;
                margin-top: 40px;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 1px;
            }}
            
            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(min(100%, 380px), 1fr));
                gap: 25px;
                min-width: 0;
            }}
            
            .card {{
                background: var(--card-bg);
                border: 1px solid var(--border-color);
                border-radius: 16px;
                padding: 24px;
                transition: border-color 0.2s ease, box-shadow 0.2s ease, transform 0.2s ease;
                backdrop-filter: blur(10px);
                position: relative;
                overflow: hidden;
                display: flex;
                flex-direction: column;
                min-width: 0;
                max-width: 100%;
            }}
            
            .card::before {{
                content: '';
                position: absolute;
                top: 0;
                left: 0;
                width: 400%;
                height: 3px;
                background: linear-gradient(90deg, #58a6ff, #a371f7, #58a6ff);
                opacity: 0;
                transition: opacity 0.3s ease;
            }}
            
            .card:hover {{
                box-shadow: 0 10px 30px rgba(0,0,0,0.5);
                border-color: var(--accent);
            }}
            
            .card:hover::before {{
                opacity: 1;
            }}

            @media (prefers-reduced-motion: no-preference) {{
                .card:hover {{
                    transform: translateY(-5px);
                }}
                .card:hover::before {{
                    animation: flow 2s linear infinite;
                }}
            }}
            
            @keyframes flow {{
                0% {{ transform: translateX(-50%); }}
                100% {{ transform: translateX(0); }}
            }}
            
            .card-header-flex {{
                display: flex;
                justify-content: space-between;
                align-items: flex-start;
                gap: 10px;
                margin-bottom: 12px;
            }}
 
            .card-title-container {{
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }}

            .card-badges {{
                display: flex;
                flex-direction: column;
                align-items: flex-end;
                gap: 5px;
                flex-shrink: 0;
            }}
 
            .card-title-zh {{
                font-size: 1.05rem;
                font-weight: 500;
                color: #fff;
                line-height: 1.3;
                text-wrap: balance;
            }}
            
            .card-title-en {{
                font-size: 0.82rem;
                font-weight: 400;
                color: var(--text-muted);
                line-height: 1.2;
            }}
            
            .card-value-container {{
                display: flex;
                align-items: baseline;
                gap: 10px;
                margin-bottom: 20px;
            }}
 
            .card-value {{
                font-size: 1.75rem;
                font-weight: 700;
                line-height: 1.2;
                color: #fff;
                white-space: nowrap;
                flex-shrink: 0;
                font-variant-numeric: tabular-nums;
            }}

            .card-meta-col {{
                display: flex;
                flex-direction: column;
                gap: 4px;
                min-width: 0;
            }}
            
            .card-date {{
                font-size: 0.85rem;
                color: var(--text-muted);
                display: flex;
                align-items: center;
                gap: 5px;
                white-space: nowrap;
                font-variant-numeric: tabular-nums;
            }}

            .card-date svg {{
                flex-shrink: 0;
            }}

            .baseline-badge {{
                font-size: 0.75rem;
                color: var(--text-muted);
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: 4px 6px;
                font-variant-numeric: tabular-nums;
            }}
            
            .badge {{
                display: inline-block;
                padding: 4px 10px;
                border-radius: 12px;
                font-size: 0.75rem;
                background: rgba(139, 148, 158, 0.15);
                color: var(--accent);
                font-weight: 600;
                white-space: nowrap;
            }}
 
            .badge-new-1d {{
                display: inline-block;
                padding: 2px 8px;
                border-radius: 6px;
                font-size: 0.75rem;
                background: linear-gradient(45deg, #ff4500, #ff8c00);
                color: white;
                font-weight: 800;
                white-space: nowrap;
                box-shadow: 0 0 12px rgba(255, 69, 0, 0.65);
            }}
            .badge-new-3d {{
                display: inline-block;
                padding: 2px 8px;
                border-radius: 6px;
                font-size: 0.75rem;
                background: linear-gradient(45deg, #f85149, #a371f7);
                color: white;
                font-weight: 700;
                white-space: nowrap;
                box-shadow: 0 0 10px rgba(248, 81, 73, 0.45);
            }}
            .badge-new-7d {{
                display: inline-block;
                padding: 2px 8px;
                border-radius: 6px;
                font-size: 0.75rem;
                background: linear-gradient(45deg, #1f6feb, #388bfd);
                color: white;
                font-weight: 700;
                white-space: nowrap;
                box-shadow: 0 0 8px rgba(31, 111, 235, 0.35);
            }}

            /* 改為合成層屬性（transform / opacity）且進場脈動 3 次後停在穩定光暈，避免靜置時持續觸發主執行緒重繪 */
            @media (prefers-reduced-motion: no-preference) {{
                .badge-new-1d {{
                    animation: pulse-badge-strong 1.2s ease-in-out 3;
                }}
                .badge-new-3d {{
                    animation: pulse-badge-soft 1.6s ease-in-out 3;
                }}
                .badge-new-7d {{
                    animation: pulse-badge-soft 2s ease-in-out 3;
                }}
            }}

            @keyframes pulse-badge-strong {{
                0%, 100% {{ transform: scale(1); opacity: 1; }}
                50% {{ transform: scale(0.95); opacity: 0.8; }}
            }}
            @keyframes pulse-badge-soft {{
                0%, 100% {{ opacity: 1; }}
                50% {{ opacity: 0.78; }}
            }}
            
            .chart-container {{
                height: 120px;
                flex-shrink: 0;
                width: 100%;
                min-width: 0;
                max-width: 100%;
                overflow: hidden;
                position: relative;
                margin-top: auto;
            }}

            .chart-container canvas {{
                max-width: 100% !important;
            }}

            /* 美股三大指數歷史趨勢卡片（仿造 combined.py 風格） */
            .composite-card {{
                background: var(--surface-color);
                border: 1px solid var(--border-color);
                border-radius: 12px;
                padding: 24px;
                margin-bottom: 40px;
                min-width: 0;
                max-width: 100%;
            }}
            .composite-card-title {{
                font-size: 1.1rem;
                font-weight: 600;
                margin: 0 0 12px 0;
                color: var(--accent);
                text-wrap: balance;
            }}
            .history-chart-container {{
                height: 400px;
                position: relative;
                width: 100%;
                min-width: 0;
                overflow: hidden;
            }}
            .history-chart-container canvas {{
                max-width: 100% !important;
                cursor: crosshair;
                user-select: none;
                -webkit-user-select: none;
                touch-action: pan-y;
            }}
            .range-float-card {{
                position: absolute;
                top: 10px;
                left: 0;
                z-index: 5;
                display: none;
                pointer-events: none;
                padding: 8px 12px;
                border-radius: 8px;
                background: rgba(13, 17, 23, 0.92);
                border: 1.5px solid #58a6ff;
                box-shadow: 0 6px 20px rgba(0, 0, 0, 0.45);
                font-size: 0.82rem;
                line-height: 1.5;
                color: #e6edf3;
                max-width: calc(100% - 24px);
                font-variant-numeric: tabular-nums;
            }}
            .range-float-card .rf-title {{
                font-weight: 700;
                margin-bottom: 2px;
                white-space: nowrap;
            }}
            .range-float-card .rf-row {{
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }}
 
            a {{ text-decoration: none; }}

            /* 導航列樣式 (Navigation Bar Styles) - 精緻磨砂玻璃質感與可捲動邊緣淡出提示 */
            .nav-container {{
                position: sticky;
                top: 0;
                z-index: 1000;
                background: rgba(13, 17, 23, 0.85);
                backdrop-filter: blur(15px);
                -webkit-backdrop-filter: blur(15px);
                border-bottom: 1px solid var(--border-color);
                margin: -40px -20px 40px -20px;
                padding: 15px 20px;
                display: flex;
                justify-content: center;
            }}
            
            .nav-wrapper {{
                display: flex;
                gap: 12px;
                max-width: 1400px;
                width: 100%;
                justify-content: center;
                white-space: nowrap;
                overflow-x: auto;
                -webkit-overflow-scrolling: touch;
                scrollbar-width: none; /* Firefox */
                scroll-padding-inline: 2.5rem;
                scroll-target-group: auto;
                --nav-fade-size: 2.5rem;
                mask:
                    linear-gradient(black, black) no-clip subtract,
                    linear-gradient(to right, black, transparent) 0 0 / var(--nav-fade-start) 100% no-repeat no-clip,
                    linear-gradient(to right, transparent, black) 100% 0 / var(--nav-fade-end) 100% no-repeat no-clip;
                animation: reveal-nav-fade-start linear both, hide-nav-fade-end linear both;
                animation-timeline: scroll(self inline);
                animation-range: 0 var(--nav-fade-size), calc(100% - var(--nav-fade-size)) 100%;
                transition: --nav-fade-start 0.2s ease, --nav-fade-end 0.2s ease;
            }}

            .nav-wrapper.more-start {{
                --nav-fade-start: var(--nav-fade-size);
            }}

            .nav-wrapper.more-end {{
                --nav-fade-end: var(--nav-fade-size);
            }}

            @keyframes reveal-nav-fade-start {{
                to {{ --nav-fade-start: var(--nav-fade-size); }}
            }}

            @keyframes hide-nav-fade-end {{
                from {{ --nav-fade-end: var(--nav-fade-size); }}
            }}
            
            .nav-wrapper::-webkit-scrollbar {{
                display: none; /* Chrome/Safari */
            }}
            
            .nav-link {{
                flex-shrink: 0;
                color: var(--text-muted);
                font-size: 0.85rem;
                font-weight: 600;
                padding: 8px 16px;
                border-radius: 10px;
                transition: color 0.2s ease, background-color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
                border: 1px solid transparent;
            }}
            
            .nav-link:hover {{
                color: var(--accent);
                background: rgba(88, 166, 255, 0.1);
                border-color: rgba(88, 166, 255, 0.2);
            }}

            /* Scrollspy 目前區段高亮（使用 :is() 確保不支援 :target-current 的瀏覽器仍套用 .target-current） */
            .nav-link:is(:target-current, .target-current) {{
                color: #fff;
                background: rgba(88, 166, 255, 0.16);
                border-color: rgba(88, 166, 255, 0.45);
                box-shadow: inset 0 -2px 0 var(--accent);
            }}

            /* 平滑滾動樣式 (僅於使用者未開啟減少動態時啟用) */
            @media (prefers-reduced-motion: no-preference) {{
                html {{
                    scroll-behavior: smooth;
                }}
            }}
            /* 底部連結區塊樣式 (Footer Links) */
            .footer-links {{
                margin-top: 80px;
                padding: 40px 20px;
                border-top: 1px solid var(--border-color);
                display: flex;
                justify-content: center;
                gap: 20px;
                flex-wrap: wrap;
            }}
            
            .footer-btn {{
                background: var(--surface-color);
                border: 1px solid var(--border-color);
                color: var(--text-main);
                padding: 12px 24px;
                border-radius: 12px;
                font-size: 0.95rem;
                font-weight: 600;
                transition: border-color 0.2s ease, background-color 0.2s ease, color 0.2s ease, transform 0.2s ease;
                display: flex;
                align-items: center;
                gap: 10px;
            }}
            
            .footer-btn:hover {{
                border-color: var(--accent);
                background: rgba(88, 166, 255, 0.1);
                color: var(--accent);
            }}

            @media (prefers-reduced-motion: no-preference) {{
                .footer-btn:hover {{
                    transform: translateY(-2px);
                }}
            }}

            .footer-btn svg {{
                opacity: 0.7;
            }}

            .nav-link:focus-visible,
            .footer-btn:focus-visible,
            .card:focus-visible {{
                outline: 2px solid var(--accent);
                outline-offset: 2px;
            }}

            /* 響應式優化 (Responsive Adjustments) */
            @media (max-width: 1024px) {{
                .nav-container {{
                    margin: -40px -20px 30px -20px;
                    padding: 12px 20px;
                }}
                .nav-wrapper {{
                    justify-content: flex-start;
                }}
            }}

            @media (max-width: 768px) {{
                body {{
                    padding: 20px 16px;
                }}
                .nav-container {{
                    margin: -20px -16px 24px -16px;
                    padding: 12px 16px;
                }}
                .grid {{
                    grid-template-columns: 1fr;
                    gap: 16px;
                }}
                .card {{
                    padding: 20px 16px;
                }}
                .composite-card {{
                    padding: 16px;
                }}
                .history-chart-container {{
                    height: 300px;
                }}
            }}
        </style>

    </head>
    <body>
        <div class="container">
            <header>
                <h1>FRED 總體經濟數據儀表板</h1>
                <p class="subtitle">追蹤關鍵市場指標與趨勢 (Real-time Macroeconomic Trends)</p>
                <p style="color: var(--text-muted); font-size: 0.9rem; margin-top: 10px;">最後更新: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            </header>
    """


    charts_config_json = []

    # ==========================================
    # 產生成導航列 HTML (Generate Navigation Bar)
    # ==========================================
    nav_links = []
    # 根據使用者需求，從 "Labor Market" (CATEGORIES[3]) 開始每個大類做一個快速連結
    for cat in CATEGORIES[3:]:
        if grouped.get(cat):
            # 取得顯示名稱，並去掉括號部分以縮短導航標籤
            display_name = CAT_ZH.get(cat, cat).split(' (')[0]
            cat_anchor = f"cat-{cat.replace(' ', '-').replace('&', '').lower()}"
            nav_links.append(f'<a href="#{cat_anchor}" class="nav-link">{display_name}</a>')
    
    nav_html = f"""
    <nav class="nav-container" aria-label="指標分類導覽">
        <div class="nav-wrapper">
            {''.join(nav_links)}
        </div>
    </nav>
    <main>
    """
    
    # 將導航列插入 header 之後 (Insert nav_html after header)
    html_content += nav_html

    # ==========================================
    # 美股三大指數歷史趨勢（置於榮景期指標之前，仿造 combined.py 卡片）
    # ==========================================
    if market_indices and market_indices.get("datasets"):
        html_content += """
            <div class="composite-card">
                <h2 class="composite-card-title">美股三大指數歷史趨勢 (US Major Indices History)</h2>
                <div style="text-align: center; color: var(--text-muted); margin-bottom: 20px;">
                    過去 18 個月 S&amp;P 500 (SPY)、Nasdaq 100 (QQQ) 與道瓊工業指數 (DIA) 的動態變化（圖表上拖曳可量測區間）
                </div>
                <div class="history-chart-container">
                    <canvas id="market_indices_chart" role="img" aria-label="美股三大指數歷史趨勢圖"></canvas>
                </div>
            </div>
        """

    for cat in CATEGORIES:
        items = grouped[cat]
        if not items:
            continue
        
        cat_anchor = f"cat-{cat.replace(' ', '-').replace('&', '').lower()}"
        safe_cat_title = html.escape(CAT_ZH.get(cat, cat), quote=True)
        html_content += f'<section id="{cat_anchor}" class="frequency-section" tabindex="-1"><h2 class="frequency-title">{safe_cat_title}</h2>'
        html_content += '<div class="grid">'
        
        for item in items:
            if item['id'] == 'FEAR_GREED_INDEX':
                link = 'https://www.cnn.com/markets/fear-and-greed'
            elif item['id'] in ['SOFR_IORB_SPREAD', 'NET_LIQUIDITY']:
                link = None
            else:
                link = f"https://fred.stlouisfed.org/series/{item['id']}"
            
            val_color = ""
            if item.get('raw_val') is not None:
                if item['id'] == 'SAHMREALTIME' and item['raw_val'] >= 0.5:
                    val_color = "color: var(--negative);"
            
            if item['history']:
                charts_config_json.append({
                    "id": item['chart_id'],
                    "data": item['history'],
                    "baseline_val": item.get('baseline_val'),
                    "baseline_mode": item.get('baseline_mode', 'avg'),
                    "thresholds": [
                        {"value": float(th["value"]), "color": th["color"]}
                        for th in item.get('thresholds', [])
                    ],
                    "is_negative": (item['id'] == 'SAHMREALTIME' and item.get('raw_val') is not None and item['raw_val'] >= 0.5),
                    "fmt": item.get('format', '{value}'),
                    "decimals": item.get('decimals', 2)
                })
            
            baseline_html = ""
            if item.get('baseline_display_val'):
                safe_base_disp = html.escape(item["baseline_display_val"], quote=True)
                is_zero = item['baseline_display_val'].startswith("0.00") or item['baseline_display_val'] == "0.00%"
                baseline_label = "0 軸" if is_zero else "18月平均"
                if item.get('baseline_mode') == 'dual':
                    # dual 模式同時顯示單條或多條門檻線標籤與 18 月平均標籤
                    threshold_badges = []
                    for th in item.get('thresholds', []):
                        safe_th_label = html.escape(str(th.get('label', '0 軸')), quote=True)
                        safe_th_color = html.escape(str(th.get('badge_color', '#f85149')), quote=True)
                        threshold_badges.append(
                            f'<span style="display:inline-flex; align-items:center; gap:3px; white-space:nowrap;">'
                            f'<span aria-hidden="true" style="color:{safe_th_color}; font-weight:600;">━</span> {safe_th_label}'
                            f'</span>'
                        )
                    thresholds_html = ''.join(threshold_badges) if threshold_badges else '<span aria-hidden="true" style="color:#f85149; font-weight:600;">━</span> 0 軸'
                    baseline_html = (
                        f'<div class="baseline-badge">'
                        f'{thresholds_html}'
                        f'<span aria-hidden="true" style="opacity:0.4;">｜</span>'
                        f'<span style="display:inline-flex; align-items:center; gap:4px; white-space:nowrap;">'
                        f'<svg aria-hidden="true" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="4 4"><line x1="2" y1="12" x2="22" y2="12"></line></svg>'
                        f'18月均 {safe_base_disp}'
                        f'</span>'
                        f'</div>'
                    )
                else:
                    baseline_html = (
                        f'<div class="baseline-badge">'
                        f'<span style="display:inline-flex; align-items:center; gap:4px; white-space:nowrap;">'
                        f'<svg aria-hidden="true" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="4 4"><line x1="2" y1="12" x2="22" y2="12"></line></svg>'
                        f'{baseline_label} {safe_base_disp}'
                        f'</span>'
                        f'</div>'
                    )

            safe_name_zh = html.escape(str(item['name_zh']), quote=True)
            safe_name_en = html.escape(str(item['name_en']), quote=True)
            safe_id = html.escape(str(item['id']), quote=True)
            safe_disp_val = html.escape(str(item['display_val']), quote=True)
            safe_date = html.escape(str(item['date']), quote=True)

            if link:
                card_open = f'<a href="{html.escape(link, quote=True)}" target="_blank" rel="noopener noreferrer" class="card">'
                card_close = '</a>'
            else:
                card_open = '<article class="card">'
                card_close = '</article>'

            html_content += f"""
            {card_open}
                <div class="card-header-flex">
                    <div class="card-title-container">
                        <div class="card-title-zh">{safe_name_zh}</div>
                        <div class="card-title-en">{safe_name_en}</div>
                    </div>
                    <div class="card-badges">
                        <div class="badge">{safe_id}</div>
                        { item.get('new_badge_html', '') }
                    </div>
                </div>
                <div class="card-value-container">
                    <div class="card-value" style="{val_color}">{safe_disp_val}</div>
                    <div class="card-meta-col">
                        <div class="card-date">
                            <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line></svg>
                            {safe_date}
                        </div>
                        {baseline_html}
                    </div>
                </div>
                <div class="chart-container">
                    <canvas id="{item['chart_id']}" role="img" aria-label="{safe_name_zh} 趨勢圖"></canvas>
                </div>
            {card_close}
            """
        html_content += '</div></section>'
 
    html_content += f"""
            </main>
            <!-- 底部擴充連結 (Footer Expansion Links) -->
            <footer class="footer-links">
                <a href="{COMBINED_HTML_PATH}" class="footer-btn">
                    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3v18h18"></path><path d="M18 9l-5 5-2-2-4 4"></path></svg>
                    切換至：綜合對比儀表板
                </a>
                <a href="{AI_HTML_PATH}" class="footer-btn">
                    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><line x1="9" y1="9" x2="15" y2="9"></line><line x1="9" y1="13" x2="15" y2="13"></line><line x1="9" y1="17" x2="13" y2="17"></line></svg>
                    切換至：AI 專用精簡版
                </a>
            </footer>
        </div>
    """
    
    html_content += """
        <script>
            document.addEventListener('DOMContentLoaded', function() {
                if (typeof Chart === 'undefined') return;

                // Chart configuration and rendering
                const chartConfigs = """ + _safe_json_for_script(charts_config_json) + """;
                const marketIndicesData = """ + _safe_json_for_script(market_indices) + """;
                
                Chart.defaults.color = '#8b949e';
                Chart.defaults.font.family = "'Inter', sans-serif";

                // 渲染美股三大指數歷史趨勢圖（仿造 combined.py 市場情緒與信用風險歷史趨勢，含拖曳區間量測）
                const marketIndicesCtx = document.getElementById('market_indices_chart');
                if (marketIndicesCtx && marketIndicesData && Array.isArray(marketIndicesData.datasets)) {
                    const fmtSign = (v, d = 2) => (v > 0 ? '+' : '') + v.toFixed(d);
                    const getValidBounds = (arr, lo, hi) => {
                        let a = -1, b = -1;
                        for (let i = lo; i <= hi; i++) if (arr[i] != null && Number.isFinite(Number(arr[i]))) { a = i; break; }
                        for (let i = hi; i >= lo; i--) if (arr[i] != null && Number.isFinite(Number(arr[i]))) { b = i; break; }
                        return (a !== -1 && b !== -1) ? { a, b, v0: Number(arr[a]), v1: Number(arr[b]) } : null;
                    };
                    const calcDays = (d1, d2) => {
                        const p1 = String(d1 || '').split('-').map(Number);
                        const p2 = String(d2 || '').split('-').map(Number);
                        if (p1.length !== 3 || p2.length !== 3) return null;
                        const t1 = Date.UTC(p1[0], p1[1] - 1, p1[2]), t2 = Date.UTC(p2[0], p2[1] - 1, p2[2]);
                        return (Number.isFinite(t1) && Number.isFinite(t2)) ? Math.max(0, Math.round((t2 - t1) / 86400000)) : null;
                    };

                    // 圖內浮動卡片 + 漲跌變色選取帶（與 combined.py 相同互動體驗）
                    const cardEl = document.createElement('div');
                    cardEl.className = 'range-float-card';
                    if (marketIndicesCtx.parentNode) marketIndicesCtx.parentNode.appendChild(cardEl);

                    const st = { chart: null, down: false, drag: false, active: false, downX: 0, p0: 0, i0: 0, i1: 0 };
                    const clearRange = () => {
                        st.down = st.drag = st.active = false;
                        cardEl.style.display = 'none';
                        if (st.chart) st.chart.draw();
                    };
                    const getIdx = (clientX) => {
                        const c = st.chart, a = c && c.chartArea, x = c && c.scales && c.scales.x;
                        if (!a || !x) return null;
                        const relX = clientX - marketIndicesCtx.getBoundingClientRect().left;
                        const idx = Math.round(Number(x.getValueForPixel(Math.max(a.left, Math.min(a.right, relX)))));
                        return Number.isFinite(idx) ? Math.max(0, Math.min(c.data.labels.length - 1, idx)) : null;
                    };
                    const inArea = (clientX, clientY) => {
                        const a = st.chart && st.chart.chartArea;
                        if (!a) return false;
                        const r = marketIndicesCtx.getBoundingClientRect();
                        const x = clientX - r.left, y = clientY - r.top;
                        return x >= a.left && x <= a.right && y >= a.top && y <= a.bottom;
                    };

                    const rangePlugin = {
                        id: 'rangeMeasureFloat',
                        afterDatasetsDraw: (chart) => {
                            if (!st.active) { cardEl.style.display = 'none'; return; }
                            const xScale = chart.scales.x, area = chart.chartArea;
                            const lo = Math.min(st.i0, st.i1), hi = Math.max(st.i0, st.i1);
                            const x1 = Math.max(area.left, Math.min(area.right, xScale.getPixelForValue(lo)));
                            const x2 = Math.max(area.left, Math.min(area.right, xScale.getPixelForValue(hi)));

                            const rows = [];
                            let primaryDiff = 0, primaryFound = false;
                            chart.data.datasets.forEach((ds, idx) => {
                                if (!chart.isDatasetVisible(idx)) return;
                                const bnd = getValidBounds(ds.data, lo, hi);
                                if (!bnd) return;
                                const diff = bnd.v1 - bnd.v0;
                                const isSP = /S&P\\s*500/i.test(String(ds.label || ''));
                                if (isSP || !primaryFound) { primaryDiff = diff; primaryFound = true; }
                                const deltaStr = Math.abs(bnd.v0) > 1e-9
                                    ? fmtSign((diff / Math.abs(bnd.v0)) * 100, 2) + '%'
                                    : fmtSign(diff, 2);
                                rows.push({
                                    name: ds.label,
                                    deltaStr,
                                    rangeStr: bnd.v0.toFixed(2) + ' → ' + bnd.v1.toFixed(2),
                                    color: diff > 1e-9 ? '#3fb950' : (diff < -1e-9 ? '#f85149' : '#c9d1d9')
                                });
                            });

                            const theme = primaryDiff > 1e-9
                                ? { stroke: '#3fb950', fill: 'rgba(63, 185, 80, 0.14)' }
                                : (primaryDiff < -1e-9
                                    ? { stroke: '#f85149', fill: 'rgba(248, 81, 73, 0.14)' }
                                    : { stroke: '#58a6ff', fill: 'rgba(88, 166, 255, 0.14)' });

                            const ctx = chart.ctx;
                            ctx.save();
                            ctx.fillStyle = theme.fill;
                            ctx.fillRect(Math.min(x1, x2), area.top, Math.max(1, Math.abs(x2 - x1)), area.bottom - area.top);
                            ctx.strokeStyle = theme.stroke;
                            ctx.lineWidth = 1.5;
                            ctx.setLineDash([4, 4]);
                            [x1, x2].forEach(px => { ctx.beginPath(); ctx.moveTo(px, area.top); ctx.lineTo(px, area.bottom); ctx.stroke(); });
                            ctx.restore();

                            const d1 = chart.data.labels[lo] || '', d2 = chart.data.labels[hi] || '';
                            const days = calcDays(d1, d2);
                            const dur = days === null ? '' : (days >= 14 ? '（' + Math.round(days / 7) + ' 週 · ' + days + ' 天）' : '（' + days + ' 天）');
                            cardEl.textContent = '';
                            cardEl.style.borderColor = theme.stroke;

                            const titleEl = document.createElement('div');
                            titleEl.className = 'rf-title';
                            titleEl.textContent = d1 + ' → ' + d2 + dur;
                            cardEl.appendChild(titleEl);

                            rows.forEach(r => {
                                const rowEl = document.createElement('div');
                                rowEl.className = 'rf-row';
                                rowEl.style.color = r.color;
                                rowEl.textContent = r.name + ': ' + r.deltaStr + '（' + r.rangeStr + '）';
                                cardEl.appendChild(rowEl);
                            });

                            cardEl.style.display = 'block';
                            const cardW = cardEl.offsetWidth || 220;
                            const leftPx = Math.max(area.left + 6, Math.min(area.right - cardW - 6, (x1 + x2) / 2 - cardW / 2));
                            cardEl.style.left = leftPx + 'px';
                            cardEl.style.top = (area.top + 8) + 'px';
                        }
                    };

                    const marketIndicesChart = new Chart(marketIndicesCtx, {
                        type: 'line',
                        plugins: [rangePlugin],
                        data: {
                            labels: marketIndicesData.labels,
                            datasets: marketIndicesData.datasets.map(ds => ({
                                label: ds.label,
                                data: ds.data,
                                borderColor: ds.borderColor,
                                yAxisID: ds.yAxisID,
                                hidden: Boolean(ds.hidden),
                                borderWidth: 2,
                                pointRadius: 0,
                                pointHoverRadius: 5,
                                tension: 0.2,
                                spanGaps: true
                            }))
                        },
                        options: {
                            responsive: true,
                            maintainAspectRatio: false,
                            interaction: { mode: 'index', intersect: false },
                            plugins: {
                                legend: { labels: { color: '#c9d1d9' } },
                                tooltip: {
                                    backgroundColor: 'rgba(22, 27, 34, 0.9)',
                                    bodyColor: '#c9d1d9',
                                    callbacks: {
                                        label: function(context) {
                                            const val = context.parsed.y;
                                            if (val === null || Number.isNaN(val)) return context.dataset.label + ': N/A';
                                            return context.dataset.label + ': ' + val.toFixed(2);
                                        }
                                    }
                                }
                            },
                            scales: {
                                x: { ticks: { color: '#8b949e', maxRotation: 45, minRotation: 45 }, grid: { display: false } },
                                y: {
                                    type: 'linear', position: 'left',
                                    title: { display: true, text: 'S&P 500 (SPY)', color: '#58a6ff' },
                                    ticks: { color: '#58a6ff' },
                                    grid: { color: '#30363d' }
                                },
                                y2: {
                                    type: 'linear', position: 'right',
                                    title: { display: true, text: 'Nasdaq 100 (QQQ)', color: '#a371f7' },
                                    ticks: { color: '#a371f7' },
                                    grid: { display: false }
                                },
                                y3: {
                                    type: 'linear', position: 'right',
                                    display: 'auto',
                                    title: { display: true, text: '道瓊工業 (DIA)', color: '#3fb950' },
                                    ticks: { color: '#3fb950' },
                                    grid: { display: false }
                                }
                            }
                        }
                    });

                    st.chart = marketIndicesChart;
                    marketIndicesCtx.addEventListener('pointerdown', (e) => {
                        if ((e.pointerType === 'mouse' && e.button !== 0) || !inArea(e.clientX, e.clientY)) return;
                        const idx = getIdx(e.clientX);
                        if (idx === null) return;
                        st.down = true; st.drag = false; st.downX = e.clientX; st.p0 = idx;
                        try { marketIndicesCtx.setPointerCapture(e.pointerId); } catch (_) {}
                    });
                    marketIndicesCtx.addEventListener('pointermove', (e) => {
                        if (!st.down) return;
                        if (!st.drag && Math.abs(e.clientX - st.downX) > 4) { st.drag = true; st.active = true; st.i0 = st.p0; }
                        if (!st.drag) return;
                        const idx = getIdx(e.clientX);
                        if (idx !== null) { st.i1 = idx; marketIndicesChart.draw(); }
                    });
                    const endDrag = (e) => {
                        if (!st.down) return;
                        const wasDrag = st.drag;
                        st.down = st.drag = false;
                        try { marketIndicesCtx.releasePointerCapture(e.pointerId); } catch (_) {}
                        if ((!wasDrag && st.active && inArea(e.clientX, e.clientY)) || (wasDrag && st.i0 === st.i1)) clearRange();
                    };
                    marketIndicesCtx.addEventListener('pointerup', endDrag);
                    marketIndicesCtx.addEventListener('pointercancel', endDrag);
                    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') clearRange(); });
                }

                const configById = new Map();
                chartConfigs.forEach(conf => configById.set(conf.id, conf));

                function renderIndicatorChart(conf) {
                    const ctx = document.getElementById(conf.id);
                    if (!ctx || ctx.dataset.rendered) return;
                    ctx.dataset.rendered = '1';
                    
                    const data = conf.data;
                    const labels = data.map(d => d.x);
                    const values = data.map(d => d.y);
                    // 由單一基準數值動態展開陣列，避免於 HTML 重複序列化龐大基準線資料
                    const baselineValues = conf.baseline_val != null
                        ? new Array(labels.length).fill(conf.baseline_val)
                        : [];
                    
                    let baseColor = 'rgba(139, 148, 158, 0.5)';
                    let baseDash = [5, 5];
                    let baseWidth = 1.5;
                    if (conf.baseline_mode === 'zero') {
                        baseColor = '#f85149';
                        baseDash = [];
                        baseWidth = 2;
                    }
                    
                    let lineColor = '#58a6ff';
                    let gradientStart = 'rgba(88, 166, 255, 0.2)';
                    let gradientEnd = 'rgba(88, 166, 255, 0)';
                    
                    if (conf.is_negative) {
                        lineColor = '#f85149';
                        gradientStart = 'rgba(248, 81, 73, 0.2)';
                        gradientEnd = 'rgba(248, 81, 73, 0)';
                    }
                    
                    const gradient = ctx.getContext('2d').createLinearGradient(0, 0, 0, 120);
                    gradient.addColorStop(0, gradientStart);
                    gradient.addColorStop(1, gradientEnd);
                    
                    // 建立 datasets 陣列：先組合基準線，最後推入實際數值線
                    const datasets = [
                        // Dataset 0：18 月均線（灰色虛線）或 SOFR 專用 0 軸（紅實線）
                        {
                            data: baselineValues,
                            borderColor: baseColor,
                            borderWidth: baseWidth,
                            borderDash: baseDash,
                            pointRadius: 0,
                            pointHoverRadius: 0,
                            fill: false,
                            tension: 0,
                            tooltip: { callbacks: { label: function() { return null; } } }
                        }
                    ];
                    
                    // Dataset 1+（選用）：dual 模式依序繪製單條或多條門檻實線（預設 0 軸，支援自訂數值與顏色）
                    if (conf.baseline_mode === 'dual') {
                        const thresholds = Array.isArray(conf.thresholds) && conf.thresholds.length > 0
                            ? conf.thresholds
                            : [{ value: 0, color: 'rgba(248, 81, 73, 0.7)' }];
                        thresholds.forEach(th => {
                            const parsedThreshold = Number(th.value);
                            if (!Number.isFinite(parsedThreshold)) return;
                            const thresholdValues = new Array(labels.length).fill(parsedThreshold);
                            datasets.push({
                                data: thresholdValues,
                                borderColor: th.color || 'rgba(248, 81, 73, 0.7)',
                                borderWidth: 1.5,
                                borderDash: [],
                                pointRadius: 0,
                                pointHoverRadius: 0,
                                fill: false,
                                tension: 0,
                                tooltip: { callbacks: { label: function() { return null; } } }
                            });
                        });
                    }
                    
                    // 最後一個 dataset：實際指標數值（藍色面積線）
                    datasets.push({
                        data: values,
                        borderColor: lineColor,
                        backgroundColor: gradient,
                        borderWidth: 2,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        fill: true,
                        tension: 0.4
                    });
                    
                    new Chart(ctx, {
                        type: 'line',
                        data: {
                            labels: labels,
                            datasets: datasets
                        },
                        options: {
                            responsive: true,
                            maintainAspectRatio: false,
                            layout: {
                                padding: {
                                    left: 4,
                                    right: 10,
                                    top: 4,
                                    bottom: 2
                                }
                            },
                            plugins: {
                                legend: { display: false },
                                tooltip: {
                                    intersect: false,
                                    mode: 'index',
                                    backgroundColor: 'rgba(22, 27, 34, 0.9)',
                                    titleColor: '#fff',
                                    bodyColor: '#c9d1d9',
                                    borderColor: '#30363d',
                                    borderWidth: 1,
                                    padding: 10,
                                    displayColors: false,
                                    callbacks: {
                                        label: function(context) {
                                            // 僅最後一個 dataset（實際數值線）顯示 tooltip，跳過所有基準線
                                            const lastIdx = context.chart.data.datasets.length - 1;
                                            if (context.datasetIndex !== lastIdx) return null;
                                            const fmt = conf.fmt || '{value}';
                                            const dec = conf.decimals != null ? conf.decimals : 2;
                                            const num = parseFloat(context.parsed.y).toFixed(dec);
                                            return fmt.replace('{value}', num);
                                        }
                                    }
                                }
                            },
                            scales: {
                                x: {
                                    display: false
                                },
                                y: {
                                    display: false,
                                    grace: '10%' 
                                }
                            },
                            interaction: {
                                mode: 'nearest',
                                axis: 'x',
                                intersect: false
                            }
                        }
                    });
                }

                // 僅在圖表進入視口附近（200px 緩衝）時才建立 Chart.js 實例，減少首屏主執行緒阻塞
                if ('IntersectionObserver' in window) {
                    const observer = new IntersectionObserver(entries => {
                        entries.forEach(entry => {
                            if (!entry.isIntersecting) return;
                            const conf = configById.get(entry.target.id);
                            if (conf) {
                                renderIndicatorChart(conf);
                                observer.unobserve(entry.target);
                            }
                        });
                    }, { rootMargin: '200px 0px' });

                    chartConfigs.forEach(conf => {
                        const el = document.getElementById(conf.id);
                        if (el) observer.observe(el);
                    });
                } else {
                    chartConfigs.forEach(renderIndicatorChart);
                }

                // 字體與外部資源載入完成後，若網址帶有 #錨點且使用者尚未手動捲動，補做一次精準定位
                if (window.location.hash) {
                    let userInteracted = false;
                    const markInteracted = () => { userInteracted = true; };
                    window.addEventListener('wheel', markInteracted, { passive: true, once: true });
                    window.addEventListener('touchstart', markInteracted, { passive: true, once: true });
                    window.addEventListener('keydown', markInteracted, { passive: true, once: true });

                    const realignHash = () => {
                        if (userInteracted) return;
                        try {
                            const targetId = decodeURIComponent(window.location.hash.slice(1));
                            const targetEl = document.getElementById(targetId);
                            if (targetEl) {
                                targetEl.scrollIntoView({ behavior: 'auto', block: 'start' });
                            }
                        } catch (e) {}
                    };

                    if (document.fonts && document.fonts.ready) {
                        document.fonts.ready.then(realignHash);
                    }
                    window.addEventListener('load', realignHash, { once: true });
                }

                // 導覽列 Scrollspy（原生 scroll-target-group 同步 aria-current，舊瀏覽器降級為 IntersectionObserver）
                const navWrapper = document.querySelector('.nav-wrapper');
                const navLinks = Array.from(document.querySelectorAll('.nav-wrapper .nav-link'));
                if (navWrapper && navLinks.length > 0) {
                    const supportsScrollTargetGroup = typeof CSS !== 'undefined' && CSS.supports && CSS.supports('scroll-target-group', 'auto');
                    if (supportsScrollTargetGroup) {
                        const syncAriaCurrent = () => {
                            const activeLink = navWrapper.querySelector('.nav-link:target-current');
                            navLinks.forEach(link => {
                                link.setAttribute('aria-current', link === activeLink ? 'true' : 'false');
                            });
                        };
                        syncAriaCurrent();
                        document.addEventListener('scrollend', syncAriaCurrent, { passive: true });
                    } else if ('IntersectionObserver' in window) {
                        const linkById = new Map();
                        navLinks.forEach(link => {
                            const href = link.getAttribute('href') || '';
                            if (href.startsWith('#')) linkById.set(href.slice(1), link);
                        });
                        const trackedSections = Array.from(linkById.keys())
                            .map(id => document.getElementById(id))
                            .filter(Boolean);

                        const spyObserver = new IntersectionObserver(entries => {
                            entries.forEach(entry => {
                                if (!entry.isIntersecting) return;
                                const activeLink = linkById.get(entry.target.id);
                                navLinks.forEach(link => {
                                    const isActive = link === activeLink;
                                    link.classList.toggle('target-current', isActive);
                                    link.setAttribute('aria-current', isActive ? 'true' : 'false');
                                });
                            });
                        }, { rootMargin: '-20% 0px -65% 0px', threshold: 0 });

                        trackedSections.forEach(sec => spyObserver.observe(sec));
                    }

                    // 橫向導覽列邊緣淡出提示降級（不支援 animation-timeline: scroll() 時以 IntersectionObserver 控制）
                    const supportsScrollTimeline = typeof CSS !== 'undefined' && CSS.supports && CSS.supports('animation-timeline', 'scroll()');
                    if (!supportsScrollTimeline && 'IntersectionObserver' in window) {
                        const firstLink = navWrapper.firstElementChild;
                        const lastLink = navWrapper.lastElementChild;
                        if (firstLink && lastLink) {
                            const fadeObserver = new IntersectionObserver(entries => {
                                entries.forEach(entry => {
                                    if (entry.target === firstLink) {
                                        navWrapper.classList.toggle('more-start', entry.intersectionRatio < 1);
                                    } else if (entry.target === lastLink) {
                                        navWrapper.classList.toggle('more-end', entry.intersectionRatio < 1);
                                    }
                                });
                            }, { root: navWrapper, threshold: 1, rootMargin: '1px' });
                            fadeObserver.observe(firstLink);
                            fadeObserver.observe(lastLink);
                        }
                    }
                }
            });
        </script>
    </body>
    </html>
    """
    
    with open(HTML_PATH, 'w', encoding='utf-8') as f:
        f.write(html_content)
    print(f"Index HTML generated at {HTML_PATH}")


def generate_ai_html(data):
    """
    Generates a simplified, text/semantic-heavy HTML for LLM consumption.
    Ignores styling, JavaScript, or charts completely.
    """
    # 排除景氣循環複合分類，避免與各常規經濟分類的指標重複出現
    excluded_categories = {
        "榮景期指標 (Priority)",
        "衰退期指標 (Recession)",
        "復甦期指標 (Recovery)",
    }
    ai_categories = [cat for cat in CATEGORIES if cat not in excluded_categories]
    grouped = {cat: [] for cat in ai_categories}

    for item in data:
        cat = item['category']
        if cat in excluded_categories:
            continue
        grouped.setdefault(cat, []).append(item)

    # 同時計算 UTC 與 GMT+8（台灣時間），避免 AI 依據無時區標記的時間戳誤判資料延遲
    now_utc = datetime.now(timezone.utc)
    now_tw = now_utc.astimezone(timezone(timedelta(hours=8)))
    valid_dates = [
        item['date'] for item in data
        if item.get('category') not in excluded_categories
        and item.get('date') and item['date'] != 'N/A'
    ]
    latest_data_date = max(valid_dates) if valid_dates else 'N/A'

    # 複合衍生與非 FRED 外部指標標註真實組成成分或資料來源，避免 AI 誤判為單一 FRED 代碼
    composite_series_map = {
        'SOFR_IORB_SPREAD': 'SOFR_IORB_SPREAD (SOFR - IORB)',
        'NET_LIQUIDITY': 'NET_LIQUIDITY (WALCL - WTREGEN - RRPONTSYD)',
        'FEAR_GREED_INDEX': 'FEAR_GREED_INDEX (CNN)',
    }

    html_content = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>FRED 總體經濟數據 - AI Parsing Version</title>
</head>
<body>
    <main>
    <h1>FRED Macroeconomic Data (For AI Analysis)</h1>
    <p>Generated at: {now_utc.strftime('%Y-%m-%d %H:%M:%S')} (UTC) / {now_tw.strftime('%Y-%m-%d %H:%M:%S')} (GMT+8)</p>
    <p>Latest Data Date: {html.escape(latest_data_date, quote=True)}</p>
    <hr>
"""

    # 拆解為獨立 6 欄純文字結構，移除重複超連結並避免數值與發布日混雜
    html_content += """
<table border="1" cellpadding="5" cellspacing="0">
  <thead>
    <tr>
      <th>Series ID</th>
      <th>Indicator Name</th>
      <th>Latest Value</th>
      <th>18M Baseline</th>
      <th>Released Date</th>
      <th>Category</th>
    </tr>
  </thead>
  <tbody>
"""
    for cat in ai_categories:
        items = grouped[cat]
        if not items:
            continue

        for item in items:
            series_id_text = composite_series_map.get(item['id'], item['id'])
            raw_baseline = item.get('baseline_display_val', '') or ''
            if item.get('baseline_mode') == 'zero':
                baseline = '0 軸 (Zero Axis)'
            elif raw_baseline:
                baseline = f'{raw_baseline}'
            else:
                baseline = 'N/A'

            # 對所有儲存格內容進行 HTML 實體轉義（如 '<5 Weeks' -> '&lt;5 Weeks'、'&' -> '&amp;'）
            html_content += "    <tr>\n"
            html_content += f"      <td>{html.escape(series_id_text, quote=True)}</td>\n"
            html_content += f"      <td>{html.escape(item['name'], quote=True)}</td>\n"
            html_content += f"      <td>{html.escape(item['display_val'], quote=True)}</td>\n"
            html_content += f"      <td>{html.escape(baseline, quote=True)}</td>\n"
            html_content += f"      <td>{html.escape(item['date'], quote=True)}</td>\n"
            html_content += f"      <td>{html.escape(cat, quote=True)}</td>\n"
            html_content += "    </tr>\n"

    html_content += """
  </tbody>
</table>
</main>
</body>
</html>
"""
    with open(AI_HTML_PATH, 'w', encoding='utf-8') as f:
        f.write(html_content)
    print(f"AI simplified view generated at {AI_HTML_PATH}")


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        print(f"[警告] 找不到資料庫檔案 '{DB_PATH}'！請先執行 'python init_db.py' 去抓取歷史資料後再嘗試產生網頁。")
        sys.exit(1)
        
    print("Generating HTML dashboards...")
    ui_data = get_data_for_ui()
    market_indices = get_market_index_data()
    generate_html(ui_data, market_indices)
    generate_ai_html(ui_data)
    print("Generation complete!")
