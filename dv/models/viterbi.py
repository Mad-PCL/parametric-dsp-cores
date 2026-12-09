"""Bit-exact model of the hard-decision Viterbi decoder in `rtl/viterbi/`.

Mirrors, module for module:

  - `viterbi_trellis.v`      -> `ViterbiModel.trellis_step` / `.encode`
  - `viterbi_bmu.v`          -> `ViterbiModel.branch_metric` (Hamming distance)
  - `viterbi_mp_step.v`,
    `viterbi_mp_merge.v`,
    `viterbi_mp_lookahead.v` -> `ViterbiModel.block_matrix` / `._merge`
  - `viterbi_acsu.v`         -> `ViterbiModel.acs_step`   (add / compare / select)
  - `viterbi_regexch.v`      -> `ViterbiModel.survivor_tick` (register exchange)
  - `viterbi_decoder.v`      -> `ViterbiModel.process`    (block-at-a-time decode)

`acs_step` is the min-plus form the RTL implements. `acs_step_enumerated` is the
textbook per-path enumeration (exponential in LANES), kept as an independent
oracle: the test suite asserts the two agree,
which is what makes the min-plus tie-break trustworthy.

The decoder has no `WIDTH` parameter (it is a bit-level block, not a
fixed-point datapath), so nothing here goes through `models.common`'s
q_round/q_sat -- the only quantization in the design is the *unsigned*
saturating add in the ACS, which is `rtl/q/q_sat_unsigned.v` and is inlined
below as `_sat_u` (it clamps to all-ones rather than to a signed range, so it
is not one of `models.common`'s signed helpers).

Facts extracted from the RTL that a naive textbook Viterbi gets wrong
---------------------------------------------------------------------

1. *Cheap path-metric re-base, saturating add.* `viterbi_acsu.v` does not
   subtract the running minimum: when every state's top bit is set it clears
   that bit in all of them (subtracts `2**(PM_WIDTH-1)`, keeping every
   difference), and `pm_hist` takes the re-based metrics. The ACS add is
   clamped by `q_sat_unsigned` at `PM_MAX = 2**PM_WIDTH - 1` and the compare
   is a plain unsigned `<` (no modular comparison). `PM_WIDTH` is
   `BM_WIDTH + $clog2(TB_LEN) + 2`: enough while the state-metric spread
   stays below `2**(PM_WIDTH-1)`, not at very small TB_LEN against CODE_K,
   where metrics saturate and distinct paths tie. See `saturated()` /
   `metric_headroom()`.

2. *Tie-breaking is lowest-candidate-index-wins, everywhere.* The ACS
   min-select is a balanced tree whose nodes take the right child only on a
   *strict* `right < left`, which for a balanced tree is exactly "the lowest
   flat candidate index attaining the minimum wins". Enumerating candidates as
   `s * NUM_BRANCHES + b` means ties break on source state first, then on
   branch (i.e. on decoded-bit pattern). The survivor stage's
   best-state selection is a linear chain with the same strict `<`, so the
   *lowest state number* wins a metric tie there. Destination states with no
   incoming branch get `(pm=PM_MAX, prev=0, bits=0)`.

   The min-plus path reproduces that same rule in two halves, which is the only
   reason a tree merge can be substituted for a linear enumeration at all:
   min-plus is associative in the cost but NOT in the argmin. The ACS tree
   reduces over source states in index order (lowest `s` wins), and
   `_merge` breaks an equal-cost tie on the info-bit word (lowest `b` wins),
   because a merged word's higher bits are the newer symbols -- which is exactly
   what ordering by the integer `b` means in the enumeration.

3. *Output is oldest-first.* `data_out` lane 0 is the oldest decoded word, so
   no reversal is needed anywhere.

4. *Hard decision only.* `viterbi_bmu.v` is `popcount(rx ^ coded)`; `data_in`
   carries CODE_n raw bits per symbol. There is no soft-input path.

5. *`M` is latency only.* It buys timing slack on the feed-forward BM path
   (the look-ahead's registers across the merge-tree levels, plus
   `viterbi_acsu`'s residual `delay_line`); the ACS recursion itself is never
   pipelined, so `M` cannot change a single decoded bit. Total feed-forward
   depth is `M`, so `acs_latency` is `M + 1`. It is accepted here purely so
   latency formulas (`acs_latency`, `block_cycles`, ...) can be asserted by the
   testbench.

6. *`POLY` is a real parameter of `viterbi_decoder`, and its default only
   describes K=3.* The decoder passes `POLY` down to `viterbi_mp_step` ->
   `viterbi_trellis`, so any `CODE_K != 3` elaboration MUST override it: the
   default literal `6'b101_111` is silently truncated or zero-extended to
   `CODE_n*CODE_K` bits by Verilog's parameter-width rules, giving a code
   nobody intended. `poly_from_literal` reproduces that resize, so a model
   built from the DUT's own elaborated `POLY` stays honest about what the DUT
   actually implements -- including when the override was forgotten.

Packing convention (matches the header comments in `viterbi_decoder.v`):
`data_in[i*CODE_n +: CODE_n]` is symbol `i`, `data_out[i*CODE_k +: CODE_k]` is
info group `i`, and index 0 is the *oldest* in both -- so flattening groups in
lane order reproduces the original bit stream.
"""

DEFAULT_POLY_LITERAL = 0b101_111
"""`viterbi_trellis.v` default: g0=0b111, g1=0b101."""


def clog2(n: int) -> int:
    """Verilog `$clog2`: ceil(log2(n)), and 0 for n <= 1."""
    return 0 if n <= 1 else (n - 1).bit_length()


def poly_from_literal(literal: int, code_n: int, code_K: int) -> tuple[int, ...]:
    """Split a `CODE_n*CODE_K`-bit POLY literal into its CODE_n generators,
    exactly as `viterbi_trellis.v` slices `POLY[gi*CODE_K +: CODE_K]`.

    Verilog resizes an out-of-width parameter literal by zero-extension /
    truncation of the MSBs, which is what masking to `code_n*code_K` bits
    below does -- so this matches the DUT even when CODE_K/CODE_n are changed
    away from the defaults the literal was written for.
    """
    mask = (1 << (code_n * code_K)) - 1
    resized = literal & mask
    step = (1 << code_K) - 1
    return tuple((resized >> (i * code_K)) & step for i in range(code_n))


def _sat_u(value: int, width: int) -> int:
    """`rtl/q/q_sat_unsigned.v`: clamp to all-ones on overflow."""
    max_val = (1 << width) - 1
    return max_val if value > max_val else value


def _parity(x: int) -> int:
    return bin(x).count("1") & 1


class ViterbiModel:
    """Bit-exact model of `rtl/viterbi/viterbi_decoder.v`.

    Construct with the same parameters the RTL is elaborated with::

        m = ViterbiModel(code_K=3, code_n=2, code_k=1, tb_len=16, m=2, lanes=4)

    There is no `WIDTH` parameter -- the RTL has none. `m` (pipeline depth) is
    accepted for latency accounting only and never changes the decoded bits
    (see note 5 in the module docstring).

    Drive it whole-sequence::

        bits    = [0, 1, 1, 0, ...]              # info bits
        symbols = m.encode(bits)                 # CODE_n-bit ints, one per bit group
        decoded = m.process(symbols)             # same length as `bits`

    `process` is *stateful*: it consumes whole blocks of `tb_len * lanes`
    symbols and carries the ACS path metrics across block boundaries exactly
    as `pm_hist` does in hardware (which is why the first block after `reset()`
    decodes from the state-0-only initial metric and can differ from the
    transmitted bits, while later blocks do not). Call `reset()` to model an
    `rst` pulse.

    For finer granularity, `acs_step` performs one macro-cycle (one accepted
    `valid_in`, i.e. `lanes` symbols) and returns that cycle's survivor
    snapshot, and `survivor_tick` turns `tb_len` of them into decoded bits.
    """

    def __init__(self, code_K: int = 3, code_n: int = 2, code_k: int = 1,
                 tb_len: int = 20, m: int = 0, lanes: int = 1,
                 poly_literal: int = DEFAULT_POLY_LITERAL):
        # Mirrors viterbi_decoder.v's parameter guards, except CODE_k > 1, which the RTL rejects
        # (a degenerate code) but the model keeps for its own encoder/trellis tests.
        if code_K < 2:
            raise ValueError("viterbi: CODE_K must be >= 2")
        if code_n < 1:
            raise ValueError("viterbi: CODE_n must be >= 1")
        if code_k < 1:
            raise ValueError("viterbi: CODE_k must be >= 1")
        if tb_len < 1:
            raise ValueError("viterbi: TB_LEN must be >= 1")
        if m < 0:
            raise ValueError("viterbi: M must be >= 0")
        if lanes < 1:
            raise ValueError("viterbi: LANES must be >= 1")

        self.code_K = code_K
        self.code_n = code_n
        self.code_k = code_k
        self.tb_len = tb_len
        self.m = m
        self.lanes = lanes
        self.poly = poly_from_literal(poly_literal, code_n, code_K)

        # localparams, name-for-name with viterbi_decoder.v
        self.state_bits = code_k * (code_K - 1)
        self.num_states = 1 << self.state_bits
        self.code_k_eff = lanes * code_k            # decoded bits per ACS step
        self.num_branches = 1 << self.code_k_eff
        self.bm_width = clog2(lanes * code_n + 1)
        self.pm_width = self.bm_width + clog2(tb_len) + 2
        self.pm_max = (1 << self.pm_width) - 1

        self._state_mask = (1 << self.state_bits) - 1
        self._sym_mask = (1 << code_n) - 1
        self._k_mask = (1 << code_k) - 1

        # Min-plus block-matrix parameters, mirroring viterbi_mp_lookahead.v.
        # MC_WIDTH gets +2 (not +1) so INF = all-ones is strictly above the
        # largest reachable block cost lanes*code_n and can never be mistaken
        # for a real metric.
        self.mc_width = clog2(lanes * code_n + 2)
        self.mc_inf = (1 << self.mc_width) - 1
        self.tree_levels = clog2(lanes)             # merge levels; 0 at lanes=1

        # Per-symbol trellis tables only: num_states x 2**code_k, independent of
        # lanes. A whole look-ahead trellis (num_states x 2**(lanes*code_k) x
        # lanes) would be 4.2M entries at lanes=16.
        self._step_branches = 1 << code_k
        self._step_next = [[0] * self._step_branches for _ in range(self.num_states)]
        self._step_coded = [[0] * self._step_branches for _ in range(self.num_states)]
        for s in range(self.num_states):
            for b in range(self._step_branches):
                self._step_next[s][b], self._step_coded[s][b] = self.trellis_step(s, b)

        # Reverse trellis, built lazily by acs_step_enumerated: it is
        # num_states * 2**(lanes*code_k) entries, so building it here would put
        # the exponential back into every model instance.
        self._incoming_cache = None

        self.reset()

    # Rst

    def reset(self) -> None:
        """Model an `rst` pulse: `pm_hist <= PM_INIT` (state 0 metric 0, every
        other state PM_MAX) and clear the survivor registers."""
        self.pm = [0] + [self.pm_max] * (self.num_states - 1)
        self._tb_reset()

    def _tb_reset(self) -> None:
        """`viterbi_regexch.v`'s synchronous reset: every state's survivor
        history cleared, fill counter at zero."""
        self._hist = [[0] * self.tb_steps for _ in range(self.num_states)]
        self._fill = 0
        self._data_out = 0
        self._valid_out = 0

    def trellis_step(self, state: int, bits: int) -> tuple[int, int]:
        """One encoder step. `enc_reg = {bits, state}` (MSBs = newest input),
        `next_state = enc_reg >> CODE_k`, `coded[i] = ^(enc_reg & POLY[i])`."""
        enc_reg = ((bits & self._k_mask) << self.state_bits) | (state & self._state_mask)
        coded = 0
        for i, g in enumerate(self.poly):
            coded |= _parity(enc_reg & g) << i
        return (enc_reg >> self.code_k) & self._state_mask, coded

    def encode(self, bits) -> list[int]:
        """Convolutional encoder matching the DUT's trellis, starting from
        state 0. Returns one `CODE_n`-bit symbol per `CODE_k`-bit info group.
        This is the transmitter, not part of the decoder RTL -- it lives here
        so the testbench and the BER cross-check share one implementation."""
        state = 0
        out = []
        for b in bits:
            state, coded = self.trellis_step(state, int(b))
            out.append(coded)
        return out

    # Viterbi_bmu.v

    def branch_metric(self, rx: int, coded: int) -> int:
        """Hard-decision Hamming distance over CODE_n bits."""
        return bin((rx ^ coded) & self._sym_mask).count("1")

    # Viterbi_lookahead.v

    def lookahead(self, state: int, branch: int, rx_group) -> tuple[int, int]:
        """Chain `lanes` trellis+BMU steps from `state` under branch pattern
        `branch`, against the `lanes` received symbols in `rx_group` (index 0
        oldest). Returns (next_state, accumulated branch metric).

        The pipeline registers `M` sprinkles through this chain only shift the
        result in time, so the value is M-independent.

        Computed on demand by walking the chain.
        """
        st, total = state, 0
        for lane in range(self.lanes):
            lane_bits = (branch >> (lane * self.code_k)) & self._k_mask
            total += self.branch_metric(rx_group[lane], self._step_coded[st][lane_bits])
            st = self._step_next[st][lane_bits]
        return st, total

    # Viterbi_mp_step.v / viterbi_mp_merge.v / viterbi_mp_lookahead.v

    def block_matrix(self, rx_group):
        """`viterbi_mp_lookahead.v`: the LANES-symbol min-plus (tropical) block
        cost matrix C = C_0 (x) ... (x) C_{lanes-1}.

        Returns `C[s][d] = (cost, bits)`, where `cost` is the minimum branch
        metric of any path s -> d over this macro-cycle (or `mc_inf` when no
        path exists) and `bits` is that path's `code_k_eff`-bit info word.

        Built as the same ceil-halving balanced tree the RTL uses, with the same
        saturating add and the same tie-break, so it is bit-exact with it -- and
        linear in `lanes` rather than exponential.
        """
        num_states, code_k, inf = self.num_states, self.code_k, self.mc_inf
        low_bits = self.state_bits - code_k
        low_mask = (1 << low_bits) - 1

        # Level 0: one single-symbol matrix per lane (viterbi_mp_step.v).
        # For a given (s, d) the branch word is unique when it exists:
        #   legal <=> d & low_mask == s >> code_k ;  b = d >> low_bits
        level = []
        for j, sym in enumerate(rx_group):
            mat = [[(inf, 0)] * num_states for _ in range(num_states)]
            for s in range(num_states):
                for d in range(num_states):
                    if (d & low_mask) != (s >> code_k):
                        continue
                    b = d >> low_bits
                    cost = self.branch_metric(sym, self._step_coded[s][b])
                    mat[s][d] = (cost, b << (j * code_k))
            level.append(mat)

        # Levels 1..: pairwise merge; an odd trailing node passes through to a
        # later level, which preserves symbol order for non-power-of-two lanes.
        while len(level) > 1:
            nxt = []
            for n in range(0, len(level), 2):
                if n + 1 >= len(level):
                    nxt.append(level[n])
                    continue
                nxt.append(self._merge(level[n], level[n + 1]))
            level = nxt
        return level[0]

    def _merge(self, a, b):
        """`viterbi_mp_merge.v`: one min-plus product (A (x) B).

        Tie-break: the comparison key is the concatenation {cost, bits} taken as
        one unsigned number, so cost is primary and the info-bit word breaks an
        exact cost tie in favour of the numerically smallest word. Min-plus is
        associative in the cost but NOT in the argmin, so without this a tree
        merge could return a different -- equally likely -- survivor than a
        linear enumeration. With it the two agree bit for bit; see
        `acs_step_enumerated` and the equivalence assertion in the test suite.
        """
        num_states, shift = self.num_states, self.code_k_eff
        out = [[None] * num_states for _ in range(num_states)]
        for s in range(num_states):
            arow = a[s]
            for d in range(num_states):
                best_key = None
                for m in range(num_states):          # low m wins an exact tie
                    ac, ab = arow[m]
                    bc, bb = b[m][d]
                    cost = _sat_u(ac + bc, self.mc_width)
                    bits = ab | bb                   # disjoint bit ranges
                    key = (cost << shift) | bits
                    if best_key is None or key < best_key:
                        best_key, best = key, (cost, bits)
                out[s][d] = best
        return out

    # Viterbi_acsu.v

    def acs_step(self, rx_group):
        """One accepted `valid_in` macro-cycle: add, compare, select, and
        update `pm_hist`. Returns this cycle's registered outputs
        `(pm_out, prev_state_out, bits_out)`, each `num_states` long.

        Mirrors `viterbi_acsu.v`:

        Add:     `pm_cand[s][d] = q_sat_unsigned(pm[s] + C[s][d])`, clamped at
                 PM_MAX, with C the block matrix from `block_matrix`. An INF
                 entry is *masked* to PM_MAX rather than added: pm_width is much
                 wider than mc_width, so `pm[s] + INF` lands nowhere near PM_MAX
                 and a cheap history could otherwise let an illegal transition
                 win.
        Compare: destination `d` reduces over the `num_states` source states.
        Select:  lowest source state wins a tie (strict `<`), the branch word
                 having already been tie-broken inside the merge tree.

        Bit-exact with the older per-path enumeration -- kept as
        `acs_step_enumerated` -- but linear in `lanes` instead of exponential.
        """
        if len(rx_group) != self.lanes:
            raise ValueError(f"viterbi: expected {self.lanes} symbols per macro-cycle")

        C = self.block_matrix(rx_group)

        pm_out = [self.pm_max] * self.num_states
        prev_out = [0] * self.num_states
        bits_out = [0] * self.num_states
        for d in range(self.num_states):
            best_pm, best_prev, best_bits = None, 0, 0
            for s in range(self.num_states):
                cost, bits = C[s][d]
                leaf = self.pm_max if cost == self.mc_inf \
                    else _sat_u(self.pm[s] + cost, self.pm_width)
                if best_pm is None or leaf < best_pm:   # strict: lowest s wins
                    best_pm, best_prev, best_bits = leaf, s, bits
            pm_out[d], prev_out[d], bits_out[d] = best_pm, best_prev, best_bits

        # Re-base the metrics, mirroring viterbi_acsu.v. Only differences
        # matter downstream, so when every state's top bit is set we subtract
        # 2**(pm_width-1) from all of them -- which is just clearing that bit.
        # Decisions are unchanged; the point is that the RTL does this with a
        # 1-bit AND tree instead of a full min tree inside the recursion.
        top = 1 << (self.pm_width - 1)
        if all(v & top for v in pm_out):
            pm_out = [v & ~top for v in pm_out]

        self.pm = pm_out                            # pm_hist <= acs_pm_norm
        return pm_out, prev_out, bits_out

    def _incoming(self):
        """For each destination d, the (s, b) candidates reaching it, in
        ascending flat index s*NUM_BRANCHES + b -- the order the ACSU's min-tree
        breaks ties in. Every other leaf presents PM_MAX and can never win, so
        scanning this list is equivalent to scanning all of them and is
        num_states times cheaper. Cached; built on first use only."""
        if self._incoming_cache is None:
            inc = [[] for _ in range(self.num_states)]
            for s in range(self.num_states):
                for b in range(self.num_branches):
                    inc[self.next_state(s, b)].append((s, b))
            self._incoming_cache = inc
        return self._incoming_cache

    def acs_step_enumerated(self, rx_group):
        """Textbook ACS: enumerate all `2**(lanes*code_k)` branch words
        per source state and reduce over the flat `s*num_branches + b` candidate
        index, lowest index winning a tie.

        Not what the RTL builds -- it is exponential in `lanes` -- and kept
        only as the independent oracle for `acs_step`, so keep it to small lane
        counts. It does not touch `self.pm`, so it can be evaluated alongside
        `acs_step`.
        """
        if len(rx_group) != self.lanes:
            raise ValueError(f"viterbi: expected {self.lanes} symbols per macro-cycle")

        incoming = self._incoming()
        pm_cand = [[0] * self.num_branches for _ in range(self.num_states)]
        for s in range(self.num_states):
            base = self.pm[s]
            for b in range(self.num_branches):
                _ns, bm = self.lookahead(s, b, rx_group)
                pm_cand[s][b] = _sat_u(base + bm, self.pm_width)

        pm_out = [self.pm_max] * self.num_states
        prev_out = [0] * self.num_states
        bits_out = [0] * self.num_states
        for d in range(self.num_states):
            # Identity of the reduction tree == leaf/pad default. Non-matching
            # leaves present PM_MAX and can never beat it, so only the incoming
            # candidates (precomputed, in ascending flat index) need scanning --
            # the full scan is O(num_states**2 * num_branches) per step, which
            # bites once CODE_K makes num_states large.
            best_pm, best_prev, best_bits = self.pm_max, 0, 0
            for s, b in incoming[d]:
                if pm_cand[s][b] < best_pm:         # strict: lower index wins ties
                    best_pm, best_prev, best_bits = pm_cand[s][b], s, b
            pm_out[d], prev_out[d], bits_out[d] = best_pm, best_prev, best_bits

        top = 1 << (self.pm_width - 1)
        if all(v & top for v in pm_out):
            pm_out = [v & ~top for v in pm_out]
        return pm_out, prev_out, bits_out

    # Survivor memory

    def best_state(self, pm=None) -> int:
        """`best_state` in viterbi_regexch.v: balanced min tree with a strict
        `<`, so the lowest state index wins a metric tie."""
        pm = self.pm if pm is None else pm
        best_i, best_pm = 0, pm[0]
        for s in range(1, self.num_states):
            if pm[s] < best_pm:
                best_i, best_pm = s, pm[s]
        return best_i

    def survivor_tick(self, prev_arr, bits_arr, pm) -> tuple[int, int]:
        """One `valid_in` tick of `viterbi_regexch.v`. Returns the registered
        `(data_out, valid_out)` as seen after this tick's edge.

        Every state copies the survivor history of its winning predecessor and
        shifts its own word in at the young end; the output is the oldest word
        of the best-metric state's survivor (its predecessor's history, before
        this tick's shift).
        """
        hist = self._hist
        filled = self._fill == self.tb_steps

        # Read before the shift, mirroring the RTL's non-blocking update.
        n_data, n_valid = self._data_out, 0
        if filled:
            n_data = hist[prev_arr[self.best_state(pm)]][self.tb_steps - 1]
            n_valid = 1

        self._hist = [
            [bits_arr[d]] + hist[prev_arr[d]][: self.tb_steps - 1]
            for d in range(self.num_states)
        ]
        if not filled:
            self._fill += 1

        self._data_out, self._valid_out = n_data, n_valid
        return self._data_out, self._valid_out

    # Viterbi_decoder.v

    def next_state(self, state: int, branch: int) -> int:
        """`next_state_out` of the look-ahead chain: where branch pattern
        `branch` lands after `lanes` trellis steps from `state`. O(lanes),
        computed on demand."""
        st = state
        for lane in range(self.lanes):
            st = self._step_next[st][(branch >> (lane * self.code_k)) & self._k_mask]
        return st

    def expected_symbol(self, state: int, branch: int, lane: int) -> int:
        """The `CODE_n`-bit codeword the BMU compares against for `lane` of
        the (state, branch) look-ahead path. O(lane), computed on demand."""
        st = state
        for i in range(lane):
            st = self._step_next[st][(branch >> (i * self.code_k)) & self._k_mask]
        return self._step_coded[st][(branch >> (lane * self.code_k)) & self._k_mask]

    def unpack_group(self, group: int) -> list[int]:
        """Split one `CODE_k_EFF`-bit `data_out` word into `lanes` info groups,
        index 0 oldest (`data_out[i*CODE_k +: CODE_k]`)."""
        return [(group >> (i * self.code_k)) & self._k_mask for i in range(self.lanes)]

    def pack_group(self, values) -> int:
        """Inverse of `unpack_group`: pack `lanes` info groups into one
        `data_out`-shaped word."""
        out = 0
        for i, v in enumerate(values):
            out |= (int(v) & self._k_mask) << (i * self.code_k)
        return out

    def pack_symbols(self, symbols) -> int:
        """Pack `lanes` received symbols into one `data_in` word, [0] oldest."""
        out = 0
        for i, v in enumerate(symbols):
            out |= (int(v) & self._sym_mask) << (i * self.code_n)
        return out

    def tick(self, rx_group) -> tuple[int, int]:
        """One accepted macro-cycle end to end: ACS step then survivor tick. `m` only
        delays the handoff, so it shifts the output stream in time and nothing else."""
        _pm, prev, bits = self.acs_step(rx_group)
        return self.survivor_tick(prev, bits, self.pm)

    def process(self, symbols, flush: bool = True) -> list[int]:
        """Decode a whole stream, one info group out per symbol in. `flush` feeds
        the tb_steps macro-steps of padding that push the tail out of the survivor
        registers. Register exchange decodes continuously, so the length need not
        be a whole number of windows."""
        if len(symbols) % self.lanes:
            raise ValueError(
                f"viterbi: symbol count must be a multiple of lanes ({self.lanes})")

        ticks = len(symbols) // self.lanes
        pad = self.flush_ticks if flush else 0
        out = []
        for t in range(ticks + pad):
            group = (symbols[t * self.lanes:(t + 1) * self.lanes] if t < ticks
                     else [0] * self.lanes)
            data, valid = self.tick(group)
            if valid:
                out.extend(self.unpack_group(data))
        return out

    # Latency / health

    @property
    def acs_latency(self) -> int:
        """Cycles from an accepted `valid_in` to the matching `acs_valid_out`:
        `M` feed-forward stages (split between `viterbi_mp_lookahead`'s
        `min(M, ceil(log2 LANES))` distributed registers and `viterbi_acsu`'s
        residual `delay_line`) plus the ACS output register."""
        return self.m + 1

    @property
    def tb_steps(self) -> int:
        """`TB_STEPS` in viterbi_regexch.v: macro-steps of survivor history.
        Depth is counted in info symbols, and one step already carries
        `lanes*code_k` of them, so `ceil(tb_len / code_k_eff)` steps cover
        `tb_len` symbols whatever `lanes` is."""
        eff = self.lanes * self.code_k
        return -(-self.tb_len // eff) + 1

    @property
    def tb_depth(self) -> int:
        """Survivor storage depth: register exchange keeps exactly TB_LEN words
        per state."""
        return self.tb_steps

    @property
    def flush_ticks(self) -> int:
        """Macro-steps of padding needed to push the tail out of the pipeline."""
        return self.tb_steps

    @property
    def output_latency(self) -> int:
        """Cycles from a macro-cycle being accepted to its decoded word
        appearing: acs_latency, plus the TB_LEN ticks it takes that word to
        reach the old end of the survivor history, plus the survivor stage's
        own output register."""
        return self.acs_latency + self.tb_steps + 1

    def saturated(self) -> bool:
        """True if every state's metric is at PM_MAX, where the RTL can no
        longer discriminate paths (see docstring note 1)."""
        return all(v == self.pm_max for v in self.pm)

    def metric_headroom(self) -> int:
        """PM_MAX minus the current best metric: how far the best path is
        from clipping before the next re-base (see docstring note 1)."""
        return self.pm_max - min(self.pm)
