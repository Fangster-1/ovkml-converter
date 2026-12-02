import json
import shutil
import zipfile
from pathlib import Path

import pytest
import shapefile

from ovkml_converter.convert.conversion_service import convert_file, parse_input
from ovkml_converter.models.geo_objects import CoordType, GeoType
from ovkml_converter.parsers import OvkmlParser
from ovkml_converter.transforms.coordinate_transform import transform_point

FIXTURES = Path(__file__).parent / "fixtures"


def _write_kml(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        + body + '</Document></kml>', encoding="utf-8",
    )
    return path


def _point(coordinates, coord_type=""):
    return (f'<Placemark><OvCoordType>{coord_type}</OvCoordType>'
            f'<Point><coordinates>{coordinates}</coordinates></Point></Placemark>')


def test_nested_multigeometry_and_holes_survive_conversion(tmp_path):
    source = _write_kml(tmp_path / "source.ovkml", """
        <name>文档</name>
        <OvCoordType>GCJ02</OvCoordType>
        <Folder><name>父</name><Folder><name>子</name>
          <Placemark><name>多部件</name>
            <description>原始备注</description>
            <ExtendedData><Data name="NAME"><value>自定义名称</value></Data></ExtendedData>
            <MultiGeometry>
              <Point><coordinates>113,23,8.5</coordinates></Point>
              <MultiGeometry>
                <LineString><coordinates>113,23,10 114,24,20</coordinates></LineString>
                <Polygon>
                  <outerBoundaryIs><LinearRing><coordinates>113,23 114,23 114,24 113,24</coordinates></LinearRing></outerBoundaryIs>
                  <innerBoundaryIs><LinearRing><coordinates>113.1,23.1 113.2,23.1 113.2,23.2 113.1,23.2</coordinates></LinearRing></innerBoundaryIs>
                </Polygon>
              </MultiGeometry>
            </MultiGeometry>
          </Placemark>
        </Folder></Folder>
    """ + _point("112,22", "CGCS2000"))
    out = tmp_path / "out"
    result = convert_file(source, CoordType.CGCS2000, CoordType.WGS84, ["kml", "shp", "dxf"], out)
    assert result["source_crs"] == CoordType.UNKNOWN
    assert result["output_crs"] == {
        "kml": CoordType.WGS84, "shp": CoordType.CGCS2000, "dxf": CoordType.CGCS2000,
    }

    kml = OvkmlParser().parse(out / "source.ovkml.kml")
    assert kml.coord_type == CoordType.WGS84
    assert [folder.name for folder in kml.folders] == ["文档", "父 / 子"]
    direct, point, line, polygon = kml.get_all_objects()
    assert [point.geo_type, line.geo_type, polygon.geo_type] == [
        GeoType.POINT, GeoType.LINE, GeoType.POLYGON,
    ]
    assert point.attributes["NAME"] == "自定义名称"
    assert point.description == "原始备注"
    assert point.coordinates[0].alt == 8.5
    assert (direct.coordinates[0].lon, direct.coordinates[0].lat) == (112, 22)
    for ring in [polygon.coordinates, *polygon.inner_rings]:
        assert len(ring) == 5
        assert ring[0] == ring[-1]
    assert len(polygon.inner_rings) == 1
    assert (polygon.inner_rings[0][0].lon, polygon.inner_rings[0][0].lat) == pytest.approx(
        transform_point(113.1, 23.1, CoordType.GCJ02, CoordType.WGS84)
    )

    with shapefile.Reader(str(out / "source.ovkml_polygons.shp")) as polygons:
        assert list(polygons.shape(0).parts) == [0, 5]
        assert len(polygons.shape(0).__geo_interface__["coordinates"]) == 2
        assert polygons.record(0)["NAME"] == "多部件"
        assert polygons.record(0)["NAME1"] == "自定义名称"
    with shapefile.Reader(str(out / "source.ovkml_lines.shp")) as lines:
        assert lines.shapeType == shapefile.POLYLINEZ
        assert list(lines.shape(0).z) == [10, 20]
    with shapefile.Reader(str(out / "source.ovkml_points.shp")) as points:
        assert points.shapeType == shapefile.POINTZ
        assert list(points.shape(1).z) == [8.5]
    dxf = (out / "source.ovkml.dxf").read_text(encoding="gbk").splitlines()
    assert dxf.count("POLYLINE") == 3
    assert "ANSI_936" in dxf


def test_kept_mixed_crs_requires_an_explicit_shp_or_dxf_target(tmp_path):
    source = _write_kml(tmp_path / "mixed.ovkml", _point("113,23", "WGS84") + _point("114,24", "GCJ02"))
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="不同的坐标系"):
        convert_file(source, CoordType.UNKNOWN, CoordType.CGCS2000, ["kml", "shp"], out)
    assert not out.exists()
    convert_file(source, CoordType.UNKNOWN, CoordType.CGCS2000, ["kml"], out)
    assert (out / "mixed.ovkml.kml").is_file()


@pytest.mark.parametrize("coordinates", ["113,23 bad", "nan,23", "181,23", "113,91", "113,23,inf"])
def test_invalid_kml_coordinates_fail_without_outputs(tmp_path, coordinates):
    source = _write_kml(tmp_path / "invalid.ovkml", _point(coordinates, "WGS84"))
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="要素"):
        convert_file(source, CoordType.WGS84, CoordType.CGCS2000, ["kml"], output)
    assert not output.exists()


def test_ovjsn_uses_outer_type_and_manual_crs_when_marker_missing(tmp_path):
    source = tmp_path / "outer.ovjsn"
    source.write_text(json.dumps({"ObjItems": [
        {"Type": 7, "Object": {"ObjectDetail": {"Lng": "113", "Lat": "23", "Altitude": "18"}}},
        {"Type": 7, "Object": {"ObjectDetail": {"Lng": 114, "Lat": 24, "Gcj02": 0}}},
    ]}), encoding="utf-8-sig")
    output = tmp_path / "out"
    result = convert_file(source, CoordType.WGS84, CoordType.GCJ02, ["kml"], output)
    assert result["source_crs"] == CoordType.UNKNOWN
    first, second = OvkmlParser().parse(output / "outer.ovjsn.kml").get_all_objects()
    assert first.coordinates[0].alt == 18
    assert (first.coordinates[0].lon, first.coordinates[0].lat) == pytest.approx(
        transform_point(113, 23, CoordType.GCJ02, CoordType.WGS84)
    )
    assert (second.coordinates[0].lon, second.coordinates[0].lat) == (114, 24)


def test_ovjsn_rejects_an_incomplete_coordinate_pair(tmp_path):
    source = tmp_path / "odd.ovjsn"
    source.write_text(json.dumps({"ObjItems": [
        {"Type": 8, "Object": {"ObjectDetail": {"Latlng": [23, 113, 24, 114, 25]}}},
    ]}), encoding="utf-8")
    with pytest.raises(ValueError, match="第 1 个对象.*Latlng"):
        parse_input(source)


def test_ovkmz_prefers_doc_kml_and_rejects_ambiguous_archives(tmp_path):
    source = tmp_path / "bundle.ovkmz"
    main = _write_kml(tmp_path / "main.ovkml", _point("113,23", "WGS84"))
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("extra.kml", "unrelated content")
        archive.write(main, "doc.kml")
    assert parse_input(source).get_object_count() == 1
    with zipfile.ZipFile(source, "w") as archive:
        archive.write(main, "first.kml")
        archive.write(main, "second.kml")
    with pytest.raises(ValueError, match="多个 KML 文件"):
        parse_input(source)


def test_batch_conversion_does_not_overwrite_same_names(tmp_path):
    first = _write_kml(tmp_path / "one" / "same.ovkml", _point("113,23", "WGS84"))
    second = _write_kml(tmp_path / "two" / "same.ovkml", _point("114,24", "WGS84"))
    third = _write_kml(tmp_path / "three" / "same_2.ovkml", _point("115,25", "WGS84"))
    batch = [first, second, third]
    out = tmp_path / "out"
    for source in batch:
        convert_file(source, CoordType.UNKNOWN, CoordType.WGS84, ["kml"], out, sibling_files=batch)
    assert {path.name: OvkmlParser().parse(path).get_all_objects()[0].coordinates[0].lon
            for path in out.glob("*.kml")} == {
        "same.ovkml.kml": 113, "same_3.ovkml.kml": 114, "same_2.ovkml.kml": 115,
    }


def test_publish_failure_restores_existing_outputs(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    kml = out / "same.ovkml.kml"
    dxf = out / "same.ovkml.dxf"
    kml.write_text("existing KML", encoding="utf-8")
    dxf.write_text("existing DXF", encoding="utf-8")
    source = _write_kml(tmp_path / "same.ovkml", _point("113,23", "WGS84"))
    replace = Path.replace

    def fail_new_kml(path, destination):
        if path.name == kml.name and destination == kml and "backup" not in path.parent.name:
            raise PermissionError("output in use")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", fail_new_kml)
    with pytest.raises(PermissionError, match="output in use"):
        convert_file(source, CoordType.UNKNOWN, CoordType.WGS84, ["kml", "dxf", "shp"], out)
    assert kml.read_text(encoding="utf-8") == "existing KML"
    assert dxf.read_text(encoding="utf-8") == "existing DXF"
    assert set(out.iterdir()) == {kml, dxf}


def test_ovobj_does_not_borrow_crs_from_another_directory(tmp_path):
    source = tmp_path / "point.ovobj"
    shutil.copyfile(FIXTURES / "测试点.ovobj", source)
    unrelated = _write_kml(tmp_path / "other" / "point.ovkml", _point("113,23", "WGS84"))
    result = convert_file(source, CoordType.UNKNOWN, CoordType.GCJ02, ["kml"], tmp_path / "out",
                          sibling_files=[source, unrelated])
    assert result["source_crs"] == CoordType.GCJ02


def test_bd09_offset_policy_keeps_outside_coordinates():
    for source, target in [(CoordType.BD09, CoordType.WGS84), (CoordType.GCJ02, CoordType.BD09)]:
        assert transform_point(2.35, 48.86, source, target) == (2.35, 48.86)
