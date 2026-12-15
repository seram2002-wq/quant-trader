"""35절 월 단위 LightGBM + 업종 상한 — 2026-12-15

    python -m research.examples.monthly_lgbm_sector [점수 pickle (없으면 다시 계산)]

왜: 35절 검증 구간 낙폭 −46%가 코로나 폭락 때 보유 20종목 중 금융 11개 쏠림에서 나옴.
바꾼 것 하나 (실행 전 확정): 같은 업종 최대 4종목 (`backtest(sector_cap=4)`). 점수·학습·나머지 매매는 35절 그대로
판정 (실행 전 확정): README 채택 기준(`evaluate.judge`). 다만 2020 ~ 2024는 35절에서 이미 봤으므로
    탐색 2012 ~ 2019 통과가 이 후보의 조건이고, 검증 구간 결과는 참고. 최종 확인은 2025 이후 봉인 구간에서 한 번 (사용자 승인 뒤 final=True)
"""
import sys

import pandas as pd

from research.data import load_panel
from research.evaluate import VALID, judge
from research.examples.monthly_lgbm import features, score_of

CAP = 4


def main():
    p = load_panel('2010-01-01', VALID[1])
    if len(sys.argv) > 1:
        score = pd.read_pickle(sys.argv[1])
        p.add_krx()
    else:
        score = score_of(p, features(p))
    judge(p, score, name=f'월 단위 LightGBM + 업종 최대 {CAP}종목', sector_cap=CAP)


if __name__ == '__main__':
    main()
