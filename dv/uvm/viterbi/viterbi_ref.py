"""Viterbi reference: the block model split into the RTL's pipeline stages and stepped per cycle."""
from models.viterbi import ViterbiModel


class ViterbiRef:
    """valid_in at edge t runs the ACS at edge t+M (free-running delay of the min-plus tree
    and the acsu), the survivor stage consumes that result one edge later and registers
    data_out / valid_out. ready_out is constant 1. The model has no notion of cycles, so the
    two stage registers and the M-deep valid/data delay are kept here."""

    def __init__(self, code_K, code_n, code_k, tb_len, m, lanes, poly):
        self.model = ViterbiModel(code_K=code_K, code_n=code_n, code_k=code_k, tb_len=tb_len,
                                  m=m, lanes=lanes, poly_literal=poly)
        self.m, self.lanes = m, lanes
        self.clear()

    def clear(self):
        self.delay = [None] * self.m
        self.stage = None

    def step(self, obs):
        mod = self.model
        if obs.rst:
            mod.reset()
            self.clear()
            return self.outputs(0)
        valid = 0
        if self.stage is not None:
            _, valid = mod.survivor_tick(*self.stage)
        entering = list(obs.din) if obs.en else None
        if self.m == 0:
            acs_in = entering
        else:
            acs_in = self.delay[-1]
            self.delay = [entering] + self.delay[:-1]
        self.stage = None
        if acs_in is not None:
            _, prev, bits = mod.acs_step(acs_in)
            self.stage = (prev, bits, mod.pm)
        return self.outputs(valid)

    def outputs(self, valid):
        mod = self.model
        return {"data_out": mod.unpack_group(mod._data_out), "valid_out": [valid],
                "ready_out": [1]}
