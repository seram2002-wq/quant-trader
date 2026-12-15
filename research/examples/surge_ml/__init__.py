"""급등주 비선형·머신러닝 시험 (docs/backtest_summary.md 34절)

scikit-learn·LightGBM이 필요한데 requirements에 없음 (시험용으로만 씀). 따로 설치:
    .venv\\Scripts\\python.exe -m pip install --target data\\research\\surge_ml\\libs scikit-learn lightgbm cloudpickle narwhals
    $env:PYTHONPATH = "data\\research\\surge_ml\\libs"

순서 (자료는 data/research/surge_ml/)
    python -m research.examples.surge_ml.dataset   data/research/surge_ml/data.pkl
    python -m research.examples.surge_ml.nonlinear data/research/surge_ml/data.pkl
    python -m research.examples.surge_ml.wf        data/research/surge_ml/data.pkl
    python -m research.examples.surge_ml.fixed     data/research/surge_ml/data.pkl
    python -m research.examples.surge_ml.years     data/research/surge_ml/data.pkl
"""
