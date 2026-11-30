"""Built-in plugins. Importing this package registers them (it is the ``builtin`` entry point)."""

from smartagri_core import experiment  # noqa: F401
from smartagri_core.agro import plugins as agro_plugins  # noqa: F401
from smartagri_core.edge import profile as edge_profile  # noqa: F401
from smartagri_core.fl import federated, strategies  # noqa: F401
from smartagri_core.ml import boosting, lab, models, processing, unsupervised  # noqa: F401
from smartagri_core.plugins import catalogue, demo_soil_moisture  # noqa: F401
from smartagri_core.retrieval import plugins as retrieval_plugins  # noqa: F401
from smartagri_core.rs import analysis as rs_analysis  # noqa: F401
from smartagri_core.sched import plugins as sched_plugins  # noqa: F401
from smartagri_core.sim import (  # noqa: F401
    dqn_placement,
    ifogsim_eeg,
    opt_benchmark,
    opt_placement,
    policies,
    ppo_placement,
    runner,
    security_study,
    sweep,
    trace,
)
from smartagri_core.ts import lab as ts_lab  # noqa: F401
from smartagri_core.vision import deep_lab as vision_deep_lab  # noqa: F401
from smartagri_core.vision import lab as vision_lab  # noqa: F401
from smartagri_core.xai import explain  # noqa: F401
