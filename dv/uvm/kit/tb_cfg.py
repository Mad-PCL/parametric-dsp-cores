"""Per-simulation configuration shared through the ConfigDB as "CFG"."""
import os


class TbCfg:
    """Everything a test needs: dut, port map, reference factory, collectors, seed, size.

    components: extra uvm_component classes built into the env (env.comps). extra_fn:
    optional callable(data) -> {extra bus name: lane list}, called by BlockSeq.send for
    items that carry no explicit extra values. rom: (addr port, data port, fn) for RomResponder.
    ref: the scoreboard's reference instance (set at build time) for collectors that peek at it.
    """

    def __init__(self, dut, block, ref_factory, subscribers=(), params=None, items=None,
                 components=(), extra_fn=None):
        self.dut, self.block, self.ref_factory = dut, block, ref_factory
        self.subscribers = list(subscribers)
        self.components = list(components)
        self.extra_fn = extra_fn
        self.rom = None
        self.ref = None
        self.params = params or {}
        self.seed = int(os.environ["UVM_SEED"])
        self.items = items or int(os.environ.get("UVM_ITEMS") or 150)
