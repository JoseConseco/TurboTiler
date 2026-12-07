import sys, numpy as np; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; t = _ext.core
a = np.zeros((1024, 1024, 4), np.float32); a[300:420, 200:500] = (1, .5, 0, 1)      # small 300x120 artwork off-centre
o = t.fit_decal(a); ys, xs = np.where(o[..., 3] > .08)
print("RESULT bbox y", ys.min(), ys.max(), "x", xs.min(), xs.max(), "colour", o[ys.mean().astype(int), xs.mean().astype(int)], "empty ->", t.fit_decal(np.zeros_like(a)).sum())
