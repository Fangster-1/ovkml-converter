import json
from pathlib import Path

from ..models.geo_objects import (
    CoordType, GeoDocument, GeoFolder, GeoObject, GeoPoint, GeoType, close_ring,
)


class OvjsnParser:
    TYPE_MAP = {7: GeoType.POINT, 8: GeoType.LINE, 13: GeoType.POLYGON}

    def parse(self, filepath: str) -> GeoDocument:
        with open(filepath, 'r', encoding='utf-8-sig') as stream:
            data = json.load(stream)

        if not isinstance(data, dict) or not isinstance(data.get('ObjItems'), list):
            raise ValueError("OVJSN 的 ObjItems 必须是数组")
        name = Path(filepath).stem
        objects = []
        for index, item in enumerate(data['ObjItems'], 1):
            try:
                obj = self._parse_item(item)
            except ValueError as exc:
                raise ValueError(f"OVJSN 第 {index} 个对象：{exc}") from exc
            if obj is not None:
                objects.append(obj)
        doc = GeoDocument(name, [GeoFolder(name, objects)])
        doc.coord_type = doc.infer_coord_type()
        return doc

    def _parse_item(self, item):
        if not isinstance(item, dict):
            raise ValueError("对象记录必须是 JSON 对象")
        node = item.get('Object')
        if node is None:
            if item.get('Type') in tuple(self.TYPE_MAP):
                raise ValueError("缺少 Object")
            return None
        if not isinstance(node, dict):
            raise ValueError("Object 必须是 JSON 对象")

        type_code = node.get('Type', item.get('Type'))
        geo_type = self.TYPE_MAP.get(type_code) if isinstance(type_code, int) else None
        if geo_type is None:
            return None
        detail = node.get('ObjectDetail')
        if not isinstance(detail, dict):
            raise ValueError("缺少有效的 ObjectDetail")

        flag = detail.get('Gcj02')
        coord_type = CoordType.UNKNOWN
        if flag in (0, '0'):
            coord_type = CoordType.CGCS2000
        elif flag in (1, '1'):
            coord_type = CoordType.GCJ02

        return GeoObject(
            name=str(node.get('Name') or ''),
            description=str(node['Comment']) if node.get('Comment') is not None else None,
            geo_type=geo_type,
            coordinates=self._extract_coords(geo_type, detail),
            coord_type=coord_type,
            attributes=self._extract_attributes(item, detail),
        )

    def _extract_attributes(self, item, detail):
        return {
            key: str(value) for key, value in (
                ('ObjID', item.get('ObjID')),
                ('tmModify', item.get('tmModify')),
                ('Time', detail.get('Time')),
            ) if value is not None and value != ''
        }

    def _extract_coords(self, geo_type, detail):
        if geo_type == GeoType.POINT:
            altitude = detail.get('Altitude')
            return [GeoPoint.from_values(
                detail.get('Lng'), detail.get('Lat'), 0 if altitude is None else altitude,
            )]

        flat = detail.get('Latlng')
        if not isinstance(flat, list) or len(flat) < 4 or len(flat) % 2:
            raise ValueError("Latlng 必须包含至少两组完整的纬度,经度坐标")
        points = [
            GeoPoint.from_values(lon, lat) for lat, lon in zip(flat[::2], flat[1::2])
        ]
        return close_ring(points) if geo_type == GeoType.POLYGON else points
