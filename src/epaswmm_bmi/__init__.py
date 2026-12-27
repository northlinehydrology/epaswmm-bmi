"""EPA SWMM 5 through the Basic Model Interface (BMI 2.0), in SI units.

Not affiliated with or endorsed by the U.S. Environmental Protection Agency.
"""

from .bmi import (
    INFLOW_RAMP,
    INPUT_ADDED,
    INPUT_BOTTOM_HEAD,
    INPUT_DEEP_FLUX,
    INPUT_FLOOR,
    INPUT_INFLOW,
    INPUT_LEAKANCE,
    INPUT_RAIN,
    INPUT_WITHDRAWAL,
    LAST_UPDATE,
    SINCE_MARK,
    SwmmBmi,
    windowed,
)
from .units import Units

__all__ = [
    "SwmmBmi", "Units", "INPUT_INFLOW", "INPUT_RAIN", "INPUT_ADDED", "INPUT_WITHDRAWAL", "INPUT_FLOOR", "INPUT_DEEP_FLUX",
    "INPUT_LEAKANCE", "INPUT_BOTTOM_HEAD", "INFLOW_RAMP", "SINCE_MARK", "LAST_UPDATE", "windowed",
]
__version__ = "0.6.0"
