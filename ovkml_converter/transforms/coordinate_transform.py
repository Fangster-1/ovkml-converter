import math
from copy import deepcopy
from dataclasses import replace

from ..models.geo_objects import CoordType, GeoDocument, GeoPoint

X_PI = math.pi * 3000.0 / 180.0
A = 6378245.0
EE = 0.00669342162296594323


def out_of_china(lon: float, lat: float) -> bool:
    return not (73.66 < lon < 135.05 and 3.86 < lat < 53.55)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lon: float, lat: float) -> tuple[float, float]:
    if out_of_china(lon, lat):
        return lon, lat
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1 - EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((A * (1 - EE)) / (magic * sqrtmagic) * math.pi)
    dlon = (dlon * 180.0) / (A / sqrtmagic * math.cos(radlat) * math.pi)
    return lon + dlon, lat + dlat


def gcj02_to_wgs84(lon: float, lat: float) -> tuple[float, float]:
    if out_of_china(lon, lat):
        return lon, lat
    wlon, wlat = lon, lat
    for _ in range(30):
        glon, glat = wgs84_to_gcj02(wlon, wlat)
        dlon = glon - lon
        dlat = glat - lat
        wlon -= dlon
        wlat -= dlat
        if abs(dlon) < 1e-9 and abs(dlat) < 1e-9:
            break
    return wlon, wlat


def gcj02_to_bd09(lon: float, lat: float) -> tuple[float, float]:
    z = math.sqrt(lon * lon + lat * lat) + 0.00002 * math.sin(lat * X_PI)
    theta = math.atan2(lat, lon) + 0.000003 * math.cos(lon * X_PI)
    return z * math.cos(theta) + 0.0065, z * math.sin(theta) + 0.006


def bd09_to_gcj02(lon: float, lat: float) -> tuple[float, float]:
    x = lon - 0.0065
    y = lat - 0.006
    z = math.sqrt(x * x + y * y) - 0.00002 * math.sin(y * X_PI)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * X_PI)
    return z * math.cos(theta), z * math.sin(theta)


_WGS_LIKE = (CoordType.WGS84, CoordType.CGCS2000)


def _to_gcj02(lon: float, lat: float, src: CoordType) -> tuple[float, float]:
    if src in _WGS_LIKE:
        return wgs84_to_gcj02(lon, lat)
    if src == CoordType.BD09:
        return bd09_to_gcj02(lon, lat)
    return lon, lat


def _from_gcj02(lon: float, lat: float, dst: CoordType) -> tuple[float, float]:
    if dst in _WGS_LIKE:
        return gcj02_to_wgs84(lon, lat)
    if dst == CoordType.BD09:
        return gcj02_to_bd09(lon, lat)
    return lon, lat


def transform_point(lon: float, lat: float, src: CoordType, dst: CoordType) -> tuple[float, float]:
    if src == dst:
        return lon, lat
    if src in _WGS_LIKE and dst in _WGS_LIKE:
        return lon, lat
    if CoordType.UNKNOWN in (src, dst) or out_of_china(lon, lat):
        return lon, lat
    glon, glat = _to_gcj02(lon, lat, src)
    return _from_gcj02(glon, glat, dst)


def transform_document(doc: GeoDocument, target: CoordType) -> GeoDocument:
    """转换要素及多边形内环，保留原文档和高程。"""
    if target == CoordType.UNKNOWN:
        return doc
    folders = []
    for folder in doc.folders:
        objects = []
        for obj in folder.objects:
            src = obj.coord_type if obj.coord_type != CoordType.UNKNOWN else doc.coord_type
            if src == CoordType.UNKNOWN:
                raise ValueError("无法转换源坐标系未标注的要素")
            rings = [
                [GeoPoint(*transform_point(point.lon, point.lat, src, target), point.alt)
                 for point in ring]
                for ring in (obj.coordinates, *obj.inner_rings)
            ]
            objects.append(replace(obj, coord_type=target, coordinates=rings[0], inner_rings=rings[1:],
                                   style=deepcopy(obj.style), attributes=deepcopy(obj.attributes)))
        folders.append(replace(folder, objects=objects))
    return replace(doc, folders=folders, coord_type=target)
