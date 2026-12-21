import html
import sqlite3
import json
import os
from datetime import datetime
from config import DB_PATH, INDICATORS, CHART_GROUPS, MACRO_SCORE_MODEL, FAST_MACRO_SCORE_MODEL, COMBINED_HTML_PATH, HTML_PATH, AI_HTML_PATH, FAST_SCORE_TIERS, MACRO_SCORE_TIERS


def _safe_json_for_script(obj, allow_nan=False):
    """將物件序列化為可安全內嵌於 <script> 的緊湊 JSON，轉義特殊字元以防止標籤提早閉合。"""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=allow_nan)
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
from datetime import timedelta
import bisect

# ==========================================
# 綜合對比分析腳本 (Standalone Comparative Analysis)
# ==========================================

OUTPUT_PATH = COMBINED_HTML_PATH

def get_grouped_data():
    conn = sqlite3.connect(DB_PATH)
    grouped_data = []
    
    # Create a lookup for indicator metadata
    meta = {item['id']: item for item in INDICATORS}
    meta['FED_INTEREST_TO_RECEIPTS_RATIO'] = {
        "id": "FED_INTEREST_TO_RECEIPTS_RATIO",
        "name": "聯邦利息支出佔收入比 (Federal Interest to Receipts Ratio)",
        "freq": "Quarterly",
        "category": "Liquidity & Money Supply",
        "units": "lin",
        "format": "{value}%",
        "points": 24,
        "true_freq": "quarterly",
        "scale": 1,
        "decimals": 2
    }
    
    for g_idx, group in enumerate(CHART_GROUPS):
        members = group['members']
        combined_history = {} # date -> {series_id: value}
        
        for mid in members:
            # Special handling for NET_LIQUIDITY synthesis
            if mid == 'NET_LIQUIDITY':
                # Net Liquidity = WALCL - TGA - RRP
                components = ['WALCL', 'WTREGEN', 'RRPONTSYD']
                comp_vals = {}
                for cid in components:
                    c = conn.cursor()
                    c.execute("SELECT value, date FROM observations WHERE series_id=? AND date >= date('now', '-18 months') ORDER BY date ASC", (cid,))
                    comp_vals[cid] = {r[1]: float(r[0]) for r in c.fetchall()}
                
                # Use WALCL dates as base
                for d in comp_vals.get('WALCL', {}).keys():
                    try:
                        v_assets = comp_vals['WALCL'][d]
                        # Find nearest TGA/RRP
                        v_tga = comp_vals.get('WTREGEN', {}).get(d)
                        v_rrp = comp_vals.get('RRPONTSYD', {}).get(d)
                        
                        if v_tga is None:
                            d_list = [dt for dt in comp_vals.get('WTREGEN', {}).keys() if dt <= d]
                            if d_list: v_tga = comp_vals['WTREGEN'][max(d_list)]
                        if v_rrp is None:
                            d_list = [dt for dt in comp_vals.get('RRPONTSYD', {}).keys() if dt <= d]
                            if d_list: v_rrp = comp_vals['RRPONTSYD'][max(d_list)]
                        
                        if v_assets and v_tga is not None and v_rrp is not None:
                            if d not in combined_history: combined_history[d] = {}
                            # Formula (T) = A(M)/1M - T(M)/1M - R(B)/1K
                            combined_history[d][mid] = (v_assets / 1000000.0) - (v_tga / 1000000.0) - (v_rrp / 1000.0)
                    except:
                        pass
                continue

            c = conn.cursor()
            c.execute("SELECT value, date FROM observations WHERE series_id=? AND date >= date('now', '-18 months') ORDER BY date ASC", (mid,))
            for val, date in c.fetchall():
                if date not in combined_history:
                    combined_history[date] = {}
                try:
                    combined_history[date][mid] = float(val) / meta.get(mid, {}).get('scale', 1)
                except:
                    pass
        
        # Sort dates
        sorted_dates = sorted(combined_history.keys())
            
        # Check for magnitude consistency (e.g., mixing K and M)
        formats = [meta.get(mid, {}).get('format', '') for mid in members]
        has_k = any('K' in f for f in formats)
        has_m = any('M' in f for f in formats)
        unify_to_m = has_k and has_m # If mixed, unify all K to M for this chart
        
        datasets = []
        colors = ['#58a6ff', '#3fb950', '#a371f7', '#d29922', '#f85149']
        
        for m_idx, mid in enumerate(members):
            data_points = []
            m_meta = meta.get(mid, {})
            
            # Base metadata
            name = m_meta.get('name', mid).split(' (')[0]
            fmt = m_meta.get('format', '{value}')
            decimals = m_meta.get('decimals', 2)
            scale_adjust = 1.0
            
            # Apply dynamic conversion if needed
            if unify_to_m and 'K' in fmt:
                scale_adjust = 1000.0
                fmt = fmt.replace('K', 'M')
                decimals = 3
                name += " (M)" # Add unit suffix to legend to be clear
            
            for d in sorted_dates:
                val = combined_history[d].get(mid)
                if val is not None:
                    data_points.append(val / scale_adjust)
                else:
                    data_points.append(None)
            
            datasets.append({
                'label': name,
                'data': data_points,
                'borderColor': colors[m_idx % len(colors)],
                'format': fmt,
                'decimals': decimals
            })
            
        grouped_data.append({
            'name': group['name'],
            'chart_id': f"combined_chart_{g_idx}",
            'datasets': datasets,
            'labels': sorted_dates
        })
        
    conn.close()
    return grouped_data

# ==========================================
# 數據預處理 (Data Pre-processing for Backtesting)
# ==========================================

def get_all_obs_cache():
    """
    預取所有指標的歷史數據，提升回測效能。
    回傳: { series_id: [ (date, value), ... ] } (按日期升序)
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT series_id, date, value FROM observations ORDER BY date ASC")
    rows = c.fetchall()
    conn.close()
    
    cache = {}
    for sid, d, v in rows:
        if sid not in cache: cache[sid] = []
        try:
            cache[sid].append((d, float(v)))
        except: pass
    return cache

def get_as_of_data(cache, series_id, as_of_date, limit=2):
    """
    從快取中獲取指定日期之前的最新 N 筆數據。
    """
    if series_id not in cache: return []
    data = cache[series_id]
    
    # 使用 bisect 快速定位
    idx = bisect.bisect_right(data, (as_of_date, float('inf')))
    if idx == 0: return []
    
    # 擷取截點之前的數據並反轉（最新的在前面）
    return data[max(0, idx-limit):idx][::-1]

def get_net_liquidity_at(cache, as_of_date, limit=2):
    """
    合成 Point-in-Time 的市場淨流動性。
    Net Liq (T) = WALCL(M)/1M - TGA(M)/1M - RRP(B)/1K
    """
    results = {}
    for cid in ['WALCL', 'WTREGEN', 'RRPONTSYD']:
        rows = get_as_of_data(cache, cid, as_of_date, limit=limit)
        if rows: results[cid] = rows
    
    if len(results.get('WALCL', [])) < 1: return []
    
    history = []
    for i in range(min(limit, len(results['WALCL']))):
        try:
            v_a = results['WALCL'][i][1]
            d_a = results['WALCL'][i][0]
            # TGA/RRP 找最接近該資產負債表日期的數值
            v_t = get_as_of_data(cache, 'WTREGEN', d_a, limit=1)
            v_r = get_as_of_data(cache, 'RRPONTSYD', d_a, limit=1)
            
            if v_t and v_r:
                val = (v_a / 1000000.0) - (v_t[0][1] / 1000000.0) - (v_r[0][1] / 1000.0)
                history.append((d_a, val))
        except: pass
    return history

# ==========================================
# CORE SCORING LOGIC (Tiered Impact)
# ==========================================

def get_tiered_impact(delta, baseline_val, tiers, is_rate_or_spread=False):
    """
    根據變動幅度百分比或絕對值計算評分乘數與強度標籤。
    
    參數:
    - delta: 最新值與基準值的差額
    - baseline_val: 用於計算比例的基準值 (通常為前次值或均值)
    - tiers: config.py 中定義的階梯清單
    - is_rate_or_spread: 若為 True，則比較 limit_abs；否則比較 limit_pct
    
    回傳: (multiplier, label)
    """
    if not tiers:
        return 1.0, "顯著 (Significant)" if delta != 0 else "平穩 (Stable)"
    
    # 計算變動百分比 (絕對值) 防呆
    pct_change = (abs(delta) / abs(baseline_val)) * 100 if baseline_val else 0
    
    target_multiplier = 0.0
    target_label = "平穩 (Stable)"
    
    # 遍歷階梯找出符合的最高門檻
    # tiers 需預先按 limit 由小到大排序
    for tier in tiers:
        if is_rate_or_spread:
            meets_threshold = (abs(delta) >= tier.get('limit_abs', tier['limit_pct']))
        else:
            meets_threshold = (pct_change >= tier['limit_pct'])
            
        if meets_threshold:
            target_multiplier = tier['multiplier']
            target_label = tier['label']
        else:
            break
            
    return target_multiplier, target_label

def get_composite_index(as_of_date=None, cache=None):
    """
    計算綜合指標 (雙層權重架構)。
    若提供 as_of_date，則計算回測得分。
    """
    if as_of_date is None:
        as_of_date = datetime.now().strftime('%Y-%m-%d')
    
    if cache is None:
        cache = get_all_obs_cache()
    
    # 建構 meta_lookup
    meta_lookup = {item['id']: item for item in INDICATORS}
    
    total_final_score = 0
    details = []

    for cat_key, cat_data in MACRO_SCORE_MODEL.items():
        cat_name = cat_data.get("name", cat_key)
        cat_weight = cat_data.get("weight", 0)
        
        cat_earned_score = 0
        cat_max_weight = 0
        
        
        cat_details = []
        for ind_id, ind_info in cat_data["indicators"].items():
            meta = meta_lookup.get(ind_id, {})
            
            # Indicator Data Fetching
            if ind_id == 'NET_LIQUIDITY':
                rows = get_net_liquidity_at(cache, as_of_date, limit=2)
                if len(rows) < 2: continue
                latest_val, latest_date = rows[0][1], rows[0][0]
                prev_val, prev_date = rows[1][1], rows[1][0]
                meta = {"name": "市場淨流動性 (Net Liquidity)", "format": "{value}T", "decimals": 3}
            else:
                rows = get_as_of_data(cache, ind_id, as_of_date, limit=2)
                if len(rows) < 2: continue
                
                scale = meta.get('scale', 1)
                latest_val, latest_date = rows[0][1] / scale, rows[0][0]
                prev_val, prev_date = rows[1][1] / scale, rows[1][0]
            
            delta = latest_val - prev_val
            polarity = ind_info.get("polarity", "neutral")
            sub_weight = ind_info.get("sub_weight", 0)
            
            # 【自動化判定】：根據頻率自動切換階梯
            # 1. 預設使用宏觀階梯 (MACRO)
            # 2. 若為日/週報或淨流動性合成指標，套用高頻階梯 (FAST)
            tiers = MACRO_SCORE_TIERS
            if meta.get('true_freq') in ['daily', 'weekly'] or ind_id == 'NET_LIQUIDITY':
                tiers = FAST_SCORE_TIERS

            # 判定是否為率/利差/變動量指標 (使用絕對基點評估，避免趨近於 0 時的數學發散)
            is_rate_or_spread = (meta.get('units') in ['pch', 'pca']) or ('%' in meta.get('format', ''))
            
            # 獲取階梯乘數與標籤
            multiplier, intensity = get_tiered_impact(delta, prev_val, tiers, is_rate_or_spread)
            
            if sub_weight <= 0 or polarity == 'neutral' or multiplier == 0:
                status = 'no_change' if multiplier == 0 else 'neutral'
                score_change = 0
            else:
                cat_max_weight += sub_weight
                # 最終得分 = 子權重 * 階梯乘數 * 方向
                direction = 1 if (delta > 0 and polarity == 'positive') or (delta < 0 and polarity == 'negative') else -1
                score_change = sub_weight * multiplier * direction
                
                if direction == 1:
                    status = 'favorable'
                else:
                    status = 'unfavorable'
                    
            cat_earned_score += score_change
                
            cat_details.append({
                'category': cat_name,
                'cat_weight': cat_weight,
                'id': ind_id,
                'name': meta.get('name', ind_id),
                'latest_val': latest_val,
                'latest_date': latest_date,
                'prev_val': prev_val,
                'prev_date': prev_date,
                'delta': delta,
                'polarity': polarity,
                'status': status,
                'intensity': intensity,
                'multiplier': multiplier,
                'sub_weight': sub_weight,
                'score_change': score_change,
                'format': meta.get('format', '{value}'),
                'decimals': meta.get('decimals', 2)
            })
            
        if cat_max_weight > 0:
            cat_score_ratio = cat_earned_score / cat_max_weight
        else:
            cat_score_ratio = 0
            
        for d in cat_details:
            if cat_max_weight > 0:
                d['abs_points'] = (d['score_change'] / cat_max_weight) * cat_weight * 10
            else:
                d['abs_points'] = 0
            details.append(d)
            
        total_final_score += (cat_score_ratio * cat_weight) * 10

    return {
        'score': total_final_score,
        'details': details
    }

def get_fast_composite_index(as_of_date=None, cache=None):
    """
    針對高頻指標的快速評分模型 (Point-in-Time)。
    """
    if as_of_date is None:
        as_of_date = datetime.now().strftime('%Y-%m-%d')
    
    if cache is None:
        cache = get_all_obs_cache()

    meta_lookup = {item['id']: item for item in INDICATORS}
    
    total_final_score = 0
    details = []

    for cat_key, cat_data in FAST_MACRO_SCORE_MODEL.items():
        cat_name = cat_data.get("name", cat_key)
        cat_weight = cat_data.get("weight", 0)
        
        cat_earned_score = 0
        cat_max_weight = 0
        cat_details = []
        
        for ind_id, ind_info in cat_data["indicators"].items():
            meta = meta_lookup.get(ind_id, {})
            
            # 1. 處理虛擬合成指標: NET_LIQUIDITY
            if ind_id == 'NET_LIQUIDITY':
                rows = get_net_liquidity_at(cache, as_of_date, limit=2)
                if len(rows) < 2: continue
                latest_val, latest_date = rows[0][1], rows[0][0]
                baseline_val, compare_label = rows[1][1], "前次值"
                meta = {"name": "市場淨流動性 (Net Liquidity)", "format": "{value}T", "decimals": 3}
                
            else:
                true_freq = meta.get('true_freq', 'weekly')
                scale = meta.get('scale', 1)
                
                if true_freq == 'daily':
                    rows = get_as_of_data(cache, ind_id, as_of_date, limit=4)
                    if len(rows) < 4: continue
                    latest_val, latest_date = rows[0][1] / scale, rows[0][0]
                    baseline_val = sum(r[1] for r in rows[1:]) / (3 * scale)
                    compare_label = "3日均值"
                else:
                    rows = get_as_of_data(cache, ind_id, as_of_date, limit=2)
                    if len(rows) < 2: continue
                    latest_val, latest_date = rows[0][1] / scale, rows[0][0]
                    baseline_val, compare_label = rows[1][1] / scale, "前次值"
            
            polarity = ind_info.get("polarity", "neutral")
            sub_weight = ind_info.get("sub_weight", 0)
            delta = latest_val - baseline_val
            
            # 【自動化判定】：根據頻率自動切換階梯
            tiers = MACRO_SCORE_TIERS
            if meta.get('true_freq') in ['daily', 'weekly'] or ind_id == 'NET_LIQUIDITY':
                tiers = FAST_SCORE_TIERS
            
            # 判定是否為率/利差/變動量指標 (使用絕對基點評估，避免趨近於 0 時的數學發散)
            is_rate_or_spread = (meta.get('units') in ['pch', 'pca', 'chg']) or ('%' in meta.get('format', ''))
            
            # 獲取階梯乘數與標籤
            multiplier, intensity = get_tiered_impact(delta, baseline_val, tiers, is_rate_or_spread)
            
            if sub_weight <= 0 or polarity == 'neutral' or multiplier == 0:
                status = 'no_change' if multiplier == 0 else 'neutral'
                score_change = 0
            else:
                cat_max_weight += sub_weight
                # 最終得分 = 子權重 * 階梯乘數 * 方向
                direction = 1 if (delta > 0 and polarity == 'positive') or (delta < 0 and polarity == 'negative') else -1
                score_change = sub_weight * multiplier * direction
                
                if direction == 1:
                    status = 'favorable'
                else:
                    status = 'unfavorable'
            
            cat_earned_score += score_change
            
            cat_details.append({
                'category': cat_name,
                'cat_weight': cat_weight,
                'id': ind_id,
                'name': meta.get('name', ind_id),
                'latest_val': latest_val,
                'latest_date': latest_date,
                'baseline_val': baseline_val,
                'delta': delta,
                'compare_label': compare_label,
                'polarity': polarity,
                'status': status,
                'intensity': intensity, # 新增強度
                'multiplier': multiplier, # 新增乘數
                'sub_weight': sub_weight,
                'score_change': score_change,
                'format': meta.get('format', '{value}'),
                'decimals': meta.get('decimals', 2) # 傳遞小數位數
            })
            
        if cat_max_weight > 0:
            cat_score_ratio = cat_earned_score / cat_max_weight
        else:
            cat_score_ratio = 0
            
        for d in cat_details:
            if cat_max_weight > 0:
                d['abs_points'] = (d['score_change'] / cat_max_weight) * cat_weight * 10
            else:
                d['abs_points'] = 0
            details.append(d)
            
        total_final_score += (cat_score_ratio * cat_weight) * 10

    return {
        'score': total_final_score,
        'details': details
    }

def get_history_indices(days=540):
    """
    生成過去 18 個月的歷史趨勢序列，拆分為兩組圖表資料集：
    1. market_datasets：市場情緒（S&P 500、貪婪指數、VIX 指標）
    2. macro_datasets：自建經濟情緒模型（Macro Index 宏觀、Fast Index 快速、S&P 500）
    """
    cache = get_all_obs_cache()
    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)
    
    dates = []
    macro_scores = []
    fast_scores = []
    sp500_values = []
    vix_values = []
    fear_greed_values = []
    
    curr = start_date
    while curr <= end_date:
        d_str = curr.strftime('%Y-%m-%d')
        dates.append(d_str)
        
        # 計算該時點的得分
        macro_res = get_composite_index(as_of_date=d_str, cache=cache)
        fast_res = get_fast_composite_index(as_of_date=d_str, cache=cache)
        
        macro_scores.append(round(macro_res['score'], 2))
        fast_scores.append(round(fast_res['score'], 2))
        
        # 獲取 SP500 原始數值 (絕對價)
        sp_data = get_as_of_data(cache, 'SP500', d_str, limit=1)
        sp500_values.append(float(sp_data[0][1]) if sp_data else None)
        
        # 獲取 VIX 原始數值
        vix_data = get_as_of_data(cache, 'VIXCLS', d_str, limit=1)
        vix_values.append(float(vix_data[0][1]) if vix_data else None)
        
        # 獲取 貪婪指數 (Fear & Greed Index) 原始數值
        fg_data = get_as_of_data(cache, 'FEAR_GREED_INDEX', d_str, limit=1)
        fear_greed_values.append(float(fg_data[0][1]) if fg_data else None)
        
        curr += timedelta(days=1)
        
    return {
        'labels': dates,
        'market_datasets': [
            {'label': 'S&P 500 (左軸)', 'data': sp500_values, 'borderColor': '#d29922', 'yAxisID': 'y'},
            {'label': '貪婪指數 (右軸1)', 'data': fear_greed_values, 'borderColor': '#f778ba', 'yAxisID': 'y2', 'alertThreshold': 75, 'lowThreshold': 25},
            {'label': 'VIX 指標 (右軸2)', 'data': vix_values, 'borderColor': '#a371f7', 'yAxisID': 'y3', 'hidden': True}
        ],
        'macro_datasets': [
            {'label': 'Macro Index (宏觀)', 'data': macro_scores, 'borderColor': '#58a6ff', 'yAxisID': 'y'},
            {'label': 'Fast Index (快速)', 'data': fast_scores, 'borderColor': '#3fb950', 'yAxisID': 'y'},
            {'label': 'S&P 500 (右軸1)', 'data': sp500_values, 'borderColor': '#d29922', 'yAxisID': 'y2'},
            {'label': 'VIX 指標 (右軸2)', 'data': vix_values, 'borderColor': '#a371f7', 'yAxisID': 'y3', 'hidden': True}
        ]
    }

def generate_combined_html(grouped_data, composite_data=None, fast_composite_data=None, history_data=None):
    def render_index_card(data, title, description):
        if not data:
            return ""
        score_val = data['score']
        if score_val > 0:
            s_class = "score-positive"
        elif score_val < 0:
            s_class = "score-negative"
        else:
            s_class = "score-neutral"

        safe_title = html.escape(title, quote=True)
        card_html = f"""
            <div class="composite-card">
                <h2 class="card-title">{safe_title}</h2>
                <div style="text-align: center; color: var(--text-muted);">
                    {description}
                </div>
                <div class="score-display {s_class}">
                    {score_val:+.2f}
                </div>

                <details>
                    <summary style="cursor: pointer; color: var(--accent); margin-bottom: 10px;">展開詳細判定清單</summary>
                    <div class="table-wrapper" tabindex="0" role="region" aria-label="{safe_title} 詳細判定清單">
                        <table class="comp-table">
                            <thead>
                                <tr>
                                    <th>板塊分類</th>
                                    <th>指標名稱</th>
                                    <th>基準與對比</th>
                                    <th>最新數值</th>
                                    <th>變化</th>
                                    <th>判定狀態</th>
                                    <th>貢獻分數</th>
                                </tr>
                            </thead>
                            <tbody>
        """
        for row in data['details']:
            latest_date_str = row.get('latest_date', 'N/A')
            decimals = row.get('decimals', 2)
            f_latest = row['format'].replace('{value}', f"{row['latest_val']:.{decimals}f}") if row['latest_val'] is not None else 'N/A'
            f_delta = f"{row['delta']:+.{decimals}f}"

            # 兼容 Fast 指標與標準指標的基準顯示
            if 'compare_label' in row:
                base_val = row['baseline_val']
                label = row['compare_label']
            else:
                base_val = row.get('prev_val')
                label = "前次值"

            f_base = row['format'].replace('{value}', f"{base_val:.{decimals}f}") if base_val is not None else 'N/A'

            # 處理強度標籤
            intensity_str = f"({row['intensity'].split(' ')[0]}) " if row.get('intensity') and row['status'] in ['favorable', 'unfavorable'] else ""

            if row['status'] == 'favorable':
                st_text = f'🟢 {intensity_str}有利'; st_class = 'status-favorable'
            elif row['status'] == 'unfavorable':
                st_text = f'🔴 {intensity_str}不利'; st_class = 'status-unfavorable'
            elif row['status'] == 'neutral':
                st_text = '⚪ 不計分'; st_class = 'status-neutral'
            else:
                st_text = '➖ 無變化'; st_class = 'status-neutral'

            if row['status'] == 'no_change' or row['sub_weight'] <= 0:
                wt_text = "-"
            else:
                wt_text = f"<b style='color:var(--accent)'>{row['abs_points']:+.2f} 分</b><br/><small style='color:var(--text-muted)'>(板塊佔 {row['sub_weight']*100:.0f}%)</small>"

            card_html += f"""
                                <tr>
                                    <td><b style="color:var(--accent)">{html.escape(str(row['category']), quote=True)}</b><br/><small style="color:var(--text-muted)">({int(row['cat_weight']*100)}%)</small></td>
                                    <td>{html.escape(str(row['name']), quote=True)}</td>
                                    <td>{html.escape(str(f_base), quote=True)} <br/><small style="color:var(--text-muted)">({html.escape(str(label), quote=True)})</small></td>
                                    <td>{html.escape(str(f_latest), quote=True)} <br/><small style="color:var(--text-muted)">{html.escape(str(latest_date_str), quote=True)}</small></td>
                                    <td>{html.escape(str(f_delta), quote=True)}</td>
                                    <td class="{st_class}">{html.escape(st_text, quote=True)}</td>
                                    <td class="{st_class}">{wt_text}</td>
                                </tr>
            """
        card_html += """
                            </tbody>
                        </table>
                    </div>
                </details>
            </div>
        """
        return card_html

    # 先渲染快速指標，再渲染標準指標 (預設隱藏，因為還不準)
    experimental_section = f"""
        <details style="margin-bottom: 20px; border: 1px dashed var(--border-color); border-radius: 12px; padding: 10px;">
            <summary style="cursor: pointer; color: var(--text-muted); text-align: center; font-weight: bold;">
                ⚠️ 實驗性指標：快速經濟指標 &amp; 經濟綜合指標 (目前數據不準確，點擊展開)
            </summary>
            <div style="margin-top: 20px;">
                {render_index_card(fast_composite_data, "快速經濟指標 (Fast Index)", "目前評分：+10 (完全樂觀) ~ -10 (完全悲觀) <br/> 基於日報(三日均線)與週報指標之即時反饋")}
                {render_index_card(composite_data, "經濟綜合指標 (Macro Index)", "目前評分：+10 (完全樂觀) ~ -10 (完全悲觀) <br/> 基於四大經濟板塊之月報/季報趨勢分析")}
            </div>
        </details>
    """

    history_sections = ""
    if history_data:
        history_sections = """
            <div class="composite-card">
                <h2 class="card-title">市場情緒歷史趨勢 (Market Sentiment History)</h2>
                <div style="text-align: center; color: var(--text-muted); margin-bottom: 20px;">
                    過去 18 個月 S&amp;P 500、貪婪指數與 VIX 恐慌指數的動態變化（圖表上拖曳可量測區間）
                </div>
                <div class="chart-container history-chart-container" style="height: 400px;">
                    <canvas id="market_sentiment_chart" role="img" aria-label="市場情緒歷史趨勢圖"></canvas>
                </div>
            </div>
            <div class="composite-card">
                <h2 class="card-title">經濟情緒歷史趨勢 (Economic Sentiment History)</h2>
                <div style="text-align: center; color: var(--text-muted); margin-bottom: 20px;">
                    過去 18 個月 Macro Index (宏觀)、Fast Index (快速)、S&amp;P 500 與 VIX 的動態變化（圖表上拖曳可量測區間）
                </div>
                <div class="chart-container history-chart-container" style="height: 400px;">
                    <canvas id="macro_sentiment_chart" role="img" aria-label="經濟情緒歷史趨勢圖"></canvas>
                </div>
            </div>
        """

    group_cards = []
    for g_idx, g in enumerate(grouped_data):
        safe_group_name = html.escape(str(g['name']), quote=True)
        # 僅對首屏以下之卡片啟用 content-visibility: auto，避免延遲首屏渲染
        card_cls = "card card-deferred" if g_idx >= 2 else "card"
        group_cards.append(f"""
                <div class="{card_cls}">
                    <h2 class="card-title">{safe_group_name}</h2>
                    <div class="chart-container">
                        <canvas id="{g['chart_id']}" role="img" aria-label="{safe_group_name} 趨勢對比圖"></canvas>
                    </div>
                </div>
        """)

    html_output = _render_template('combined.html', {
        'LAST_UPDATED': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'HTML_PATH': HTML_PATH,
        'AI_HTML_PATH': AI_HTML_PATH,
        'EXPERIMENTAL_SECTION': experimental_section,
        'HISTORY_SECTIONS': history_sections,
        'GROUP_CARDS': ''.join(group_cards),
        'HISTORY_DATA_JSON': _safe_json_for_script(history_data, allow_nan=False),
        'GROUPED_DATA_JSON': _safe_json_for_script(grouped_data, allow_nan=False),
    })

    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        f.write(html_output)
    print(f"Combined analysis board generated at {OUTPUT_PATH}")

if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        print(f"Database {DB_PATH} not found.")
    else:
        print("Fetching grouped data...")
        data = get_grouped_data()
        print("Calculating composite index...")
        comp_macro = get_composite_index()
        print("Calculating fast index...")
        comp_fast = get_fast_composite_index()
        print("Generating historical timeline (this may take a moment)...")
        history_data = get_history_indices(days=547)
        print(f"Generating {OUTPUT_PATH}...")
        generate_combined_html(data, composite_data=comp_macro, fast_composite_data=comp_fast, history_data=history_data)
        print("Done!")
