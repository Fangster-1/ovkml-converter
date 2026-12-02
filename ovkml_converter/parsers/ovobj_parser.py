import struct
from pathlib import Path

from ..models.geo_objects import GeoDocument, GeoFolder, GeoObject, GeoPoint


class OvobjParser:
    """从已知 OVOBJ 布局中尽力提取点，线和面需使用文本格式。"""

    MAGIC = b'OviO'
    _LAT_MIN, _LAT_MAX = 3.86, 54.0
    _LON_MIN, _LON_MAX = 73.0, 136.0
    _ICON_OFFSET = 20
    _COORD_STRUCT = struct.Struct('<dd')
    _ICON_STRUCT = struct.Struct('<I')

    def parse(self, filepath: str) -> GeoDocument:
        source = Path(filepath)
        data = source.read_bytes()
        if len(data) < 16 or not data.startswith(self.MAGIC):
            raise ValueError("不是有效的 OVOBJ 文件")

        hits = self._scan_point_hits(data)
        names = self._scan_pascal_names(data) if hits else []
        objects = []
        for index, (lat, lon, icon) in enumerate(hits):
            name = names[index] if len(names) == len(hits) else f"点{index + 1}"
            objects.append(GeoObject(
                name=name,
                coordinates=[GeoPoint(lon=lon, lat=lat)],
                attributes={'OvIcon': str(icon)} if icon is not None else None,
            ))
        return GeoDocument(source.stem, [GeoFolder(source.stem, objects)] if objects else [])

    def _scan_point_hits(self, data):
        """扫描可识别的中国境内点坐标及同位置的图标编号。"""
        hits = []
        offset = len(self.MAGIC)
        size = self._COORD_STRUCT.size
        while offset <= len(data) - size:
            lat, lon = self._COORD_STRUCT.unpack_from(data, offset)
            if self._LAT_MIN < lat < self._LAT_MAX and self._LON_MIN < lon < self._LON_MAX:
                hits.append((lat, lon, self._read_icon(data, offset)))
                offset += size
            else:
                offset += 1
        return hits

    def _read_icon(self, data, offset):
        pos = offset + self._ICON_OFFSET
        if pos + self._ICON_STRUCT.size > len(data):
            return None
        icon, = self._ICON_STRUCT.unpack_from(data, pos)
        return icon if icon < 0x10000 else None

    def _scan_pascal_names(self, data):
        names = []
        offset = len(self.MAGIC)
        while offset < len(data):
            length = data[offset]
            end = offset + 1 + length
            if 1 <= length <= 64 and end <= len(data):
                try:
                    name = data[offset + 1:end].decode('utf-8')
                except UnicodeDecodeError:
                    name = ''
                if name and name.isprintable():
                    names.append(name)
                    offset = end
                    continue
            offset += 1
        return names
