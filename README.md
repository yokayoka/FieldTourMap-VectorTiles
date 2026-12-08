# FieldTourMap-VectorTiles

[FieldTourMap-Sheets](https://github.com/yokayoka/FieldTourMap-Sheets) で重ねて表示するための GeoJSON タイル（`{z}/{x}/{y}.geojson`）を置く、ベクトルタイル専用のリポジトリです。GitHub Pages で配信しています。

## 収録データ

### `tiles/noto2024_rinya_hokubu/`（令和6年能登半島地震 崩壊判読データ・北部）

林野庁の崩壊判読データ（`hokubu.gpkg`）から、次の 4 レイヤーを変換したものです。ズームは 14〜16 です。

| フォルダー | 元のレイヤー | 種類 | 件数 |
| --- | --- | --- | --- |
| `collapse` | 崩壊主部 | 面 | 13,102 |
| `landslide` | 地すべり | 面 | 3,396 |
| `deposition` | 堆積域 | 面 | 11,347 |
| `runout` | 流下域 | 面 | 715 |

タイルの URL（FieldTourMap-Sheets の `Layers` シートの `urlTemplate` に書く値）:

```
https://yokayoka.github.io/FieldTourMap-VectorTiles/tiles/noto2024_rinya_hokubu/<フォルダー>/{z}/{x}/{y}.geojson
```

出典: 林野庁（崩壊判読データを加工して作成）

## タイルの作り方

geopandas・shapely・pyproj が入った Python 環境で実行します。

```
python tools/gpkg_to_geojson_tiles.py <入力.gpkg> tiles/<データセット名> <レイヤー名>=<フォルダー名> ... [--zooms 14 15 16]
```

- 入力は投影座標系（m 単位）を想定し、WGS84 に変換してタイルの範囲で切り抜きます。
- ズームごとに 1 ピクセルの半分程度の誤差で形状を単純化し、座標は小数点以下 6 桁（約 0.1 m）に丸めます。
- 不正な形状（自己交差など）は自動的に修復します。
- 地物のないタイルは作りません（FieldTourMap は 404 を「データなし」として扱います）。
