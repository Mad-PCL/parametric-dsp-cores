"""Pipeline reference: a DELAY-deep shift register gated by en."""


class PipeRef:
    def __init__(self, delay):
        self.line = [0] * delay
        self.delay = delay

    def step(self, obs):
        if obs.rst:
            self.line = [0] * self.delay
        elif obs.en and self.delay:
            self.line = [obs.din[0]] + self.line[:-1]
        return {"data_out": [self.line[-1] if self.delay else obs.din[0]]}
