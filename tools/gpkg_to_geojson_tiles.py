"""GeoPackage のレイヤーを FieldTourMap 用の GeoJSON タイル（{z}/{x}/{y}.geojson）に変換する。

使い方（geopandas・shapely・pyproj が入った環境で実行）:
    python tools/gpkg_to_geojson_tiles.py <入力.gpkg> <出力フォルダー> <レイヤー名>=<出力名> [...]
        [--zooms 14 15 16]

- 入力の座標系から WGS84（EPSG:4326）に変換し、タイルの範囲で切り抜いて書き出す。
- ズームごとに、1ピクセルの半分程度の許容誤差で形状を単純化してデータ量を抑える。
- 地物のないタイルは書き出さない（FieldTourMap は 404 を「データなし」として扱う）。
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
from shapely.geometry import box, mapping
from shapely.ops import unary_union

# 地球の赤道全周（m）。Web メルカトルの 1 ピクセルの地上距離の計算に用いる。
EARTH_CIRCUMFERENCE_M = 40_075_016.686
TILE_SIZE = 256
COORDINATE_DECIMALS = 6  # 約 0.1 m


def tile_range(min_lng: float, min_lat: float, max_lng: float, max_lat: float, z: int):
    """境界ボックスに重なるタイル番号 (x, y) を列挙する。"""

    def to_tile(lng: float, lat: float) -> tuple[int, int]:
        n = 2**z
        x = int((lng + 180.0) / 360.0 * n)
        lat_rad = math.radians(lat)
        y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
        return min(max(x, 0), n - 1), min(max(y, 0), n - 1)

    x0, y0 = to_tile(min_lng, max_lat)
    x1, y1 = to_tile(max_lng, min_lat)
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            yield x, y


def tile_bounds(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    n = 2**z

    def lat_of(yy: int) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))

    return x / n * 360.0 - 180.0, lat_of(y + 1), (x + 1) / n * 360.0 - 180.0, lat_of(y)


def round_coords(obj):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(v, COORDINATE_DECIMALS) for v in obj]
        return [round_coords(v) for v in obj]
    return obj


POLYGONAL = ("Polygon", "MultiPolygon")


def drop_slivers(geom, polygonal: bool):
    """切り抜きでタイル境界上に生じた線・点を取り除く（面データの場合は面だけを残す）。"""
    if geom.is_empty:
        return None
    if not polygonal:
        return geom
    if geom.geom_type in POLYGONAL:
        return geom
    parts = [g for g in getattr(geom, "geoms", []) if g.geom_type in POLYGONAL]
    return unary_union(parts) if parts else None


def clean_properties(row) -> dict:
    props = {}
    for key, value in row.items():
        if key == "geometry":
            continue
        if hasattr(value, "item"):  # numpy の数値型を Python の型へ
            value = value.item()
        if isinstance(value, float) and math.isnan(value):
            value = None
        props[key] = value
    return props


def build_tiles(gdf: gpd.GeoDataFrame, out_dir: Path, zooms: list[int]) -> dict:
    stats = {}
    # 判読データには自己交差等の不正な形状が含まれることがあるため、先に修復する。
    gdf = gdf.copy()
    gdf["geometry"] = gdf.geometry.make_valid()
    polygonal = bool(gdf.geom_type.isin(POLYGONAL + ("GeometryCollection",)).all())
    center_lat = gdf.to_crs(4326).union_all().centroid.y if len(gdf) else 0
    for z in zooms:
        # 1 ピクセルの地上距離（m）の半分を単純化の許容誤差にする（入力は投影座標系 m 前提）
        pixel_m = EARTH_CIRCUMFERENCE_M * math.cos(math.radians(center_lat)) / (TILE_SIZE * 2**z)
        simplified = gdf.copy()
        simplified["geometry"] = (
            gdf.geometry.simplify(pixel_m / 2, preserve_topology=True).make_valid()
        )
        simplified = simplified[~simplified.geometry.is_empty].to_crs(4326)

        buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
        for idx, geom in zip(simplified.index, simplified.geometry):
            for xy in tile_range(*geom.bounds, z):
                buckets[xy].append(idx)

        written = 0
        total_bytes = 0
        for (x, y), indices in buckets.items():
            clip = box(*tile_bounds(x, y, z))
            features = []
            for idx in indices:
                source = simplified.at[idx, "geometry"]
                geom = drop_slivers(source.intersection(clip), polygonal)
                if geom is None:
                    continue
                gj = mapping(geom)
                features.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": gj["type"], "coordinates": round_coords(gj["coordinates"])},
                        "properties": clean_properties(simplified.loc[idx]),
                    }
                )
            if not features:
                continue
            path = out_dir / str(z) / str(x) / f"{y}.geojson"
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(
                {"type": "FeatureCollection", "features": features},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            path.write_text(text, encoding="utf-8")
            written += 1
            total_bytes += len(text.encode("utf-8"))
        stats[z] = {"tiles": written, "bytes": total_bytes}
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("gpkg")
    parser.add_argument("out_dir")
    parser.add_argument("layers", nargs="+", help="<GPKGのレイヤー名>=<出力フォルダー名>")
    parser.add_argument("--zooms", nargs="+", type=int, default=[14, 15, 16])
    args = parser.parse_args()

    for spec in args.layers:
        layer, name = spec.split("=", 1)
        gdf = gpd.read_file(args.gpkg, layer=layer)
        if gdf.crs is None or gdf.crs.is_geographic:
            raise SystemExit(f"{layer}: 投影座標系（m単位）のデータを想定しています: {gdf.crs}")
        stats = build_tiles(gdf, Path(args.out_dir) / name, args.zooms)
        for z, s in stats.items():
            print(f"{name} z{z}: {s['tiles']} tiles, {s['bytes'] / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
