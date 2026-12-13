import sys, time
sys.path.insert(0, ".")  # run from the repository root
from tests.fake_obs import FakeObs
o = FakeObs(password="obs-pass-123", port=4455); print("fake obs", o.url, flush=True)
time.sleep(150)
