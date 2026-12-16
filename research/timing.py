"""시장 비중 조절 도우미 (37절에서 옮김, LightGBM 없이 불러오도록) — 2026-12-16"""
import numpy as np
import pandas as pd

COST = 0.0033            # 비중이 바뀐 몫에 매기는 왕복 비용 전부 (보수적)
# shortcut: 현금 이자를 연 2% 고정(2012 ~ 2024 한국은행 기준금리 평균 근처)으로 둠, 금리가 크게 다른 구간만 볼 땐 실제 CD 금리로 바꿀 것
CASH = 0.02


def exposure(kospi):
    """전날 코스피 종가가 120일 평균 아래면 0.5, 아니면 1.0"""
    return pd.Series(np.where(kospi < kospi.rolling(120).mean(), 0.5, 1.0), index=kospi.index).shift(1).fillna(1.0)


def overlay(eq, w, cash=0.0):
    """자산 곡선 eq에 날마다 비중 w를 씌움. 남는 (1 − w)는 연 cash 이자 (거래일 252일로 나눔)"""
    r = eq.pct_change().fillna(0)
    w = w.reindex(eq.index)
    out = (1 + w * r + (1 - w) * cash / 252 - w.diff().abs().fillna(0) * COST).cumprod()
    return out * eq.iloc[0]


def self_check():
    eq = pd.Series([100, 110, 99, 99.0])
    w = pd.Series([1, 1, 0.5, 0.5])
    o = overlay(eq, w)
    assert abs(o.iloc[1] - 110) < 1e-9 and abs(o.iloc[2] / o.iloc[1] - (1 - 0.05 - 0.5 * COST)) < 1e-9, o.tolist()
    o2 = overlay(eq, w, cash=0.0252)
    assert abs(o2.iloc[3] / o2.iloc[2] - (1 + 0.5 * 0.0001)) < 1e-12


self_check()
