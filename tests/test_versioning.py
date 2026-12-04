"""Version rules for releases (tools/next_version.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
from next_version import next_version, parse  # noqa: E402


def test_code_change_bumps_minor():
    assert next_version('0.2.3', 'v0.2.3', changed=True) == '0.3.0'
    assert next_version('0.2.3', 'v0.9.0', changed=True) == '0.10.0'


def test_no_change_keeps_the_released_version():
    assert next_version('0.2.3', 'v0.2.3', changed=False) == '0.2.3'


def test_manifest_version_set_by_hand_wins():
    assert next_version('1.0.0', 'v0.4.0', changed=True) == '1.0.0'
    assert next_version('0.4.1', 'v0.4.0', changed=False) == '0.4.1'


def test_first_release_uses_the_manifest():
    assert next_version('0.1.0', None, changed=True) == '0.1.0'


def test_versions_compare_numerically():
    assert parse('v0.10.0') > parse('v0.9.0')
    assert parse('not-a-version') is None
