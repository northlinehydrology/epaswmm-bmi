"""EPA SWMM 5 through the Basic Model Interface (BMI 2.0), in SI units.

Not affiliated with or endorsed by the U.S. Environmental Protection Agency.
"""

from .bmi import INPUT_FLOOR, INPUT_INFLOW, INPUT_RAIN, INPUT_WITHDRAWAL, SwmmBmi
from .units import Units

__all__ = ["SwmmBmi", "Units", "INPUT_INFLOW", "INPUT_RAIN", "INPUT_WITHDRAWAL", "INPUT_FLOOR"]
__version__ = "0.3.0"
