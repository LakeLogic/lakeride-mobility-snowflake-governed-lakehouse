"""Write the LakeRide executive report (PBIR-Legacy report.json) next to its semantic model.

    python platform/reports/make_report.py

Four pages on sm_lakeride_gold, each one story, with the same date, region, city and vehicle-type
filters on the first three:
  1. Trading      - revenue, take rate and completion at a glance, and net revenue by day.
  2. Cities       - net revenue by city and vehicle type, and how each city's marketplace performs.
  3. Exceptions   - refunds, cancellations and charges left out for lack of an FX rate: where and when.
  4. Revenue Bridge - gross revenue to net revenue, step by step, with what is left unexplained.

Every measure is a metric declared on the Gold contract its table comes from. No dates are written
into titles: the period is whatever the data holds.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "rpt_lakeride_executive.Report")

R, H, D = "gold_fact_revenue_daily", "gold_mart_marketplace_health", "gold_dim_date"
C, V, B = "gold_dim_city_master", "gold_dim_vehicle_type", "revenue_bridge"
ALIAS = {R: "r", H: "h", D: "d", C: "c", V: "v", B: "b"}
TEAL, AMBER, GREY, RED = "#0E7C86", "#D98E04", "#9AA5B1", "#C2410C"


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


def _ref(entity):
    return {"Expression": {"SourceRef": {"Source": ALIAS[entity]}}}


def m(entity, name):
    return {"Measure": {**_ref(entity), "Property": name}, "Name": f"{entity}.{name}"}


def c(entity, name):
    return {"Column": {**_ref(entity), "Property": name}, "Name": f"{entity}.{name}"}


def qref(sel):
    return sel["Name"]


def visual(name, vtype, pos, roles, title=None, order_by=None, objects=None, renames=None, categorical=False):
    """roles: {role: [select, ...]}; every entity used is added to the query's From."""
    x, y, w, h, z = pos
    selects, entities = [], []
    for sels in roles.values():
        for s in sels:
            if s not in selects:
                selects.append(s)
            ent = s["Name"].split(".", 1)[0]
            if ent not in entities:
                entities.append(ent)
    pq = {"Version": 2, "From": [{"Name": ALIAS[e], "Entity": e, "Type": 0} for e in entities], "Select": selects}
    if order_by:
        ent, col, direction = order_by
        if ent not in entities:
            pq["From"].append({"Name": ALIAS[ent], "Entity": ent, "Type": 0})
        pq["OrderBy"] = [{"Direction": direction, "Expression": {"Column": {**_ref(ent), "Property": col}}}]
    vc = {}
    if title:
        vc["title"] = [{"properties": {"show": lit("true"), "text": lit(f"'{title}'")}}]
    single = {"visualType": vtype, "projections": {k: [{"queryRef": qref(s)} for s in v] for k, v in roles.items()},
              "prototypeQuery": pq, "vcObjects": vc}
    if vtype in ("columnChart", "clusteredColumnChart", "clusteredBarChart", "waterfallChart", "lineChart"):
        objects = {**(objects or {}),
                   "categoryAxis": [{"properties": {"showAxisTitle": lit("false"),
                                                    **({"axisType": lit("'Categorical'")} if categorical else {})}}],
                   "valueAxis": [{"properties": {"showAxisTitle": lit("false")}}]}
    if objects:
        single["objects"] = objects
    if renames:
        single["columnProperties"] = {k: {"displayName": v} for k, v in renames.items()}
    cfg = {"name": name, "layouts": [{"id": 0, "position": {"x": x, "y": y, "z": z, "width": w, "height": h}}], "singleVisual": single}
    return {"x": x, "y": y, "z": z, "width": w, "height": h, "config": json.dumps(cfg)}


def textbox(name, pos, lines):
    x, y, w, h, z = pos
    paras = [{"textRuns": [{"value": ln, "textStyle": {"fontWeight": "bold", "fontSize": "14pt"} if i == 0 else {"fontSize": "10pt"}}]}
             for i, ln in enumerate(lines)]
    cfg = {"name": name, "layouts": [{"id": 0, "position": {"x": x, "y": y, "z": z, "width": w, "height": h}}],
           "singleVisual": {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paras}}]}}}
    return {"x": x, "y": y, "z": z, "width": w, "height": h, "config": json.dumps(cfg)}


CARD = {"labels": [{"properties": {"labelDisplayUnits": lit("1D"), "fontSize": lit("22D")}}],
        "categoryLabels": [{"properties": {"show": lit("false")}}]}


def card(name, entity, measure, x, y, w, z, label):
    return visual(name, "card", (x, y, w, 96, z), {"Values": [m(entity, measure)]}, label, objects=CARD)


def slicer(name, entity, column, x, y, w, z, label):
    return visual(name, "slicer", (x, y, w, 76, z), {"Values": [c(entity, column)]}, label,
                  objects={"data": [{"properties": {"mode": lit("'Dropdown'")}}],
                           "header": [{"properties": {"show": lit("false")}}],
                           "items": [{"properties": {"textSize": lit("9D")}}]})


def colors(*hexes):
    """Series colours in measure order (dataPoint per series)."""
    # The first colour is also the chart's default: a single-series chart ignores a series selector.
    first = {"properties": {"defaultColor": {"solid": {"color": lit(f"'{hexes[0][1]}'")}}}}
    return {"dataPoint": [first] + [{"properties": {"fill": {"solid": {"color": lit(f"'{h}'")}}},
                                     "selector": {"metadata": sel}} for sel, h in hexes]}


NOTE = "LakeRide, a fictional ride-hailing company. Synthetic data, pounds."
DATE_RANGE = visual("fsd", "slicer", (430, 4, 316, 92, 24), {"Values": [c(D, "full_date")]}, "Dates",
                    objects={"data": [{"properties": {"mode": lit("'Between'")}}],
                             "header": [{"properties": {"show": lit("false")}}],
                             "date": [{"properties": {"textSize": lit("9D")}}],
                             "slider": [{"properties": {"show": lit("true")}}]})  # drag to set the range
FILTERS = [DATE_RANGE, slicer("fs0", C, "region", 760, 12, 160, 20, "Region"), slicer("fs1", C, "city_name", 928, 12, 160, 21, "City"),
           slicer("fs2", V, "vehicle_type_name", 1096, 12, 160, 22, "Vehicle type")]


def page_filters(prefix):
    out = []
    for v in FILTERS:
        cfg = json.loads(v["config"])
        cfg["name"] = prefix + cfg["name"]
        out.append({**v, "config": json.dumps(cfg)})
    return out


trading = [
    textbox("p0t", (24, 8, 396, 84, 0), ["Trading", NOTE + " Vehicle type filters revenue only; the marketplace is per city."]),
    *page_filters("p0"),
    card("p0c0", R, "Gross Revenue", 24, 100, 240, 1, "Gross revenue"),
    card("p0c1", R, "Net Revenue", 272, 100, 240, 2, "Net revenue"),
    card("p0c2", R, "Take Rate", 520, 100, 240, 3, "Take rate"),
    card("p0c3", R, "Charged Trips", 768, 100, 240, 4, "Charged trips"),
    card("p0c4", H, "Completion Rate", 1016, 100, 240, 5, "Completion rate"),
    visual("p0day", "columnChart", (24, 212, 760, 488, 6), {"Category": [c(D, "full_date")], "Y": [m(R, "Net Revenue")]},
           "Net revenue by day", order_by=(D, "full_date", 1), objects=colors((f"{R}.Net Revenue", TEAL))),
    visual("p0wk", "clusteredColumnChart", (800, 212, 456, 488, 7), {"Category": [c(D, "day_abbrev")], "Y": [m(R, "Average Daily Net Revenue")]},
           "Average net revenue by weekday", order_by=(D, "iso_weekday", 0), categorical=True,
           objects=colors((f"{R}.Average Daily Net Revenue", TEAL))),
]

cities = [
    textbox("p1t", (24, 8, 396, 84, 0), ["Cities", NOTE + " Where revenue comes from, and how each city's marketplace performs."]),
    *page_filters("p1"),
    visual("p1mx", "pivotTable", (24, 100, 760, 600, 1),
           {"Rows": [c(C, "city_name")], "Columns": [c(V, "vehicle_type_name")], "Values": [m(R, "Net Revenue")]},
           "Net revenue by city and vehicle type", order_by=(C, "city_name", 1)),
    visual("p1rate", "clusteredBarChart", (800, 100, 456, 296, 2), {"Category": [c(C, "city_name")], "Y": [m(H, "Completion Rate")]},
           "Completion rate by city", order_by=(C, "city_name", 1), categorical=True, objects=colors((f"{H}.Completion Rate", TEAL))),
    visual("p1trip", "clusteredBarChart", (800, 404, 456, 296, 3), {"Category": [c(C, "city_name")], "Y": [m(R, "Net Revenue Per Charged Trip")]},
           "Net revenue per charged trip by city", order_by=(C, "city_name", 1), categorical=True,
           objects=colors((f"{R}.Net Revenue Per Charged Trip", GREY))),
]

exceptions = [
    textbox("p2t", (24, 8, 396, 84, 0), ["Exceptions", NOTE + " Refunds, cancelled trips, and charges left out because their day had no FX rate."]),
    *page_filters("p2"),
    card("p2c0", R, "Refund Amount", 24, 100, 240, 1, "Refunds"),
    card("p2c1", R, "Refund Rate", 272, 100, 240, 2, "Refund rate"),
    card("p2c2", H, "Cancellation Rate", 520, 100, 240, 3, "Cancellation rate"),
    card("p2c3", R, "Unconverted Charges", 768, 100, 240, 4, "Charges with no FX rate"),
    card("p2c4", R, "Days With Unconverted Charges", 1016, 100, 240, 5, "Days with such charges"),
    visual("p2day", "lineChart", (24, 212, 620, 488, 6), {"Category": [c(D, "full_date")], "Y": [m(R, "Refund Rate"), m(H, "Cancellation Rate")]},
           "Refund and cancellation rate by day", order_by=(D, "full_date", 1),
           objects=colors((f"{R}.Refund Rate", AMBER), (f"{H}.Cancellation Rate", RED))),
    visual("p2tbl", "tableEx", (660, 212, 596, 488, 7),
           {"Values": [c(H, "kpi_date"), c(C, "city_name"), c(H, "requested_trips"), c(H, "cancelled_trips"), m(H, "Cancellation Rate")]},
           "Every city-day, most cancelled first", order_by=(H, "cancelled_trips", 2),
           renames={f"{H}.kpi_date": "Day", f"{C}.city_name": "City", f"{H}.requested_trips": "Requested",
                    f"{H}.cancelled_trips": "Cancelled", f"{H}.Cancellation Rate": "Rate"}),
]

bridge = [
    textbox("p3t", (24, 8, 396, 84, 0), ["Revenue Bridge", "Gross revenue is the platform's commission plus the driver share; refunds come off to give net revenue. The residual is what the steps do not explain."]),
    *page_filters("p3"),
    card("p3c0", R, "Gross Revenue", 24, 100, 300, 1, "Gross revenue"),
    card("p3c1", R, "Net Revenue", 340, 100, 300, 2, "Net revenue (stored)"),
    card("p3c2", R, "Driver Share Of Gross", 656, 100, 300, 3, "Driver share of gross"),
    card("p3c3", B, "Bridge Residual", 972, 100, 284, 4, "Left unexplained"),
    visual("p3wf", "waterfallChart", (24, 212, 560, 488, 5), {"Category": [c(B, "step")], "Y": [m(B, "Waterfall Amount")]},
           "Gross to net, step by step (the last bar is net revenue)", order_by=(B, "step_order", 1),
           objects={"labels": [{"properties": {"show": lit("true"), "labelDisplayUnits": lit("1D")}}]}),
    visual("p3tbl", "tableEx", (600, 212, 656, 488, 6),
           {"Values": [c(B, "step"), m(B, "Bridge Amount"), c(B, "reason")]},
           "What each step is", order_by=(B, "step_order", 1),
           objects={"total": [{"properties": {"totals": lit("false")}}],
                    "values": [{"properties": {"wordWrap": lit("true")}}]},
           renames={f"{B}.step": "Step", f"{B}.Bridge Amount": "Pounds", f"{B}.reason": "What it is"}),
]


def section(name, display, visuals):
    return {"name": name, "displayName": display, "width": 1280, "height": 720, "config": json.dumps({"visibility": 0}),
            "displayOption": 1, "filters": "[]", "visualContainers": visuals}


report = {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/1.0.0/schema.json",
    "config": json.dumps({"version": "5.43", "themeCollection": {"baseTheme": {"name": "CY24SU10"}},
                          "settings": {"defaultFilterActionIsDataFilter": True}}),
    "layoutOptimization": 0,
    "sections": [section("page00", "Trading", trading), section("page01", "Cities", cities),
                 section("page02", "Exceptions", exceptions), section("page03", "Revenue Bridge", bridge)],
}

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
    json.dump(report, f, indent=2, ensure_ascii=False)
with open(os.path.join(OUT, "definition.pbir"), "w", encoding="utf-8") as f:
    json.dump({"version": "4.0", "datasetReference": {"byPath": {"path": "../sm_lakeride_gold.SemanticModel"}}}, f, indent=2)
with open(os.path.join(OUT, ".platform"), "w", encoding="utf-8") as f:
    json.dump({"$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
               "metadata": {"type": "Report", "displayName": "rpt_lakeride_executive"},
               "config": {"version": "2.0", "logicalId": "2b7f3d1a-8c4e-5f60-9a1b-3c5d7e9f0a12"}}, f, indent=2)
print("written", OUT)
