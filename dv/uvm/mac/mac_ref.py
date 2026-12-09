"""mac reference: MACModel plus a numpy cross-check of the lane/tap mapping."""
import numpy as np
from models.common import MACModel


class MacRef:
    def __init__(self, lanes, length, width):
        self.model = MACModel(lanes, length, width)
        self.lanes, self.length = lanes, length

    def step(self, obs):
        data, weights = list(obs.din), list(obs.extra["weights"])
        out = self.model.compute(data, weights)
        gold = np.correlate(np.asarray(data, dtype=object), np.asarray(weights, dtype=object),
                            "valid")
        assert [int(v) for v in gold] == out, f"model {out} != numpy {list(gold)}"
        return {"data_out": out}
