"""Literal frozen generator constants. Changes require a protocol revision."""
from fractions import Fraction

NUMPY_VERSION = "2.3.5"
COMPONENTS = ("geometry","cluster_assignment","demand","created","witness_order")
RHO_TARGETS = {"LOW":Fraction(2,5),"MEDIUM":Fraction(13,20),"HIGH":Fraction(9,10)}
WINDOW_BUFFERS = {"MEDIUM":3600,"TIGHT":900}
PROFILES = {
    ("MEDIUM","MEDIUM"):"CENTER",
    ("LOW","MEDIUM"):"CAPACITY_STRESS_LOW",
    ("HIGH","MEDIUM"):"CAPACITY_STRESS_HIGH",
    ("MEDIUM","WIDE"):"WINDOWS_WIDE",
    ("MEDIUM","TIGHT"):"WINDOWS_TIGHT",
    ("HIGH","TIGHT"):"STRESS",
}
CONFIG = {
    "methodology_version":"1.1", "generator_version":"planar-v1",
    "seed_prefix":"QOSYU_FREEZE_v1", "rng":"PCG64", "numpy_version":NUMPY_VERSION,
    "coordinate_min_m":0,"coordinate_max_m":10000,"depot_xy_m":[5000,5000],
    "coordinate_attempt_limit":10000,"base_attempt_limit":100,
    "cluster_center_min_m":2000,"cluster_center_max_m":8000,"cluster_sigma_m":700,
    "multi_cluster_centers_m":[[2500,2500],[7500,2500],[2500,7500],[7500,7500]],
    "multi_cluster_sigma_m":500,"sparse_jitter_fraction":[0.25,0.75],
    "weight_min_kg":5,"weight_max_kg":25,
    "service_base_s":120,"service_per_kg_s":6,"created_age_max_s":86400,
    "H_s":28800,"L_s":21600,"unload_s":600,"witness_departure_s":7200,
    "requests_per_vehicle":20,
    "rho_targets":{"LOW":"2/5","MEDIUM":"13/20","HIGH":"9/10"},
    "window_buffers_s":WINDOW_BUFFERS,
    "distance_model":"CEIL_EUCLIDEAN_M","time_formula":"ceil(3*d_m/25)",
    "material_type":"CARDBOARD",
}

