"""vq_ts reference adapter and the core descriptor used by the generic vq tests."""
from kit.agents.block_types import pack
from kit.vq_codebook import query_kinds
from models.vq import VQTreeModel


def make_tree(p, leaves):
    return VQTreeModel.build_tree(leaves, p["branch"])


class VqTsRef:
    def __init__(self, p, tree):
        self.model = VQTreeModel(cb_size=p["cb"], vec_dim=p["dim"], width=p["width"],
                                 branch=p["branch"], lanes=p["lanes"], m=p["m"], tree=tree)

    def step(self, obs):
        index, valid = self.model.step(list(obs.din), rst=bool(obs.rst), en=bool(obs.en))
        return {"index_out": [index], "index_valid_out": [valid],
                "cb_addr_out": [self.model.cb_addr_out]}


class TsCore:
    """Descriptor over a centroid tree built from `leaves` (the golden is the structural
    greedy descent, `VQTreeModel.greedy_descent`; a leaf copy is not guaranteed to be found)."""

    def __init__(self, p, leaves, tree):
        self.p, self.leaves, self.tree = p, leaves, tree
        self.struct = VQTreeModel(cb_size=p["cb"], vec_dim=p["dim"], width=p["width"],
                                  branch=p["branch"], lanes=p["lanes"], m=p["m"], tree=tree)
        self.latency = self.struct.latency
        self.last_base = self.struct.level_base(self.struct.levels - 1)

    def rom(self, addr):
        p = self.p
        flat = []
        for lane in range(p["lanes"]):
            flat += (self.tree[addr + lane] if addr + lane < self.struct.tree_nodes
                     else [0] * p["dim"])
        return pack(flat, p["width"])

    def row(self, i):
        return list(self.leaves[i])

    def queries(self, rng):
        return query_kinds(self.leaves, self.p["width"], rng)

    def exact_rows(self):
        p = self.p
        rows = {p["cb"] // 2}
        for lane in range(p["lanes"]):
            rows |= {lane, p["cb"] - p["branch"] + lane}
        return sorted(r for r in rows if r < p["cb"])

    def check(self, query, idx):
        want = self.struct.greedy_descent(query)
        assert idx[0] == want, f"descent ended at leaf {idx[0]}, structural descent says {want}"

    def lowest(self, query):
        return [self.struct.greedy_descent(query)]
