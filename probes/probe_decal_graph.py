import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; t = _ext.core
for ref in (None, "x.png"):
    g = t.build_graph(t.run_config(), "p", ref, 1, 0.6, tile=False)
    bad = [(k, v[0]) for k, n in g.items() for v in n["inputs"].values() if isinstance(v, list) and v[0] not in g]
    print("RESULT", ref, "nodes", sorted(g), "dangling", bad)
