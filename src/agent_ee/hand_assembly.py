"""Value-based BOM and native orientation checks for manually populated boards."""

from decimal import Decimal, DecimalException

from .parts_manifest import load_manifest
from .storage import read_json


def _membership(params, scope):
    """A manual package must account for every physical component on its own netlist."""
    matches = []
    for check in scope["checks"]:
        if check["kind"] in ("cpl_rotation", "assembly_readiness"):
            raise ValueError("hand assembly cannot use supplier assembly checks")
        if check["kind"] == "parts_subset":
            source = check["params"]
            if (source["manifest"] == params["hand_assembly"]
                    and source["netlist_check"] == params["netlist_check"]
                    and "reference_set" not in source):
                matches.append(check["id"])
    if len(matches) != 1:
        raise ValueError("hand assembly requires one complete parts check on the same netlist and manifest")
    return matches[0]


def declared_parts(inputs, path):
    document = load_manifest(inputs, path)
    if document.get("assembly") != "hand":
        raise ValueError("hand assembly requires an explicit hand assembly parts manifest")
    instances = [(s["reference"], (part["footprint"], part["value"]))
                 for part in document["parts"] for s in part["instances"]]
    if len(dict(instances)) != len(instances):
        raise ValueError("hand assembly requires unique designators across sheets")
    return dict(instances)


def describe(ctx):
    path = ctx.params.get("hand_assembly")
    if path is not None:
        ctx.captured(path, immutable=True)
        ctx.prerequisite(_membership(ctx.params, ctx.scope), ("parts_subset",))
        declared_parts(ctx.inputs, path)


def bom_rows(ctx, components, parts):
    """Compare native XML with the declared bill before creating an unsourced BOM."""
    from .datasheet_facts import prerequisite
    from .fab_export import ascii_text, natural_key

    cid = _membership(ctx.params, ctx.scope)
    report = read_json(prerequisite(ctx, cid, "parts_subset", "parts-subset.json"))
    if report.get("outcome") != "pass" or report.get("coverage") != "complete":
        raise ValueError("hand assembly requires a passing native parts check")
    declared = declared_parts(ctx.inputs, ctx.params["hand_assembly"])
    if set(parts) != set(declared) or set(parts) != set(components):
        raise ValueError("hand assembly BOM must include every declared and native part")
    groups = {}
    for ref in sorted(parts, key=natural_key):
        part = parts[ref]
        if any(part[key] for key in ("lcsc", "partnumber", "manufacturer")) or components[ref]["orderable"]:
            raise ValueError(f"{ref}: purchasing fields require supplier assembly")
        if (part["footprint"], part["value"]) != declared[ref]:
            raise ValueError(f"{ref}: native value or footprint differs from hand assembly declaration")
        cells = tuple(ascii_text(value, ref) for value in declared[ref])
        if any(not value.strip() or value.lstrip().startswith(("=", "+", "-", "@")) for value in cells):
            raise ValueError(f"{ref}: hand assembly requires plain text for footprint and value")
        groups.setdefault(cells, []).append(ref)
    # Preserve the usual CSV header so tools can read both variants. Blank
    # purchasing columns mean the builder must choose the actual parts.
    return [[",".join(refs), footprint, str(len(refs)), value, "", "", ""]
            for (footprint, value), refs in groups.items()]


def verify(declared, footprints, bom, cpl, defects):
    """Compare the saved board, design declaration and final BOM/CPL contents.

    The shared fab consistency checks handle duplicate designators, quantity,
    position and side. Here the angle is the native footprint angle, without
    a supplier package transform. KiCad writes six decimal places in the CPL.
    """
    from .fab_export import ascii_text

    board = {fp["ref"]: fp for fp in footprints}
    listed = {ref.strip(): (row[1], row[3]) for row in bom for ref in row[0].split(",")}
    if set(listed) != set(declared) or set(cpl) != set(declared):
        defects.append(dict(code="hand_assembly_inventory", locator="BOM or CPL does not list all declared parts"))
    for ref, (footprint, value) in declared.items():
        fp = board.get(ref, {})
        if (fp.get("fpid"), fp.get("value")) != (footprint, value):
            defects.append(dict(code="hand_assembly_part", locator=f"{ref} value or footprint differs on board"))
        if listed.get(ref) != (ascii_text(footprint, ref), ascii_text(value, ref)):
            defects.append(dict(code="hand_assembly_bom", file="bom.csv",
                                locator=f"{ref} value or footprint differs in BOM"))
        try:
            angle = Decimal(str(fp["orientation_deg"]))
            exported = cpl[ref]["rotation"]
            delta = abs((angle - exported).remainder_near(360))
            if delta <= Decimal("0.000001"):
                continue
        except (KeyError, DecimalException):
            pass
        defects.append(dict(code="hand_assembly_rotation", file="cpl.csv",
                            locator=f"{ref} rotation missing or different from the saved board"))
