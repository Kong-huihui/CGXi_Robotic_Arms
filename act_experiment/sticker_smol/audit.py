"""Check the final right arm stage against recorded DH and audit accepted trajectories."""
from plan import *
stage=Usd.Stage.Open(str(TARGET))
orig=Usd.Stage.Open(str(SCENE))
w,alternative=right_models(orig,DH)
cell=Workcell(stage)
np.testing.assert_allclose(cell.pre[1],w.pre[0],atol=1.e-6,rtol=0.)
np.testing.assert_allclose(cell.post[1],w.post[0],atol=1.e-6,rtol=0.)
np.testing.assert_allclose(cell.half[1],w.half[0],atol=2.e-6,rtol=0.)
np.testing.assert_allclose(cell.centres[1],w.centres[0],atol=2.e-6,rtol=0.)
for i in range(100):
    src=ROOT/f'data/episode_{i:03d}'
    meta=json.loads((src/'episode.json').read_text())
    with np.load(src/'signals.npz') as f:
        actions=f['action'].astype(float)
        measured=f['state'].astype(float)
        assert np.isfinite(measured).all() and np.isfinite(actions).all()
        assert abs(actions[0,:6]-park(w)).max()<.001
        assert np.max(np.abs(measured[0,:6]-actions[0,:6]))<.2
    with np.load(ROOT/f"run/plan_{i+100*meta['attempt']}.npz") as f:
        np.testing.assert_array_equal(actions.astype('f'),f['actions'].astype('f'))
        assert json.loads(str(f['case']))['task']==meta['task']
    check(w,(cell,alternative),actions)
    if (i+1)%20==0:print('RECHECK',i+1)
