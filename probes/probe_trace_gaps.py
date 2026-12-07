import sys, numpy as np, bpy
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; T = _ext.tracing
import _ext; t = _ext.core
S = __import__("os").environ["TTAI_DECALS"].rstrip("/") + "/"      # a folder with badge_surf_C.png (a flat-colour RGBA decal)
img = bpy.data.images.load(S + "badge_surf_C.png"); a = t.image_rgba(img)
def holes(m):                       # interior holes: flood fill of the background from the border, numpy only
    bg = ~m; seen = np.zeros_like(m); seen[0, :] = bg[0, :]; seen[-1, :] = bg[-1, :]; seen[:, 0] = bg[:, 0]; seen[:, -1] = bg[:, -1]
    while True:
        n = seen | (bg & (np.pad(seen, 1)[:-2, 1:-1] | np.pad(seen, 1)[2:, 1:-1] | np.pad(seen, 1)[1:-1, :-2] | np.pad(seen, 1)[1:-1, 2:]))
        if (n == seen).all(): break
        seen = n
    return int((bg & ~seen).sum())
for c in (0, 1, 2, 3):
    L = T.build_layers(a, "PALETTE", n_colors=5, close_px=c)
    print("RESULT close", c, "bottom-layer interior hole px", holes(L[0][0]), "solid px", int(L[0][0].sum()), flush=True)
print("RESULT pixel", [round(float(v) * 255) for v in a[512, 300]], "border-safe close:", int(T._close(np.ones((20, 20), bool), 2).sum()), flush=True)
m = T.image_to_mask(np.dstack([np.ones((10, 10, 3), np.float32), np.pad(np.ones((3, 3), np.float32), ((3, 4), (3, 4)))]), "LIGHT", 0.5); print("RESULT light ink px", int(m.sum()))
