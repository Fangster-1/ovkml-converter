import re
from pathlib import Path

import shapefile

from ..models.geo_objects import CoordType, GeoDocument, GeoType, orient_ring

PRJ_TEMPLATES = {
    CoordType.WGS84: 'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]',
    CoordType.CGCS2000: 'GEOGCS["GCS_China_Geodetic_Coordinate_System_2000",DATUM["D_China_2000",SPHEROID["CGCS2000",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]',
    CoordType.GCJ02: 'GEOGCS["GCS_GCJ_02",DATUM["D_GCJ_02",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]',
    CoordType.BD09: 'GEOGCS["GCS_BD_09",DATUM["D_BD_09",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]',
}
_FIXED_FIELDS = [('NAME', 100), ('DESC', 254), ('FOLDER', 100)]
_LAYERS = {
    GeoType.POINT: ('points', shapefile.POINT, shapefile.POINTZ),
    GeoType.LINE: ('lines', shapefile.POLYLINE, shapefile.POLYLINEZ),
    GeoType.POLYGON: ('polygons', shapefile.POLYGON, shapefile.POLYGONZ),
}


def _field_text(value, width):
    text = '' if value is None else str(value)
    return text.encode('utf-8')[:width].decode('utf-8', errors='ignore')


class ShpWriter:
    def write(self, doc: GeoDocument, filepath: str):
        groups = {geo_type: [] for geo_type in _LAYERS}
        for folder in doc.folders:
            for obj in folder.objects:
                groups[obj.geo_type].append((obj, folder.name))

        base = Path(filepath)
        for geo_type, items in groups.items():
            if not items:
                continue
            label, kind, kind_z = _LAYERS[geo_type]
            path = base.with_name(f'{base.stem}_{label}.shp')
            has_z = any(
                point.alt for obj, _ in items
                for ring in (obj.coordinates, *obj.inner_rings) for point in ring
            )
            self._write_layer(path, items, kind_z if has_z else kind, has_z)
            self._write_sidecars(path, doc.coord_type)

    def _write_sidecars(self, path, coord_type):
        if coord_type in PRJ_TEMPLATES:
            path.with_suffix('.prj').write_text(PRJ_TEMPLATES[coord_type], encoding='utf-8')
        path.with_suffix('.cpg').write_text('UTF-8', encoding='utf-8')

    def _attr_fields(self, items):
        """分配唯一的 DBF 字段名，保留系统字段。"""
        keys = dict.fromkeys(key for obj, _ in items for key in (obj.attributes or {}))
        used = {name for name, _ in _FIXED_FIELDS} | {'DELETIONFL'}
        fields = []
        for key in keys:
            base = re.sub(r'[^A-Za-z0-9_]', '', str(key)).upper()[:10] or 'ATTR'
            name = base
            index = 1
            while name in used:
                suffix = str(index)
                name = base[:10 - len(suffix)] + suffix
                index += 1
            used.add(name)
            fields.append((key, name))
        return fields

    def _write_layer(self, path, items, shape_type, has_z):
        attr_fields = self._attr_fields(items)
        fields = [*_FIXED_FIELDS, *((field, 80) for _, field in attr_fields)]
        with shapefile.Writer(str(path), shapeType=shape_type, encoding='utf-8') as writer:
            for name, width in fields:
                writer.field(name, 'C', width)
            for obj, folder_name in items:
                attrs = obj.attributes or {}
                values = [obj.name, obj.description, folder_name, *(attrs.get(key) for key, _ in attr_fields)]
                record = [_field_text(value, width) for value, (_, width) in zip(values, fields)]
                self._write_geometry(writer, obj, has_z)
                writer.record(*record)

    def _write_geometry(self, writer, obj, has_z):
        def coord(point):
            return (point.lon, point.lat, point.alt) if has_z else (point.lon, point.lat)

        if obj.geo_type == GeoType.POINT:
            if has_z:
                writer.pointz(*coord(obj.coordinates[0]))
            else:
                writer.point(*coord(obj.coordinates[0]))
        elif obj.geo_type == GeoType.LINE:
            write_line = writer.linez if has_z else writer.line
            write_line([[coord(point) for point in obj.coordinates]])
        else:
            rings = [orient_ring(obj.coordinates, clockwise=True)]
            rings.extend(orient_ring(ring, clockwise=False) for ring in obj.inner_rings)
            write_polygon = writer.polyz if has_z else writer.poly
            write_polygon([[coord(point) for point in ring] for ring in rings])
