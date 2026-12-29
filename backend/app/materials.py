"""Versioned printed specimen data shared by the API and the offline FEM worker.

Keep names immutable: they identify the data sheet in confirmed plans and revisions.
Strengths are typical tensile results, never design allowables. The divisor is an
application heuristic for comparing designs, not a supplier specification.
"""

from dataclasses import asdict, dataclass

DEFAULT_YOUNG_MPA = 3000.0
POISSON = 0.35  # Common isotropic modelling assumption, not from the data sheets.
REFERENCE_DIVISOR = 4


@dataclass(frozen=True)
class Filament:
    name: str
    tensile_xy_mpa: int
    tensile_z_mpa: int
    young_mpa: int  # Z-direction Young's modulus, used for the entire solid.
    source: str

    @property
    def reference_mpa(self) -> float:
        return min(self.tensile_xy_mpa, self.tensile_z_mpa) / REFERENCE_DIVISOR


# Bambu Lab Technical Data Sheets, mechanical properties (100% infill specimens).
_FILAMENTS = (
    Filament(
        "拓竹 PLA Basic V3.0",
        35,
        31,
        2060,
        "https://store.bblcdn.com/s1/default/58b85d0f3db94878854a28fdb8a0006e/Bambu_PLA_Basic_Technical_Data_Sheet.pdf",
    ),
    Filament(
        "拓竹 PLA Matte V3.0",
        30,
        22,
        1670,
        "https://store.bblcdn.com/s7/default/5b061f2feeac4ba88f355a33248bbda7/Bambu_PLA_Matte_Technical_Data_Sheet.pdf",
    ),
    Filament(
        "拓竹 PETG Basic V3.0",
        51,
        35,
        2550,
        "https://store.bblcdn.com/s7/default/696ec1d873084d049c735f3defc4610c/Bambu_PETG_Basic_Technical_Data_Sheet.pdf",
    ),
    Filament(
        "拓竹 PETG HF V1.0",
        34,
        23,
        1540,
        "https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
    ),
    Filament(
        "拓竹 ABS V3.0",
        33,
        28,
        1960,
        "https://store.bblcdn.com/s7/default/23b4cf2b83d5470bb96d19970b5f3ae8/Bambu_ABS_Technical_Data_Sheet_V3.pdf",
    ),
    Filament(
        "拓竹 ASA V3.0",
        37,
        31,
        2120,
        "https://store.bblcdn.com/ad7b08230c164e72856cffbe06bb7dc9.pdf",
    ),
)
FILAMENTS = {item.name: item for item in _FILAMENTS}


def catalog() -> list[dict]:
    return [
        {**asdict(f), "reference_mpa": f.reference_mpa, "reference_divisor": REFERENCE_DIVISOR}
        for f in FILAMENTS.values()
    ]


def young_mpa(material: str | None) -> float:
    return DEFAULT_YOUNG_MPA if material is None else FILAMENTS[material].young_mpa
