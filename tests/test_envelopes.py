import math

from conftest import load

lws = load('lws')


def env(keys, pre=1, post=1):
    e = lws.Envelope()
    e.keys = [lws.Key([str(v) for v in k]) for k in keys]
    e.pre, e.post = pre, post
    return e


def test_single_key_is_constant():
    e = env([(3.5, 0, 0)])
    assert e.evaluate(-10) == 3.5 and e.evaluate(10) == 3.5


def test_hits_keys_exactly():
    e = env([(0, 0, 0), (2, 1, 0), (-1, 2, 0)])
    for v, t in ((0, 0), (2, 1), (-1, 2)):
        assert abs(e.evaluate(t) - v) < 1e-12


def test_two_key_tcb_is_smooth_ease():
    # two TCB keys with default parameters: Hermite with tangents = delta
    e = env([(0, 0, 0), (1, 1, 0)])
    assert abs(e.evaluate(0.5) - 0.5) < 1e-9
    assert e.evaluate(0.25) < 0.5


def test_linear_and_stepped_spans():
    lin = env([(0, 0, 3), (10, 1, 3)])
    assert abs(lin.evaluate(0.3) - 3.0) < 1e-9
    step = env([(0, 0, 4), (10, 1, 4)])
    assert step.evaluate(0.99) == 0


def test_constant_pre_post_behaviour():
    e = env([(1, 0, 0), (5, 1, 0)], pre=1, post=1)
    assert e.evaluate(-3) == 1 and e.evaluate(7) == 5


def test_repeat_post_behaviour():
    e = env([(0, 0, 3), (1, 1, 3)], post=2)
    assert abs(e.evaluate(1.25) - 0.25) < 1e-9


def test_offset_post_behaviour():
    e = env([(0, 0, 3), (1, 1, 3)], post=4)
    assert abs(e.evaluate(1.5) - 1.5) < 1e-9


def test_oscillate_post_behaviour():
    # odd cycles run backwards, even cycles forwards
    e = env([(0, 0, 3), (10, 1, 3)], post=3)
    assert abs(e.evaluate(1.25) - 7.5) < 1e-9
    assert abs(e.evaluate(2.25) - 2.5) < 1e-9
    assert abs(e.evaluate(2.0) - 0.0) < 1e-9


def test_oscillate_pre_behaviour():
    e = env([(0, 0, 3), (10, 1, 3)], pre=3)
    assert abs(e.evaluate(-0.25) - 2.5) < 1e-9
    assert abs(e.evaluate(-1.25) - 7.5) < 1e-9


def test_repeat_and_offset_pre_behaviour():
    e = env([(0, 0, 3), (1, 1, 3)], pre=2)
    assert abs(e.evaluate(-0.75) - 0.25) < 1e-9
    e = env([(0, 0, 3), (1, 1, 3)], pre=4)
    assert abs(e.evaluate(-0.75) - -0.75) < 1e-9
    assert abs(e.evaluate(-1.0) - -1.0) < 1e-9
