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
    1. market_datasets：市場情緒與信用風險（S&P 500、貪婪指數、VIX 指標、CCC 級高收益債有效殖利率 BAMLH0A3HYCEY、見頂背離合成指標）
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
    # 貪婪指數 5 日交易日移動平均（僅供見頂背離指標平滑去噪使用，不影響原始貪婪指數曲線）
    FEAR_GREED_MA_DAYS = 5
    fear_greed_ma_values = []
    # 美國 CCC 級及以下高收益債有效殖利率 (ICE BofA CCC & Lower US High Yield Effective Yield, 單位: %)
    ccc_yield_values = []
    # BBB 與 HY 企業債信用利差 OAS (單位: %)，高於 18M 平均時單向往上疊加風險
    bbb_oas_values = []
    hy_oas_values = []
    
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
        
        # 獲取 貪婪指數 (Fear & Greed Index) 原始數值與 5 個交易日 MA
        fg_rows = get_as_of_data(cache, 'FEAR_GREED_INDEX', d_str, limit=FEAR_GREED_MA_DAYS)
        if fg_rows:
            fear_greed_values.append(float(fg_rows[0][1]))
            fear_greed_ma_values.append(sum(float(r[1]) for r in fg_rows) / len(fg_rows))
        else:
            fear_greed_values.append(None)
            fear_greed_ma_values.append(None)
        
        # 獲取 CCC 級及以下高收益債有效殖利率 (CCC High Yield Effective Yield) 原始數值 (%)
        ccc_data = get_as_of_data(cache, 'BAMLH0A3HYCEY', d_str, limit=1)
        ccc_yield_values.append(float(ccc_data[0][1]) if ccc_data else None)

        # 獲取 BBB 與 HY 企業債選擇權調整利差 (OAS, 單位: %)，僅於高於 18M 平均時單向往上疊加風險
        bbb_oas_data = get_as_of_data(cache, 'BAMLC0A4CBBB', d_str, limit=1)
        bbb_oas_values.append(float(bbb_oas_data[0][1]) if bbb_oas_data else None)

        hy_oas_data = get_as_of_data(cache, 'BAMLH0A0HYM2', d_str, limit=1)
        hy_oas_values.append(float(hy_oas_data[0][1]) if hy_oas_data else None)
        
        curr += timedelta(days=1)

    # 計算見頂背離合成指標（貪婪指數 MA5 + CCC 有效殖利率與 HY/BBB 利差單向正偏離平滑加速公式）：
    # 1. 當 CCC 有效殖利率 <= 18M 平均時：D = BAMLH0A3HYCEY - 18M平均（與原版完全一致，保留低檔表現）。
    # 2. 當 CCC 有效殖利率 >  18M 平均時（進入高點風險區）：
    #    D = (BAMLH0A3HYCEY - 18M平均) + max(0, HY_OAS - 18M平均) + max(0, BBB_OAS - 18M平均)
    # 3. 平滑加速懲罰（不設上限）：
    #    - D <= 1.0%（正常波動緩衝帶）：線性 10 * D，於 +1.0% 處精準切齊 +10 分
    #    - D > 1.0%（突破 +1.0% 警戒線後平滑加速）：10 * D + 1.5 * (D - 1.0)^2
    def _calc_mean(series):
        valid = [v for v in series if v is not None]
        return (sum(valid) / len(valid)) if valid else None

    ccc_yield_avg = _calc_mean(ccc_yield_values)
    hy_oas_avg = _calc_mean(hy_oas_values)
    bbb_oas_avg = _calc_mean(bbb_oas_values)

    top_divergence_values = []
    for fg_ma_val, ccc_val, hy_val, bbb_val in zip(
        fear_greed_ma_values, ccc_yield_values, hy_oas_values, bbb_oas_values
    ):
        if fg_ma_val is not None and ccc_val is not None and ccc_yield_avg is not None:
            diff = ccc_val - ccc_yield_avg
            # 僅於 CCC 有效殖利率突破 18M 平均（高點風險區）時，才單向疊加 HY / BBB 正偏離
            if ccc_val > ccc_yield_avg:
                if hy_val is not None and hy_oas_avg is not None:
                    diff += max(0.0, hy_val - hy_oas_avg)
                if bbb_val is not None and bbb_oas_avg is not None:
                    diff += max(0.0, bbb_val - bbb_oas_avg)

            if diff <= 1.0:
                credit_penalty = diff * 10.0
            else:
                credit_penalty = diff * 10.0 + 1.5 * ((diff - 1.0) ** 2)
            top_divergence_values.append(round(fg_ma_val + credit_penalty, 2))
        else:
            top_divergence_values.append(None)
        
    return {
        'labels': dates,
        'market_datasets': [
            {'label': 'S&P 500 (左軸)', 'data': sp500_values, 'borderColor': '#d29922', 'yAxisID': 'y'},
            {'label': '貪婪指數 (右軸1)', 'data': fear_greed_values, 'borderColor': '#f778ba', 'yAxisID': 'y2', 'hidden': True},
            {'label': 'CCC級高收益債有效殖利率 (右軸2)', 'data': ccc_yield_values, 'borderColor': '#a371f7', 'yAxisID': 'y3', 'unit': '%', 'hidden': True},
            {'label': f'見頂背離指標：貪婪MA{FEAR_GREED_MA_DAYS}+CCC殖利率與HY/BBB利差 (右軸1)', 'data': top_divergence_values, 'borderColor': '#39c5cf', 'yAxisID': 'y2', 'alertThreshold': 75}
        ],
        'macro_datasets': [
            {'label': 'Macro Index (宏觀)', 'data': macro_scores, 'borderColor': '#58a6ff', 'yAxisID': 'y'},
            {'label': 'Fast Index (快速)', 'data': fast_scores, 'borderColor': '#3fb950', 'yAxisID': 'y'},
            {'label': 'S&P 500 (右軸1)', 'data': sp500_values, 'borderColor': '#d29922', 'yAxisID': 'y2'},
            {'label': 'VIX 指標 (右軸2)', 'data': vix_values, 'borderColor': '#a371f7', 'yAxisID': 'y3', 'hidden': True}
        ]
    }

def generate_combined_html(grouped_data, composite_data=None, fast_composite_data=None, history_data=None):
    html_template = f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>FRED 綜合對比分析 (Comparative Analysis)</title>
        <meta name="referrer" content="strict-origin-when-cross-origin">
        <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js" defer crossorigin="anonymous" referrerpolicy="no-referrer"></script>
        <style>
            :root {{
                --bg-color: #0d1117;
                --surface-color: #161b22;
                --border-color: #30363d;
                --text-main: #c9d1d9;
                --text-muted: #8b949e;
                --accent: #58a6ff;
            }}
            body {{
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
                background-color: var(--bg-color);
                color: var(--text-main);
                margin: 0;
                padding: 40px 20px;
            }}
            .container {{ max-width: 1200px; margin: 0 auto; }}
            header {{ text-align: center; margin-bottom: 50px; }}
            h1 {{ color: #fff; margin-bottom: 10px; }}
            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(550px, 1fr));
                gap: 25px;
            }}
            .card {{
                background: var(--surface-color);
                border: 1px solid var(--border-color);
                border-radius: 12px;
                padding: 24px;
                display: flex;
                flex-direction: column;
            }}
            .card-title {{
                font-size: 1.1rem;
                font-weight: 600;
                margin-bottom: 20px;
                color: var(--accent);
            }}
            .chart-container {{ min-height: 300px; position: relative; }}
            .composite-card {{
                background: var(--surface-color);
                border: 1px solid var(--border-color);
                border-radius: 12px;
                padding: 24px;
                margin-bottom: 30px;
            }}
            .score-display {{
                font-size: 4rem;
                font-weight: bold;
                text-align: center;
                margin: 20px 0;
            }}
            .score-positive {{ color: #3fb950; }}
            .score-negative {{ color: #f85149; }}
            .score-neutral {{ color: #c9d1d9; }}
            .comp-table {{ width: 100%; border-collapse: collapse; margin-top: 20px; font-size: 0.9rem; }}
            .comp-table th, .comp-table td {{ padding: 10px; text-align: left; border-bottom: 1px solid var(--border-color); }}
            .comp-table th {{ color: var(--text-muted); }}
            .status-favorable {{ color: #3fb950; }}
            .status-unfavorable {{ color: #f85149; }}
            .status-neutral {{ color: var(--text-muted); }}
            :root {{
                color-scheme: dark;
            }}
            *, *::before, *::after {{
                box-sizing: border-box;
            }}
            .top-nav {{
                display: flex;
                justify-content: center;
                flex-wrap: wrap;
                gap: 12px;
                margin-top: 16px;
            }}
            .nav-btn {{
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 8px 16px;
                border-radius: 10px;
                background: var(--surface-color);
                border: 1px solid var(--border-color);
                color: var(--text-main);
                text-decoration: none;
                font-size: 0.9rem;
                font-weight: 600;
                transition: border-color 0.2s ease, color 0.2s ease, background-color 0.2s ease;
            }}
            .nav-btn:hover {{
                border-color: var(--accent);
                color: var(--accent);
                background: rgba(88, 166, 255, 0.1);
            }}
            .nav-btn:focus-visible,
            summary:focus-visible,
            .table-wrapper:focus-visible {{
                outline: 2px solid var(--accent);
                outline-offset: 2px;
            }}
            .grid {{
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 480px), 1fr));
                min-width: 0;
            }}
            .card, .composite-card {{
                min-width: 0;
                max-width: 100%;
            }}
            .card-deferred {{
                content-visibility: auto;
                contain-intrinsic-size: auto none auto 380px;
            }}
            h2.card-title {{
                margin-top: 0;
            }}
            .chart-container {{
                width: 100%;
                min-width: 0;
                overflow: hidden;
            }}
            .chart-container canvas {{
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
            .table-wrapper {{
                width: 100%;
                overflow-x: auto;
                -webkit-overflow-scrolling: touch;
                margin-top: 16px;
                border-radius: 8px;
            }}
            .comp-table {{
                min-width: 640px;
                margin-top: 0;
            }}
            @media (max-width: 768px) {{
                body {{
                    padding: 20px 14px;
                }}
                header {{
                    margin-bottom: 28px;
                }}
                .grid {{
                    grid-template-columns: 1fr;
                    gap: 16px;
                }}
                .card, .composite-card {{
                    padding: 16px;
                }}
                .score-display {{
                    font-size: 2.8rem;
                }}
                .chart-container {{
                    min-height: 250px;
                }}
                .history-chart-container {{
                    height: 300px !important;
                }}
            }}
            @media (prefers-reduced-motion: reduce) {{
                *, *::before, *::after {{
                    animation-duration: 0.01ms !important;
                    animation-iteration-count: 1 !important;
                    transition-duration: 0.01ms !important;
                    scroll-behavior: auto !important;
                }}
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <header>
                <h1>FRED 綜合對比分析</h1>
                <p style="color: var(--text-muted);">最後更新: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <nav class="top-nav" aria-label="頁面切換">
                    <a href="{HTML_PATH}" class="nav-btn">← 返回主儀表板</a>
                    <a href="{AI_HTML_PATH}" class="nav-btn">AI 專用精簡版</a>
                </nav>
            </header>
            <main>
    """

    def render_index_card(data, title, description):
        if not data: return ""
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
    html_template += f"""
        <details style="margin-bottom: 20px; border: 1px dashed var(--border-color); border-radius: 12px; padding: 10px;">
            <summary style="cursor: pointer; color: var(--text-muted); text-align: center; font-weight: bold;">
                ⚠️ 實驗性指標：快速經濟指標 & 經濟綜合指標 (目前數據不準確，點擊展開)
            </summary>
            <div style="margin-top: 20px;">
                {render_index_card(fast_composite_data, "快速經濟指標 (Fast Index)", "目前評分：+10 (完全樂觀) ~ -10 (完全悲觀) <br/> 基於日報(三日均線)與週報指標之即時反饋")}
                {render_index_card(composite_data, "經濟綜合指標 (Macro Index)", "目前評分：+10 (完全樂觀) ~ -10 (完全悲觀) <br/> 基於四大經濟板塊之月報/季報趨勢分析")}
            </div>
        </details>
    """

    if history_data:
        html_template += f"""
            <div class="composite-card">
                <h2 class="card-title">市場情緒與信用風險歷史趨勢 (Market Sentiment &amp; Credit Risk History)</h2>
                <div style="text-align: center; color: var(--text-muted); margin-bottom: 20px;">
                    過去 18 個月 S&amp;P 500、貪婪指數與 CCC 級高收益債有效殖利率的動態變化（見頂背離合成線採 CCC 有效殖利率＋HY / BBB 利差正偏離；圖表上拖曳可量測區間）
                </div>
                <div class="chart-container history-chart-container" style="height: 400px;">
                    <canvas id="market_sentiment_chart" role="img" aria-label="市場情緒與信用風險歷史趨勢圖"></canvas>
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

    html_template += """
            <div class="grid">
    """
    
    for g_idx, g in enumerate(grouped_data):
        safe_group_name = html.escape(str(g['name']), quote=True)
        # 僅對首屏以下之卡片啟用 content-visibility: auto，避免延遲首屏渲染
        card_cls = "card card-deferred" if g_idx >= 2 else "card"
        html_template += f"""
                <div class="{card_cls}">
                    <h2 class="card-title">{safe_group_name}</h2>
                    <div class="chart-container">
                        <canvas id="{g['chart_id']}" role="img" aria-label="{safe_group_name} 趨勢對比圖"></canvas>
                    </div>
                </div>
        """
        
    html_template += """
            </div>
            </main>
        </div>
        <script>
            document.addEventListener('DOMContentLoaded', function() {
                if (typeof Chart === 'undefined') return;

                // 共用工具：圖內浮動卡片 + 漲跌變色選取帶（全頁面圖表共用，免外部 DOM）
                const rangeControllers = [];
                const fmtSign = (v, d = 2) => (v > 0 ? '+' : '') + v.toFixed(d);
                const shortLabel = (s) => {
                    const raw = String(s || '');
                    if (raw.includes('見頂背離指標')) return '見頂背離指標';
                    if (raw.includes('CCC級高收益債有效殖利率')) return 'CCC 有效殖利率';
                    if (raw.includes('S&P 500')) return 'S&P 500';
                    return raw.replace(/\\s*\\([^)]*\\)\\s*/g, '').trim() || raw;
                };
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

                function createRangeMeasure(canvasEl, rawDatasets) {
                    const cardEl = document.createElement('div');
                    cardEl.className = 'range-float-card';
                    if (canvasEl.parentNode) canvasEl.parentNode.appendChild(cardEl);

                    const st = { chart: null, down: false, drag: false, active: false, downX: 0, p0: 0, i0: 0, i1: 0 };
                    const clear = () => {
                        st.down = st.drag = st.active = false;
                        cardEl.style.display = 'none';
                        if (st.chart) st.chart.draw();
                    };
                    const getIdx = (clientX) => {
                        const c = st.chart, a = c && c.chartArea, x = c && c.scales && c.scales.x;
                        if (!a || !x) return null;
                        const relX = clientX - canvasEl.getBoundingClientRect().left;
                        const idx = Math.round(Number(x.getValueForPixel(Math.max(a.left, Math.min(a.right, relX)))));
                        return Number.isFinite(idx) ? Math.max(0, Math.min(c.data.labels.length - 1, idx)) : null;
                    };
                    const inArea = (clientX, clientY) => {
                        const a = st.chart && st.chart.chartArea;
                        if (!a) return false;
                        const r = canvasEl.getBoundingClientRect();
                        const x = clientX - r.left, y = clientY - r.top;
                        return x >= a.left && x <= a.right && y >= a.top && y <= a.bottom;
                    };

                    const plugin = {
                        id: 'rangeMeasureFloat',
                        afterDatasetsDraw: (chart) => {
                            if (!st.active) { cardEl.style.display = 'none'; return; }
                            const xScale = chart.scales.x, area = chart.chartArea;
                            const lo = Math.min(st.i0, st.i1), hi = Math.max(st.i0, st.i1);
                            const x1 = Math.max(area.left, Math.min(area.right, xScale.getPixelForValue(lo)));
                            const x2 = Math.max(area.left, Math.min(area.right, xScale.getPixelForValue(hi)));

                            // 蒐集可見曲線統計，並以 S&P 500（或第一條可見線）決定漲跌主題色
                            const rows = [];
                            let primaryDiff = 0, primaryFound = false;
                            chart.data.datasets.forEach((ds, idx) => {
                                if (!chart.isDatasetVisible(idx)) return;
                                const raw = (rawDatasets && rawDatasets[idx]) || ds;
                                const bnd = getValidBounds(ds.data, lo, hi);
                                if (!bnd) return;
                                const diff = bnd.v1 - bnd.v0;
                                const isSP = /S&P\\s*500/i.test(String(raw.label || ''));
                                if (isSP || !primaryFound) { primaryDiff = diff; primaryFound = true; }

                                const dec = Number.isInteger(raw.decimals) ? raw.decimals : 2;
                                const fmtVal = (v) => raw.format ? raw.format.replace('{value}', v.toFixed(dec)) : (v.toFixed(dec) + (raw.unit || ''));
                                const isRate = raw.unit === '%' || (typeof raw.format === 'string' && raw.format.includes('%'));
                                const isPct = !isRate && (Boolean(raw.format) || /S&P\\s*500|VIX/i.test(String(raw.label || '')));

                                let deltaStr = fmtSign(diff, dec);
                                if (isRate) deltaStr = fmtSign(diff, dec) + '% / ' + (diff > 0 ? '+' : '') + Math.round(diff * 100) + ' bps';
                                else if (isPct && Math.abs(bnd.v0) > 1e-9) deltaStr = fmtSign((diff / Math.abs(bnd.v0)) * 100, 2) + '%';

                                rows.push({
                                    name: shortLabel(raw.label),
                                    deltaStr,
                                    rangeStr: fmtVal(bnd.v0) + ' → ' + fmtVal(bnd.v1),
                                    color: diff > 1e-9 ? '#3fb950' : (diff < -1e-9 ? '#f85149' : '#c9d1d9')
                                });
                            });

                            const theme = primaryDiff > 1e-9
                                ? { stroke: '#3fb950', fill: 'rgba(63, 185, 80, 0.14)' }
                                : (primaryDiff < -1e-9
                                    ? { stroke: '#f85149', fill: 'rgba(248, 81, 73, 0.14)' }
                                    : { stroke: '#58a6ff', fill: 'rgba(88, 166, 255, 0.14)' });

                            // 繪製漲跌變色選取帶與起訖虛線
                            const ctx = chart.ctx;
                            ctx.save();
                            ctx.fillStyle = theme.fill;
                            ctx.fillRect(Math.min(x1, x2), area.top, Math.max(1, Math.abs(x2 - x1)), area.bottom - area.top);
                            ctx.strokeStyle = theme.stroke;
                            ctx.lineWidth = 1.5;
                            ctx.setLineDash([4, 4]);
                            [x1, x2].forEach(px => { ctx.beginPath(); ctx.moveTo(px, area.top); ctx.lineTo(px, area.bottom); ctx.stroke(); });
                            ctx.restore();

                            // 更新圖內浮動卡片內容與定位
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

                    const bind = (chart) => {
                        st.chart = chart;
                        canvasEl.addEventListener('pointerdown', (e) => {
                            if ((e.pointerType === 'mouse' && e.button !== 0) || !inArea(e.clientX, e.clientY)) return;
                            const idx = getIdx(e.clientX);
                            if (idx === null) return;
                            st.down = true; st.drag = false; st.downX = e.clientX; st.p0 = idx;
                            try { canvasEl.setPointerCapture(e.pointerId); } catch (_) {}
                        });
                        canvasEl.addEventListener('pointermove', (e) => {
                            if (!st.down) return;
                            if (!st.drag && Math.abs(e.clientX - st.downX) > 4) { st.drag = true; st.active = true; st.i0 = st.p0; }
                            if (!st.drag) return;
                            const idx = getIdx(e.clientX);
                            if (idx !== null) { st.i1 = idx; chart.draw(); }
                        });
                        const end = (e) => {
                            if (!st.down) return;
                            const wasDrag = st.drag;
                            st.down = st.drag = false;
                            try { canvasEl.releasePointerCapture(e.pointerId); } catch (_) {}
                            if ((!wasDrag && st.active && inArea(e.clientX, e.clientY)) || (wasDrag && st.i0 === st.i1)) clear();
                        };
                        canvasEl.addEventListener('pointerup', end);
                        canvasEl.addEventListener('pointercancel', end);
                    };

                    const ctrl = { plugin, bind, clear };
                    rangeControllers.push(ctrl);
                    return ctrl;
                }
                document.addEventListener('keydown', (e) => { if (e.key === 'Escape') rangeControllers.forEach(c => c.clear()); });

                // 1. 渲染兩張歷史趨勢圖（市場情緒與信用風險 / 宏觀與快速經濟情緒）
                (function() {
                    const historyData = """ + _safe_json_for_script(history_data, allow_nan=False) + """;
                    if (!historyData) return;

                    const formatDatasets = (datasets) => (datasets || []).map(ds => {
                        const newDs = Object.assign({}, ds);
                        newDs.borderWidth = 2;
                        newDs.pointRadius = 0;
                        newDs.pointHoverRadius = 5;
                        newDs.tension = 0.2;
                        // 若設定高低門檻（> 75 亮紅加粗警示、< 25 亮綠加粗低檔機會），動態切換區段樣式
                        if (typeof newDs.alertThreshold === 'number' || typeof newDs.lowThreshold === 'number') {
                            const highTh = newDs.alertThreshold;
                            const lowTh = newDs.lowThreshold;
                            newDs.segment = {
                                borderColor: ctx => {
                                    const y0 = ctx.p0.parsed.y;
                                    const y1 = ctx.p1.parsed.y;
                                    if (typeof highTh === 'number' && (y0 > highTh || y1 > highTh)) return '#ff3b30';
                                    if (typeof lowTh === 'number' && (y0 < lowTh || y1 < lowTh)) return '#3fb950';
                                    return newDs.borderColor;
                                },
                                borderWidth: ctx => {
                                    const y0 = ctx.p0.parsed.y;
                                    const y1 = ctx.p1.parsed.y;
                                    if (typeof highTh === 'number' && (y0 > highTh || y1 > highTh)) return 4;
                                    if (typeof lowTh === 'number' && (y0 < lowTh || y1 < lowTh)) return 4;
                                    return 2;
                                }
                            };
                        }
                        return newDs;
                    });

                    // 圖表 1：市場情緒與信用風險（S&P 500 + 貪婪指數 + CCC 級有效殖利率 + 見頂背離）
                    const y2ThresholdLines = {
                        id: 'y2ThresholdLines',
                        afterDatasetsDraw: function(chart) {
                            const y2 = chart.scales && chart.scales.y2;
                            const area = chart.chartArea;
                            if (!y2 || !area) return;
                            const ctx = chart.ctx;
                            ctx.save();
                            ctx.lineWidth = 1.5;
                            ctx.setLineDash([6, 4]);
                            ctx.font = '600 11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                            ctx.textAlign = 'right';
                            ctx.textBaseline = 'bottom';
                            const lines = [
                                { val: 75, stroke: 'rgba(248, 81, 73, 0.75)', fill: 'rgba(248, 81, 73, 0.9)' },
                                { val: 25, stroke: 'rgba(63, 185, 80, 0.75)', fill: 'rgba(63, 185, 80, 0.9)' }
                            ];
                            lines.forEach(line => {
                                const yPos = y2.getPixelForValue(line.val);
                                if (yPos >= area.top && yPos <= area.bottom) {
                                    ctx.strokeStyle = line.stroke;
                                    ctx.fillStyle = line.fill;
                                    ctx.beginPath();
                                    ctx.moveTo(area.left, yPos);
                                    ctx.lineTo(area.right, yPos);
                                    ctx.stroke();
                                    ctx.fillText(String(line.val), area.right - 4, yPos - 3);
                                }
                            });
                            ctx.restore();
                        }
                    };

                    const marketCtx = document.getElementById('market_sentiment_chart');
                    if (marketCtx && Array.isArray(historyData.market_datasets)) {
                        const marketRange = createRangeMeasure(marketCtx, historyData.market_datasets);
                        const marketChart = new Chart(marketCtx, {
                            type: 'line',
                            plugins: [y2ThresholdLines, marketRange.plugin],
                            data: {
                                labels: historyData.labels,
                                datasets: formatDatasets(historyData.market_datasets)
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
                                                const ds = historyData.market_datasets[context.datasetIndex];
                                                const val = context.parsed.y;
                                                if (val === null || Number.isNaN(val)) return ds.label + ': N/A';
                                                const unit = ds.unit || '';
                                                return ds.label + ': ' + val.toFixed(2) + unit;
                                            }
                                        }
                                    }
                                },
                                scales: {
                                    x: { ticks: { color: '#8b949e', maxRotation: 45, minRotation: 45 }, grid: { display: false } },
                                    y: {
                                        type: 'linear', position: 'left',
                                        title: { display: true, text: 'S&P 500 Index', color: '#d29922' },
                                        ticks: { color: '#d29922' },
                                        grid: { color: '#30363d' }
                                    },
                                    y2: {
                                        type: 'linear', position: 'right',
                                        display: true,
                                        title: { display: true, text: '貪婪指數 / 見頂背離', color: '#f778ba' },
                                        ticks: { color: '#f778ba' },
                                        grid: { display: false },
                                        suggestedMin: 0, suggestedMax: 100
                                    },
                                    y3: {
                                        type: 'linear', position: 'right',
                                        title: { display: true, text: 'CCC級有效殖利率 (%)', color: '#a371f7' },
                                        ticks: { color: '#a371f7' },
                                        grid: { display: false },
                                        suggestedMin: 6, suggestedMax: 20
                                    }
                                }
                            }
                        });
                        marketRange.bind(marketChart);
                    }

                    // 圖表 2：經濟情緒歷史趨勢（Macro Index + Fast Index + S&P 500 + VIX）
                    const macroCtx = document.getElementById('macro_sentiment_chart');
                    if (macroCtx && Array.isArray(historyData.macro_datasets)) {
                        const macroRange = createRangeMeasure(macroCtx, historyData.macro_datasets);
                        const macroChart = new Chart(macroCtx, {
                            type: 'line',
                            plugins: [macroRange.plugin],
                            data: {
                                labels: historyData.labels,
                                datasets: formatDatasets(historyData.macro_datasets)
                            },
                            options: {
                                responsive: true,
                                maintainAspectRatio: false,
                                interaction: { mode: 'index', intersect: false },
                                plugins: {
                                    legend: { labels: { color: '#c9d1d9' } },
                                    tooltip: {
                                        backgroundColor: 'rgba(22, 27, 34, 0.9)',
                                        bodyColor: '#c9d1d9'
                                    }
                                },
                                scales: {
                                    x: { ticks: { color: '#8b949e', maxRotation: 45, minRotation: 45 }, grid: { display: false } },
                                    y: {
                                        type: 'linear', position: 'left',
                                        title: { display: true, text: '情緒指標分數', color: '#8b949e' },
                                        ticks: { color: '#8b949e' },
                                        grid: { color: '#30363d' },
                                        min: -10, max: 10
                                    },
                                    y2: {
                                        type: 'linear', position: 'right',
                                        title: { display: true, text: 'S&P 500 Index', color: '#d29922' },
                                        ticks: { color: '#d29922' },
                                        grid: { display: false }
                                    },
                                    y3: {
                                        type: 'linear', position: 'right',
                                        title: { display: true, text: 'VIX 指標', color: '#a371f7' },
                                        ticks: { color: '#a371f7' },
                                        grid: { display: false }
                                    }
                                }
                            }
                        });
                        macroRange.bind(macroChart);
                    }
                })();

                // 2. 延遲渲染各版塊詳細圖表（進入視口附近才初始化，降低首屏阻塞）
                (function() {
                    const config = """ + _safe_json_for_script(grouped_data, allow_nan=False) + """;
                    if (!config || !Array.isArray(config)) return;

                    const configById = new Map();
                    config.forEach(group => configById.set(group.chart_id, group));

                    function renderGroupChart(group) {
                        const ctx = document.getElementById(group.chart_id);
                        if (!ctx || ctx.dataset.rendered) return;
                        ctx.dataset.rendered = '1';

                        const groupRange = createRangeMeasure(ctx, group.datasets);
                        const groupChart = new Chart(ctx, {
                            type: 'line',
                            plugins: [groupRange.plugin],
                            data: {
                                labels: group.labels,
                                datasets: group.datasets.map(ds => ({
                                    label: ds.label,
                                    data: ds.data,
                                    borderColor: ds.borderColor,
                                    backgroundColor: 'transparent',
                                    borderWidth: group.labels.length > 50 ? 2 : 3,
                                    pointRadius: group.labels.length > 50 ? 0 : 2,
                                    pointHoverRadius: 4,
                                    tension: 0.3,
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
                                                const ds = group.datasets[context.datasetIndex];
                                                const val = context.parsed.y;
                                                if (val === null) return ds.label + ': N/A';
                                                return ds.label + ': ' + ds.format.replace('{value}', val.toFixed(ds.decimals));
                                            }
                                        }
                                    }
                                },
                                scales: {
                                    x: { ticks: { color: '#8b949e' }, grid: { display: false } },
                                    y: { ticks: { color: '#8b949e' }, grid: { color: '#30363d' } }
                                }
                            }
                        });
                        groupRange.bind(groupChart);
                    }

                    if ('IntersectionObserver' in window) {
                        const observer = new IntersectionObserver(entries => {
                            entries.forEach(entry => {
                                if (!entry.isIntersecting) return;
                                const group = configById.get(entry.target.id);
                                if (group) {
                                    renderGroupChart(group);
                                    observer.unobserve(entry.target);
                                }
                            });
                        }, { rootMargin: '200px 0px' });

                        config.forEach(group => {
                            const el = document.getElementById(group.chart_id);
                            if (el) observer.observe(el);
                        });
                    } else {
                        config.forEach(renderGroupChart);
                    }
                })();
            });
        </script>
    </body>
    </html>
    """
    
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        f.write(html_template)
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
