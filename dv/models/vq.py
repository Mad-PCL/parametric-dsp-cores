"""Bit-exact model of the tree-structured vector quantizer `rtl/vq/vq_ts.v`, the
oracle for the `dv/uvm/vq_ts` suite. `VQFullSearchModel` models the distance and
reduction arithmetic vq_ts uses at each level (`vq_ssd_block`, `vq_min_block`).

Structure of that arithmetic: the codebook streams past a fixed query, LANES codewords
per cycle. `vq_ssd_block` computes the per-lane SSD; a depth-M `pipeline`
delays {ssd, valid, base_index}; `vq_min_block` reduces the LANES delayed
SSDs to one (index, ssd), folded into a running
best. Scan length is CB_SIZE/LANES batches; `index_valid_out` asserts
CB_SIZE/LANES + M cycles after reset deasserts.

SSD width: `SSD_WIDTH = 2*(WIDTH+1) + $clog2(VEC_DIM)`, unsigned wrapping
accumulation with no saturation/rounding. Per-dimension bound proves the
top two bits (incl. the sign bit `vq_min_block` interprets) are always
zero, so the max-signed seed can never be beaten by a real candidate; the
model asserts this bound rather than silently masking.
"""

import math

from models.common import signed, trunc


def _clog2(value: int) -> int:
    """Verilog `$clog2`: bits needed to index `value` items."""
    return math.ceil(math.log2(value)) if value > 1 else 0


class VQFullSearchModel:
    """Bit-exact full-search scan over `vq_ssd_block` + `vq_min_block` (the arithmetic
    `VQTreeModel` reuses per level). `codebook` is the CB_SIZE x
    VEC_DIM table presented on `cb_data_in`.

    Two ways to drive it: `process(query)`/`search(query)` for a whole-scan
    winning index, or `step(query, rst=..., en=...)` cycle-accurate, one
    call per clock edge, returning `(index_out, index_valid_out)`.
    """

    def __init__(self, cb_size=256, vec_dim=16, width=16, lanes=1, m=0, codebook=None):
        if cb_size % lanes != 0:
            raise ValueError(
                f"vq: CB_SIZE ({cb_size}) must be a multiple of LANES ({lanes})")
        if codebook is None:
            raise ValueError("vq model requires a codebook")
        if len(codebook) != cb_size:
            raise ValueError(
                f"codebook has {len(codebook)} entries, expected CB_SIZE={cb_size}")
        if any(len(v) != vec_dim for v in codebook):
            raise ValueError(f"every codeword must have VEC_DIM={vec_dim} elements")

        self.cb_size = cb_size
        self.vec_dim = vec_dim
        self.width = width
        self.lanes = lanes
        self.m = m
        self.codebook = [list(v) for v in codebook]

        self.ssd_width = 2 * (width + 1) + _clog2(vec_dim)
        self.idx_w = _clog2(cb_size)
        # {1'b0, {SSD_WIDTH-1{1'b1}}} - the max-signed seed of both reductions.
        self.ssd_max_seed = (1 << (self.ssd_width - 1)) - 1

        self.reset()

    # Structural pieces

    def ssd(self, query, cb_vec):
        """One lane of `vq_ssd_block`: sum of squared differences in the
        RTL's exact arithmetic. Overflow is impossible - asserted, not
        masked."""
        acc = 0
        for d in range(self.vec_dim):
            diff = signed(int(query[d]) - int(cb_vec[d]), self.width + 1)
            sq = trunc(diff * diff, 2 * (self.width + 1))
            acc = trunc(acc + sq, self.ssd_width)
        assert acc < (1 << (self.ssd_width - 2)), (
            f"SSD {acc} exceeded the {self.ssd_width}-bit accumulator's proven "
            f"headroom (WIDTH={self.width}, VEC_DIM={self.vec_dim}) - the RTL's "
            f"signed comparisons would be invalid")
        return acc

    def ssd_all(self, query):
        """Every codeword's SSD, in codebook order."""
        return [self.ssd(query, c) for c in self.codebook]

    def batch_min(self, ssds, base_index):
        """`vq_min_block`: sequential low-to-high lane scan, strict `<`
        against a max-signed seed. On a tie the lowest lane wins."""
        best_ssd = self.ssd_max_seed
        best_index = 0
        for l in range(self.lanes):
            if ssds[l] < best_ssd:
                best_ssd = ssds[l]
                best_index = trunc(base_index + l, self.idx_w) if self.idx_w else 0
        return best_index, best_ssd

    def _batch_ssds(self, query, base_index):
        """The LANES SSDs for the batch at `base_index`. Out-of-range lanes read
        zero (unreachable while CB_SIZE % LANES == 0)."""
        out = []
        for l in range(self.lanes):
            idx = base_index + l
            vec = self.codebook[idx] if idx < self.cb_size else [0] * self.vec_dim
            out.append(self.ssd(query, vec))
        return out

    # Cycle-accurate interface

    @property
    def latency(self):
        """Cycles from rst deassertion to `index_valid_out` == 1."""
        return self.cb_size // self.lanes + self.m

    def reset(self):
        """Apply the RTL's synchronous reset values."""
        self.base_index = 0
        self.best_ssd = self.ssd_max_seed
        self.best_index = 0
        self.feeding_done = False
        self.scan_done = False
        self._pipe = [([0] * self.lanes, 0, 0) for _ in range(self.m)]

    @property
    def cb_addr_out(self):
        return self.base_index

    def step(self, query, rst=False, en=True):
        """One posedge. Returns `(index_out, index_valid_out)` as sampled after the edge."""
        pipe_in = (self._batch_ssds(query, self.base_index), 1, self.base_index)
        delayed = pipe_in if self.m == 0 else self._pipe[-1]

        if rst:
            self.reset()
            return self.best_index, int(self.scan_done)

        if en:
            ssd_delayed, valid_delayed, base_delayed = delayed

            if not self.feeding_done:
                if self.base_index + self.lanes >= self.cb_size:
                    self.feeding_done = True
                else:
                    self.base_index += self.lanes

            if not self.scan_done and valid_delayed:
                b_index, b_ssd = self.batch_min(ssd_delayed, base_delayed)
                if b_ssd < self.best_ssd:
                    self.best_ssd = b_ssd
                    self.best_index = b_index
                if base_delayed + self.lanes >= self.cb_size:
                    self.scan_done = True

            if self.m > 0:
                self._pipe = [pipe_in] + self._pipe[:-1]

        return self.best_index, int(self.scan_done)

    # Whole-scan interface

    def process(self, query):
        """Run a full scan for `query` from reset and return the winning codebook
        index. Cycle-accurate underneath."""
        if len(query) != self.vec_dim:
            raise ValueError(f"query must have VEC_DIM={self.vec_dim} elements")
        self.reset()
        for _ in range(self.latency):
            index, valid = self.step(query, rst=False, en=True)
        assert valid, "scan did not complete within the analytic latency"
        return index

    search = process


class VQTreeModel:
    """Bit-exact model of `rtl/vq/vq_ts.v`. `tree` is the flat level-major centroid
    table the RTL addresses. Reuses VQFullSearchModel's arithmetic wholesale --
    vq_ts.v instantiates the same vq_ssd_block/vq_min_block."""

    def __init__(self, cb_size=256, vec_dim=16, width=16, branch=2, lanes=1,
                 m=0, tree=None):
        if branch < 2 or branch & (branch - 1):
            raise ValueError(f"vq_ts: BRANCH ({branch}) must be a power of two >= 2")
        if cb_size < branch or cb_size & (cb_size - 1):
            raise ValueError(
                f"vq_ts: CB_SIZE ({cb_size}) must be a power of two >= BRANCH")
        if _clog2(cb_size) % _clog2(branch):
            raise ValueError(
                f"vq_ts: CB_SIZE ({cb_size}) must be an exact power of BRANCH ({branch})")
        if branch % lanes:
            raise ValueError(f"vq_ts: LANES ({lanes}) must divide BRANCH ({branch})")
        if tree is None:
            raise ValueError("vq_ts model requires a tree")

        self.cb_size = cb_size
        self.vec_dim = vec_dim
        self.width = width
        self.branch = branch
        self.lanes = lanes
        self.m = m
        self.levels = _clog2(cb_size) // _clog2(branch)
        self.batches = branch // lanes
        self.tree_nodes = (branch * (cb_size - 1)) // (branch - 1)
        self.idx_w = _clog2(cb_size)

        if len(tree) != self.tree_nodes:
            raise ValueError(
                f"tree has {len(tree)} centroids, expected TREE_NODES="
                f"{self.tree_nodes}")
        if any(len(v) != vec_dim for v in tree):
            raise ValueError(f"every centroid must have VEC_DIM={vec_dim} elements")
        self.tree = tree

        # The distance/reduction arithmetic is the full-search model's by
        # construction -- vq_ts.v instantiates the very same leaf modules.
        self._arith = VQFullSearchModel(
            cb_size=cb_size, vec_dim=vec_dim, width=width, lanes=lanes, m=m,
            codebook=[[0] * vec_dim] * cb_size)
        self.ssd_width = self._arith.ssd_width
        self.ssd_max_seed = self._arith.ssd_max_seed

        self.reset()

    # Structure

    def level_base(self, level: int) -> int:
        """Flat offset of `level`: BRANCH*(BRANCH^level - 1)/(BRANCH-1)."""
        return (self.branch * (self.branch ** level - 1)) // (self.branch - 1)

    def ssd(self, query, centroid):
        """`vq_ssd_block` for one centroid."""
        return self._arith.ssd(query, centroid)

    @staticmethod
    def build_tree(leaves, branch=2):
        """Build the flat level-major table from `leaves`, each internal node the
        rounded mean of the leaves beneath it. A plain constructor, not a trained
        codebook: with random leaves the descent may still miss the nearest leaf."""
        cb_size = len(leaves)
        levels = _clog2(cb_size) // _clog2(branch)
        vec_dim = len(leaves[0])
        nodes = (branch * (cb_size - 1)) // (branch - 1)

        tree = [[0] * vec_dim for _ in range(nodes)]
        for level in range(levels):
            base = (branch * (branch ** level - 1)) // (branch - 1)
            span = cb_size // (branch ** (level + 1))   # leaves per node
            for j in range(branch ** (level + 1)):
                members = leaves[j * span:(j + 1) * span]
                tree[base + j] = [round(sum(v[d] for v in members) / len(members))
                                  for d in range(vec_dim)]
        return tree

    # Cycle-accurate interface

    @property
    def latency(self):
        """Cycles from rst deassertion to `index_valid_out`. The levels cannot overlap,
        so M is paid once per level."""
        return self.levels * (self.batches + self.m)

    def reset(self):
        """Apply the RTL's synchronous reset values."""
        self.level = 0
        self.batch = 0
        self.path = 0
        self._level_base = 0
        self._level_size = self.branch
        self.feeding_done = False
        self.done = False
        self.best_ssd = self.ssd_max_seed
        self.best_index = 0
        self._pipe = [([0] * self.lanes, 0, 0, 0) for _ in range(self.m)]

    @property
    def batch_base(self):
        """Within-level index of this cycle's first candidate (an IDX_W-bit wire: it wraps
        once `done` leaves the leaf index in `path`)."""
        return (self.path * self.branch + self.batch * self.lanes) % (1 << self.idx_w)

    @property
    def cb_addr_out(self):
        return self._level_base + self.batch_base

    def _batch_ssds(self, query):
        """The LANES SSDs for the batch currently addressed."""
        base = self.cb_addr_out
        return [self.ssd(query, self.tree[base + l]) if base + l < self.tree_nodes
                else self.ssd(query, [0] * self.vec_dim)
                for l in range(self.lanes)]

    def step(self, query, rst=False, en=True):
        """One posedge. Returns `(index_out, index_valid_out)` as sampled after the edge."""
        feeding = not self.done and not self.feeding_done
        last_of_level = self.batch == self.batches - 1
        pipe_in = (self._batch_ssds(query), int(feeding), self.batch_base,
                   int(last_of_level))
        delayed = pipe_in if self.m == 0 else self._pipe[-1]

        if rst:
            self.reset()
            return self.best_index, int(self.done)

        if en and not self.done:
            ssd_delayed, valid_delayed, base_delayed, last_delayed = delayed
            b_index, b_ssd = self._arith.batch_min(ssd_delayed, base_delayed)
            take_batch = bool(valid_delayed) and b_ssd < self.best_ssd
            level_done = bool(valid_delayed) and bool(last_delayed)
            level_winner = b_index if take_batch else self.best_index

            if feeding:
                if last_of_level:
                    self.feeding_done = True
                else:
                    self.batch += 1

            if take_batch:
                self.best_ssd, self.best_index = b_ssd, b_index

            # Assigned after the running-best update, so the reset below wins
            # on a cycle where both fire -- exactly as the RTL's last
            # non-blocking assignment does.
            if level_done:
                self.path = level_winner
                self.best_ssd = self.ssd_max_seed
                self.best_index = 0
                self.batch = 0
                self.feeding_done = False
                if self.level == self.levels - 1:
                    self.done = True
                else:
                    self.level += 1
                    self._level_base += self._level_size
                    self._level_size *= self.branch

            if self.m > 0:
                self._pipe = [pipe_in] + self._pipe[:-1]

        return self.path, int(self.done)

    # Whole-search interface

    def process(self, query):
        """Run a full descent for `query` from reset, returning the leaf index."""
        if len(query) != self.vec_dim:
            raise ValueError(f"query must have VEC_DIM={self.vec_dim} elements")
        self.reset()
        valid = 0
        for _ in range(self.latency):
            index, valid = self.step(query, rst=False, en=True)
        assert valid, "descent did not complete within the analytic latency"
        return index

    search = process

    def greedy_descent(self, query):
        """The same answer computed structurally rather than cycle by cycle, to
        cross-check `process` without going through the FSM."""
        path = 0
        for level in range(self.levels):
            base = self.level_base(level) + path * self.branch
            best_i, best_ssd = 0, self.ssd_max_seed
            for c in range(self.branch):
                d = self.ssd(query, self.tree[base + c])
                if d < best_ssd:                 # strict: lowest child wins ties
                    best_ssd, best_i = d, path * self.branch + c
            path = best_i
        return path
