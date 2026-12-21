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


TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')


def _render_template(template_name, context):
    """從 templates/ 目錄讀取 HTML 範本並替換 {{KEY}} 佔位符，避免於 Python 中內嵌大量 HTML/CSS/JS。"""
    template_path = os.path.join(TEMPLATES_DIR, template_name)
    with open(template_path, 'r', encoding='utf-8') as f:
        rendered = f.read()
    for key, value in context.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", str(value))
    return rendered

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


# 美股四大指數（FRED 官方日線代碼，對應 SPY / QQQ / DIA / IWM替代；預設顯示 QQQ 與 IWM替代）
MARKET_INDEX_SPECS = [
    {"id": "SP500",       "label": "S&P 500 (SPY)",       "color": "#58a6ff", "yAxisID": "y",  "hidden": True},
    {"id": "NASDAQ100",   "label": "Nasdaq 100 (QQQ)",    "color": "#a371f7", "yAxisID": "y2"},
    {"id": "DJIA",        "label": "道瓊工業 (DIA)",       "color": "#3fb950", "yAxisID": "y3", "hidden": True},
    {"id": "NASDAQNQUSS", "label": "美國小型股 (IWM替代)", "color": "#d29922", "yAxisID": "y4"},
]


def get_market_index_data():
    """從 SQLite 讀取美股四大指數（SP500、NASDAQ100、DJIA、NASDAQNQUSS）近 18 個月日線收盤價，對齊日期供多軸折線圖呈現。"""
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

    charts_config_json = []

    # ==========================================
    # 產生導航列連結 (Generate Navigation Links)
    # ==========================================
    nav_links = []
    # 根據使用者需求，從 "Labor Market" (CATEGORIES[3]) 開始每個大類做一個快速連結
    for cat in CATEGORIES[3:]:
        if grouped.get(cat):
            # 取得顯示名稱，並去掉括號部分以縮短導航標籤
            display_name = CAT_ZH.get(cat, cat).split(' (')[0]
            cat_anchor = f"cat-{cat.replace(' ', '-').replace('&', '').lower()}"
            nav_links.append(f'<a href="#{cat_anchor}" class="nav-link">{display_name}</a>')

    # ==========================================
    # 美股四大指數歷史趨勢（置於榮景期指標之前，仿造 combined.py 卡片）
    # ==========================================
    market_indices_section = ""
    if market_indices and market_indices.get("datasets"):
        market_indices_section = """
            <div class="composite-card">
                <h2 class="composite-card-title">美股四大指數歷史趨勢 (US Major Indices History)</h2>
                <div style="text-align: center; color: var(--text-muted); margin-bottom: 20px;">
                    過去 18 個月 S&amp;P 500 (SPY)、Nasdaq 100 (QQQ)、道瓊工業 (DIA) 與美國小型股 (IWM替代) 的動態變化（圖表上拖曳可量測區間）
                </div>
                <div class="history-chart-container">
                    <canvas id="market_indices_chart" role="img" aria-label="美股四大指數歷史趨勢圖"></canvas>
                </div>
            </div>
        """

    category_sections = []
    for cat in CATEGORIES:
        items = grouped[cat]
        if not items:
            continue

        cat_anchor = f"cat-{cat.replace(' ', '-').replace('&', '').lower()}"
        safe_cat_title = html.escape(CAT_ZH.get(cat, cat), quote=True)
        sec_parts = [f'<section id="{cat_anchor}" class="frequency-section" tabindex="-1"><h2 class="frequency-title">{safe_cat_title}</h2><div class="grid">']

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

            sec_parts.append(f"""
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
            """)
        sec_parts.append('</div></section>')
        category_sections.append(''.join(sec_parts))

    html_content = _render_template('index.html', {
        'LAST_UPDATED': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'NAV_LINKS': ''.join(nav_links),
        'MARKET_INDICES_SECTION': market_indices_section,
        'CATEGORY_SECTIONS': ''.join(category_sections),
        'COMBINED_HTML_PATH': COMBINED_HTML_PATH,
        'AI_HTML_PATH': AI_HTML_PATH,
        'CHARTS_CONFIG_JSON': _safe_json_for_script(charts_config_json),
        'MARKET_INDICES_JSON': _safe_json_for_script(market_indices),
    })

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

    table_rows = []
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
            table_rows.append(
                "    <tr>\n"
                f"      <td>{html.escape(series_id_text, quote=True)}</td>\n"
                f"      <td>{html.escape(item['name'], quote=True)}</td>\n"
                f"      <td>{html.escape(item['display_val'], quote=True)}</td>\n"
                f"      <td>{html.escape(baseline, quote=True)}</td>\n"
                f"      <td>{html.escape(item['date'], quote=True)}</td>\n"
                f"      <td>{html.escape(cat, quote=True)}</td>\n"
                "    </tr>\n"
            )

    html_content = _render_template('ai_view.html', {
        'GENERATED_AT_UTC': now_utc.strftime('%Y-%m-%d %H:%M:%S'),
        'GENERATED_AT_TW': now_tw.strftime('%Y-%m-%d %H:%M:%S'),
        'LATEST_DATA_DATE': html.escape(latest_data_date, quote=True),
        'TABLE_ROWS': ''.join(table_rows),
    })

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
