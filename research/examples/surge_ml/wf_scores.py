import os
import numpy as np


def get(y, data_path):
    path = data_path.replace('data.pkl', f'score_{y}.npy')
    if not os.path.exists(path):
        import sys
        sys.argv = ['wf', data_path]
        from research.examples.surge_ml import wf  # noqa: F401  (wf가 고른 쪽만 저장하므로 y5는 직접 계산)
        np.save(path, wf.cache[y])
    return np.load(path)
