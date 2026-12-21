"""Write gold tables as GIS-ready files and a standalone web map.

The GeoJSON and CSV outputs load directly into ArcGIS Online / ArcGIS Pro,
QGIS, or any web-mapping library as point layers.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from .config import PARAMETERS
from .warehouse import Warehouse

STATUS_COLORS = {"healthy": "#2e7d32", "degraded": "#f9a825", "faulty": "#c62828",
                 "no_data": "#9e9e9e"}


def _clean(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return value


def latest_values(wh: Warehouse) -> pd.DataFrame:
    """Most recent measured hourly value per station, one column per parameter."""
    latest = wh.con.execute("""
        SELECT site_no, parameter_cd, arg_max(value_observed, hour) AS value
        FROM silver.readings_hourly
        WHERE value_observed IS NOT NULL
        GROUP BY ALL
    """).df()
    if latest.empty:
        return pd.DataFrame(columns=["site_no"])
    latest["name"] = latest["parameter_cd"].map(
        lambda c: PARAMETERS[c].name if c in PARAMETERS else f"p{c}")
    return latest.pivot(index="site_no", columns="name", values="value").reset_index()


def stations_geojson(wh: Warehouse) -> dict:
    stations = wh.table("gold.station_health").merge(latest_values(wh), on="site_no", how="left")
    reasons = wh.con.execute("""
        SELECT site_no, string_agg(parameter_cd || ': ' || reasons, ' | ') AS issues
        FROM gold.sensor_health WHERE status <> 'healthy' GROUP BY site_no
    """).df()
    stations = stations.merge(reasons, on="site_no", how="left")
    features = []
    for row in stations.to_dict("records"):
        lon, lat = row.pop("longitude"), row.pop("latitude")
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {k: _clean(v) for k, v in row.items()},
        })
    return {"type": "FeatureCollection", "features": features}


MAP_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Water quality sensor health</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
 html,body,#map{height:100%;margin:0;font-family:system-ui,sans-serif}
 .legend{background:#fff;padding:8px 10px;border-radius:4px;line-height:1.6;box-shadow:0 0 4px #0003}
 .dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
 table{border-collapse:collapse;font-size:12px} td{padding:1px 6px 1px 0}
</style></head><body><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const data = __GEOJSON__;
const colors = __COLORS__;
const map = L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {attribution: '&copy; OpenStreetMap contributors; sensor data: USGS NWIS'}).addTo(map);
function esc(s){const d=document.createElement('div');d.textContent=String(s);return d.innerHTML;}
const layer = L.geoJSON(data, {
  pointToLayer: (f, ll) => L.circleMarker(ll, {radius: 7, weight: 1, color: '#222',
    fillColor: colors[f.properties.status] || '#777', fillOpacity: 0.9}),
  onEachFeature: (f, l) => {
    const p = f.properties;
    const skip = new Set(['station_name', 'huc8', 'county_fips']);
    let rows = '';
    for (const [k, v] of Object.entries(p)) {
      if (v === null || skip.has(k)) continue;
      rows += '<tr><td>' + esc(k) + '</td><td><b>' + esc(v) + '</b></td></tr>';
    }
    l.bindPopup('<b>' + esc(p.station_name) + '</b><table>' + rows + '</table>');
  }
}).addTo(map);
map.fitBounds(layer.getBounds().pad(0.05));
const legend = L.control({position: 'bottomright'});
legend.onAdd = () => { const d = L.DomUtil.create('div', 'legend');
  d.innerHTML = Object.entries(colors).map(([k, c]) =>
    '<span class="dot" style="background:' + c + '"></span>' + k).join('<br>'); return d; };
legend.addTo(map);
</script></body></html>
"""


def write_outputs(wh: Warehouse, out_dir: str | Path) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    geojson = stations_geojson(wh)
    paths = {
        "stations_geojson": out / "stations.geojson",
        "sensor_health_csv": out / "sensor_health.csv",
        "county_summary_csv": out / "county_summary.csv",
        "map_html": out / "map.html",
    }
    paths["stations_geojson"].write_text(json.dumps(geojson), encoding="utf-8")
    wh.table("gold.sensor_health").to_csv(paths["sensor_health_csv"], index=False)
    if wh.has_table("gold", "county_summary"):
        (wh.table("gold.county_summary").sort_values("population_served", ascending=False)
         .to_csv(paths["county_summary_csv"], index=False))
    else:
        paths.pop("county_summary_csv")
    html = (MAP_TEMPLATE
            .replace("__GEOJSON__", json.dumps(geojson).replace("</", "<\\/"))
            .replace("__COLORS__", json.dumps(STATUS_COLORS)))
    paths["map_html"].write_text(html, encoding="utf-8")
    return paths
