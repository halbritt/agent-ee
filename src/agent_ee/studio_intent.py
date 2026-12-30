"""Editable, fully local starting point for the design compiler."""

from pathlib import Path
import tempfile


def offline_examples() -> list[dict]:
    """Offer hand-assembly copies of the examples shipped with the Linux app and source."""
    from .storage import read_json

    src = Path(__file__).resolve().parents[1]
    timer = src.parent / "fixtures/design-examples/555-oscillator.json"
    if src.name != "src" or not timer.is_file() or timer.is_symlink():
        return []
    design = read_json(timer)
    design["assembly"] = "hand"
    for part in design["parts"].values():
        part.pop("lcsc", None)
    return [dict(title="555 oscillator", design=design)]


def starter() -> dict:
    """Return a fresh description so callers can freely edit the form state."""
    from .design import SUPPORTED_THICKNESSES_MM

    return dict(
        id="rc-low-pass",
        title="RC low-pass filter",
        description=(
            "A passive filter for a 0–3.3 V signal. Two vertical 2.54 mm headers, "
            "a series resistor and a capacitor to ground. Hand assembly on a two-layer board."
        ),
        fields=[
            dict(id="resistance_ohm", label="Resistance", type="number", unit="Ω",
                 default=10_000, min=100, max=1_000_000, step=1),
            dict(id="capacitance_nf", label="Capacitance", type="number", unit="nF",
                 default=100, min=1, max=1_000, step=1),
            dict(id="width_mm", label="Width", type="number", unit="mm",
                 default=30, min=20, max=100, step=1),
            dict(id="height_mm", label="Height", type="number", unit="mm",
                 default=20, min=14, max=80, step=1),
            dict(id="thickness_mm", label="Board thickness", type="select", unit="mm",
                 default=1.2, options=[dict(value=t, label=f"{t:g} mm") for t in SUPPORTED_THICKNESSES_MM]),
        ],
    )


def validate_starter(values: dict) -> dict:
    """Validate dimensions, component values and a supported nominal stackup."""
    if not isinstance(values, dict):
        raise ValueError("Starter parameters must be an object")
    fields = starter()["fields"]
    extra = values.keys() - {field["id"] for field in fields}
    if extra:
        raise ValueError("Unknown starter parameters: " + ", ".join(sorted(map(str, extra))))
    normalized = {}
    for field in fields:
        key = field["id"]
        value = values.get(key, field["default"])
        if field["type"] == "select":
            choices = [option["value"] for option in field["options"]]
            if type(value) not in (int, float) or value not in choices:
                raise ValueError(f'{field["label"]} must be one of ' +
                                 ', '.join(option["label"] for option in field["options"]))
            normalized[key] = value
            continue
        if (type(value) not in (int, float) or not field["min"] <= value <= field["max"]
                or int(value) != value):
            raise ValueError(
                f'{field["label"]} must be a whole number from {field["min"]} to '
                f'{field["max"]} {field["unit"]}'
            )
        normalized[key] = int(value)
    return normalized


def starter_design(values: dict) -> dict:
    """Express the circuit, physical envelope and acceptance checks as a regular design."""
    params = validate_starter(values)
    resistance = params["resistance_ohm"]
    capacitance = params["capacitance_nf"]
    width, height = params["width_mm"], params["height_mm"]
    r_value = f"{resistance // 1000}k" if resistance % 1000 == 0 else str(resistance)
    c_value = f"{capacitance}n"
    tau_ms = resistance * capacitance / 1_000_000
    header = dict(
        lib_id="Connector_Generic:Conn_01x02",
        footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        connector=dict(rows=2, columns=1),
        value="1x02 2.54mm",
    )
    # Both signals are on pin 1 (square). KiCad measures the left edge upward.
    connectors = [
        dict(reference=ref, edge=edge, inset_mm=2.5, position_mm=position,
             rotation_deg=0, insertion="from_top")
        for ref, edge, position in (
            ("J1", "left", height / 2 + 1.27),
            ("J2", "right", height / 2 - 1.27),
        )
    ]
    markings = [
        dict(id=ref + "-" + label, text=label, layer="F.SilkS",
             anchor=dict(reference=ref, pin=pin, offset_mm=[0, offset]))
        for ref, signal in (("J1", "IN"), ("J2", "OUT"))
        for label, pin, offset in ((signal, "1", -3.2), ("GND", "2", 3.2))
    ]
    markings.append(dict(id="title", text="RC LPF", layer="F.SilkS",
                         anchor=dict(at_mm=[width / 2, 2])))
    return dict(
        schema="agent-ee.design/1", name="rc_filter", requirement_prefix="RC",
        assembly="hand",
        intent=(
            f"Filter a 0 to 3.3 V signal with a {resistance} ohm series resistor "
            f"and a {capacitance} nF shunt capacitor. The nominal time constant is "
            f"{tau_ms:g} ms with an ideal source and an unloaded output."
        ),
        board=dict(width_mm=width, height_mm=height, copper_layers=2,
                   thickness_mm=params["thickness_mm"], max_component_height_mm=12),
        parts=dict(
            J1=dict(header, group="input"), J2=dict(header, group="output"),
            R1=dict(lib_id="Device:R", footprint="Resistor_SMD:R_0603_1608Metric",
                    value=r_value, group="input"),
            C1=dict(lib_id="Device:C", footprint="Capacitor_SMD:C_0603_1608Metric",
                    value=c_value, group="output"),
        ),
        nets=dict(IN=["J1.1", "R1.1"], OUT=["R1.2", "C1.1", "J2.1"],
                  GND=["J1.2", "C1.2", "J2.2"]),
        no_connects=[], ground="GND", power_flags=["GND"],
        plane=dict(layer="B.Cu", net="GND"),
        groups=[dict(name="input", anchor="J1", title="Signal input"),
                dict(name="output", anchor="J2", title="Filtered output")],
        connectors=connectors, markings=markings, decoupling=[],
        electrical_roles=dict(differential_buses=[], offboard_controls=[]),
        functional=[
            dict(text="Both headers must have signal on pin 1 and ground on pin 2.",
                 witnesses=[dict(id=ref.lower() + "-" + pin, type="pin_net",
                                 terminal=f"{ref}.{pin}", net=net)
                            for ref, signal in (("J1", "IN"), ("J2", "OUT"))
                            for pin, net in (("1", signal), ("2", "GND"))]),
            dict(text="Connect the resistance in series and the capacitance from output to ground.",
                 witnesses=[{"id": "series", "type": "element_between", "class": "resistor",
                             "nets": ["IN", "OUT"], "value": r_value},
                            {"id": "shunt", "type": "element_between", "class": "capacitor",
                             "nets": ["OUT", "GND"], "value": c_value}]),
        ],
        rc_transient=dict(
            input_net="IN", output_net="OUT", step_v=1, stop_ms=6 * tau_ms,
            measurements=[
                dict(name="one_tau", at_ms=tau_ms, min=0.62, max=0.64),
                dict(name="five_tau", at_ms=5 * tau_ms, min=0.99, max=1.00),
            ],
        ),
        placement=dict(seeds=2, steps_per_seed=10_000, budget_s=300),
        bench=[
            "Check actual parts, ratings, tolerances, header fit and supplier fabrication limits before ordering.",
            "Measure the assembled step response with the intended source and load.",
        ],
    )


def prepare_starter(values: dict, out: Path, *, kicad_root=Path("/usr/share/kicad")) -> Path:
    """Make a complete local design bundle without a model call or supplier request."""
    return prepare_local(starter_design(values), out, kicad_root=kicad_root)


def parse_local(source: str) -> dict:
    """Only the offline hand-assembly profile is available in Studio's JSON editor."""
    from .catalog import strict_json
    from .design import validate

    if not isinstance(source, str) or not source.strip() or len(source.encode("utf-8")) > 131072:
        raise ValueError("Enter a design JSON document up to 128 KiB.")
    design = strict_json(source)
    if not isinstance(design, dict) or design.get("assembly") != "hand":
        raise ValueError('For local builds set "assembly": "hand" and omit supplier fields.')
    validate(design)
    return design


def prepare_local(design: dict, out: Path, *, kicad_root=Path("/usr/share/kicad")) -> Path:
    """Resolve stock library references and compile the local statement."""
    from .design_capture import capture_design
    from .design_compile import compile_design

    if design.get("assembly") != "hand":
        raise ValueError('Local builds require hand assembly.')
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"{out}: choose a new bundle directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".starter-", dir=out.parent) as work:
        captures = Path(work) / "captures"
        capture_design(design, captures, kicad_root=Path(kicad_root))
        return compile_design(design, captures, out)
