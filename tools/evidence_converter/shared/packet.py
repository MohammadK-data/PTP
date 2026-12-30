"""The output every layout fills in, so all counties end up with the same JSON."""


def empty_fields():
    return {"ocr_pages": [], "property_id": None, "submission_date": None, "owner": None, "agent": None,
            "appeal": None, "values": {}, "land_sales": [],
            "subject": {"situs": None, "legal_description": None, "taxing_units": None, "year_built": None,
                        "living_area_sqft": None, "land_sqft": None, "legal_acres": None}}


def add_page(grids, columns, summary):
    """Merge a page into the comp grid it continues. If a comp number now holds another
    property, it is a second grid (e.g. for a second building)."""
    for grid in grids:
        if all(grid["columns"].get(n, {}).get("prop_id") in (None, c.get("prop_id")) for n, c in columns.items()):
            break
    else:
        grid = {"columns": {}, "summary": {}}
        grids.append(grid)
    for name, values in columns.items():
        target = grid["columns"].setdefault(name, {})
        for key, value in values.items():
            if key == "adjustments":
                target.setdefault(key, {}).update(value)
            elif key != "situs_address" or len(str(value)) > len(str(target.get(key, ""))):
                target[key] = value
    grid["summary"].update(summary)


def as_comparison(columns, summary):
    """{"subject": ..., "comp_1": ...} -> what goes in the JSON, or None if there are no comps."""
    comps = [{"comp": int(name.split("_")[1]), **values} for name, values in columns.items() if name != "subject"]
    return {"subject": columns.get("subject"), "comps": comps, "summary": summary} if comps else None
