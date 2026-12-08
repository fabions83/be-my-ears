# Stub mínimo do mir_eval.transcription.
import numpy as np
import numpy.typing as npt

def precision_recall_f1_overlap(
    ref_intervals: npt.NDArray[np.float64],
    ref_pitches: npt.NDArray[np.float64],
    est_intervals: npt.NDArray[np.float64],
    est_pitches: npt.NDArray[np.float64],
    onset_tolerance: float = ...,
    pitch_tolerance: float = ...,
    offset_ratio: float | None = ...,
    offset_min_tolerance: float = ...,
    strict: bool = ...,
    beta: float = ...,
) -> tuple[float, float, float, float]: ...
