# SPDX-License-Identifier: Apache-2.0
"""Hypothesis profiles of the fuzz targets in this directory.

The workflows choose the profile with the environment variable HYPOTHESIS_PROFILE:
``short`` for every pull request (integration.yml), ``long`` twice a week and for a release
candidate (scheduled.yml, release.yml). Without it, as in ``ci.yml`` and a local ``pytest``,
the profile ``quick`` keeps the run of the whole test suite fast.

Hypothesis has no time budget, so the profiles are counts of examples. They are chosen so
that one target takes well under a minute with ``short`` and under ten minutes with
``long`` on a GitHub runner; a target that becomes slower should get fewer examples, not a
longer job.
"""

import os

from hypothesis import HealthCheck, settings

_COMMON = {
    # Runners are shared machines; a slow example is not a failure.
    "deadline": None,
    # A failure prints the blob that replays it: @reproduce_failure(...).
    "print_blob": True,
    "suppress_health_check": [HealthCheck.too_slow],
}

settings.register_profile("quick", max_examples=100, **_COMMON)
settings.register_profile("short", max_examples=2_000, **_COMMON)
settings.register_profile("long", max_examples=20_000, **_COMMON)

settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "quick"))
