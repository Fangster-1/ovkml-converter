from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from enum import Enum
from math import isfinite


class CoordType(Enum):
    WGS84 = "WGS84"
    GCJ02 = "GCJ02"
    CGCS2000 = "CGCS2000"
    BD09 = "BD09"
    UNKNOWN = "UNKNOWN"


class GeoType(Enum):
    POINT = "Point"
    LINE = "LineString"
    POLYGON = "Polygon"


@dataclass
class GeoPoint:
    lon: float
    lat: float
    alt: float = 0.0

    @classmethod
    def from_values(cls, lon, lat, alt=0.0):
        if any(isinstance(value, bool) for value in (lon, lat, alt)):
            raise ValueError("坐标必须是数字")
        try:
            lon, lat, alt = float(lon), float(lat), float(alt)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("坐标必须是数字") from exc
        if not (-180 <= lon <= 180 and -90 <= lat <= 90 and isfinite(alt)):
            raise ValueError("经纬度超出有效范围或高程无效")
        return cls(lon, lat, alt)


@dataclass
class GeoObject:
    name: str
    description: Optional[str] = None
    geo_type: GeoType = GeoType.POINT
    coordinates: List[GeoPoint] = field(default_factory=list)
    coord_type: CoordType = CoordType.UNKNOWN
    style: Optional[Dict[str, Any]] = None
    attributes: Optional[Dict[str, Any]] = None
    inner_rings: List[List[GeoPoint]] = field(default_factory=list)


def close_ring(points: List[GeoPoint]) -> List[GeoPoint]:
    """按平面坐标闭合面环，并检查至少有三个不同的顶点。"""
    if len({(point.lon, point.lat) for point in points}) < 3:
        raise ValueError("面环至少需要三个不同的顶点")
    first, last = points[0], points[-1]
    if (first.lon, first.lat) == (last.lon, last.lat):
        return [*points[:-1], first]
    return [*points, first]


def orient_ring(points: List[GeoPoint], clockwise: bool) -> List[GeoPoint]:
    """按输出格式要求调整闭合环的方向。"""
    ring = close_ring(points)
    x, y = ring[0].lon, ring[0].lat
    area = sum((a.lon - x) * (b.lat - y) - (b.lon - x) * (a.lat - y)
               for a, b in zip(ring, ring[1:]))
    if area and (area < 0) != clockwise:
        ring.reverse()
    return ring


@dataclass
class GeoFolder:
    name: str
    objects: List[GeoObject] = field(default_factory=list)


@dataclass
class GeoDocument:
    name: str
    folders: List[GeoFolder] = field(default_factory=list)
    coord_type: CoordType = CoordType.UNKNOWN

    def get_all_objects(self) -> List[GeoObject]:
        result = []
        for folder in self.folders:
            result.extend(folder.objects)
        return result

    def get_object_count(self) -> int:
        return sum(len(f.objects) for f in self.folders)

    def infer_coord_type(self) -> CoordType:
        types = {obj.coord_type for obj in self.get_all_objects()}
        return next(iter(types)) if len(types) == 1 else CoordType.UNKNOWN
