"""Catalogue of planned algorithms (implemented baselines live in smartagri_core.sim.policies).

These entries are browsable in the Algorithm Catalogue with a "Planned" badge and the phase in which
they are scheduled. They have no implementation and the registry refuses to run them. When an
algorithm is implemented, its entry here is removed and replaced by a ``@register``-ed class.
"""

from smartagri_core.registry import PluginKind, declare

E, F, C = "edge", "fog", "cloud"

_SCHEDULERS: list[tuple[str, str, int, str]] = []  # HEFT and CPOP are implemented in smartagri_core.sched

_OPTIMIZERS: list[tuple[str, str, int, str]] = []  # PPO is implemented in smartagri_core.sim.ppo_placement

# Implemented in smartagri_core.ml: decision tree, random forest, SVM, k-NN, naive Bayes, XGBoost, LightGBM (and
# more), every clustering algorithm, and Isolation Forest / LOF / One-Class SVM.
_CLASSIFIERS: list[tuple[str, str]] = []

_ANOMALY: list[tuple[str, str, int]] = []  # the autoencoder is implemented in smartagri_core.ml.unsupervised

# YOLO stays planned: training a detector needs photos with a box drawn around every pest or lesion, and no such
# annotated collection is available to the project yet. CNN, ResNet, EfficientNet, LSTM, GRU and Transformer are
# implemented in smartagri_core.vision.deep and smartagri_core.ts.deep.
_DEEP = [
    (
        "yolo",
        "YOLO",
        "Object detection, e.g. pests in field images. Needs photos with a box drawn around each object, which the "
        "project does not have yet",
    ),
]

for key, name, phase, summary in _SCHEDULERS:
    declare(
        kind=PluginKind.SCHEDULER, key=key, name=name, phase=phase, summary=summary, layers=[E, F, C], tags=["baseline"]
    )

for key, name, phase, summary in _OPTIMIZERS:
    declare(
        kind=PluginKind.OPTIMIZER, key=key, name=name, phase=phase, summary=summary, layers=[F, C], tags=["baseline"]
    )

for key, name in _CLASSIFIERS:
    declare(
        kind=PluginKind.CLASSIFIER,
        key=key,
        name=name,
        phase=6,
        summary=f"{name} classifier for crop, soil and health classification.",
        layers=[F, C],
    )

for key, name, phase in _ANOMALY:
    declare(
        kind=PluginKind.ANOMALY_DETECTOR,
        key=key,
        name=name,
        phase=phase,
        summary=f"{name} for detecting abnormal sensor readings.",
        layers=[E, F],
    )

for key, name, summary in _DEEP:
    declare(kind=PluginKind.DEEP_MODEL, key=key, name=name, phase=8, summary=summary + ".", layers=[E, F, C])
