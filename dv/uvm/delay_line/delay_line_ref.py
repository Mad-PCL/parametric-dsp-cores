"""delay_line reference: the bit-exact window model stepped once per observed cycle."""
from models.common import DelayLineModel


class DelayLineRef:
    def __init__(self, depth, width, lanes):
        self.model = DelayLineModel(depth, width, lanes)

    def step(self, obs):
        window = self.model.step(list(obs.din), en=bool(obs.en), rst=bool(obs.rst))
        return {"data_out": list(window)}
