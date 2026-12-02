import xml.etree.ElementTree as ET
from pathlib import Path

from ..models.geo_objects import (
    CoordType, GeoDocument, GeoFolder, GeoObject, GeoPoint, GeoType, close_ring,
)

KML_NS = '{http://www.opengis.net/kml/2.2}'


class OvkmlParser:
    def parse(self, filepath: str) -> GeoDocument:
        return self._parse_root(ET.parse(filepath).getroot(), Path(filepath).stem)

    def parse_string(self, xml, doc_name: str) -> GeoDocument:
        return self._parse_root(ET.fromstring(xml), doc_name)

    def _parse_root(self, root, doc_name: str) -> GeoDocument:
        for element in root.iter():
            if element.tag.startswith(KML_NS):
                element.tag = element.tag[len(KML_NS):]
        if root.tag not in ('kml', 'Document', 'Folder', 'Placemark'):
            raise ValueError("输入文件不是 KML/OVKML")

        doc = GeoDocument(name=doc_name)
        if root.tag == 'Placemark':
            doc.folders.append(GeoFolder(doc_name, self._parse_placemark(root, CoordType.UNKNOWN)))
        else:
            document = root.find('Document') if root.tag == 'kml' else root
            if document is None:
                document = root
            doc.name = document.findtext('name') or doc_name
            self._collect_folders(document, doc.name, self._coord_type(root), doc.folders)
        doc.coord_type = doc.infer_coord_type()
        return doc

    def _collect_folders(self, element, path, inherited_crs, folders):
        coord_type = self._coord_type(element, inherited_crs)
        objects = []
        for placemark in element.findall('Placemark'):
            objects.extend(self._parse_placemark(placemark, coord_type))
        if objects:
            folders.append(GeoFolder(path, objects))
        for child in element:
            if child.tag not in ('Folder', 'Document'):
                continue
            name = child.findtext('name') or ''
            child_path = ' / '.join(filter(None, (path, name))) if element.tag == 'Folder' else name
            self._collect_folders(child, child_path, coord_type, folders)

    def _parse_placemark(self, element, inherited_crs):
        name = element.findtext('name') or ''
        description = element.find('description')
        attributes = self._attributes(element)
        attributes.pop('OvCoordType', None)
        style = self._parse_style(element)
        coord_type = self._coord_type(element, inherited_crs)
        try:
            geometries = list(self._geometries(element))
        except ValueError as exc:
            raise ValueError(f"要素「{name or '未命名'}」：{exc}") from exc
        return [
            GeoObject(
                name=name,
                description=''.join(description.itertext()) if description is not None else None,
                geo_type=geo_type,
                coordinates=points,
                coord_type=coord_type,
                style=style.copy(),
                attributes=attributes.copy(),
                inner_rings=inner_rings,
            )
            for geo_type, points, inner_rings in geometries
        ]

    def _geometries(self, element):
        """遍历多部件几何，分别保留每个点、线、面及内环。"""
        for child in element:
            if child.tag == 'MultiGeometry':
                yield from self._geometries(child)
            elif child.tag == 'Point':
                points = self._parse_coordinates(child)
                if len(points) != 1:
                    raise ValueError("点要素必须包含一个坐标")
                yield GeoType.POINT, points, []
            elif child.tag == 'LineString':
                points = self._parse_coordinates(child)
                if len(points) < 2:
                    raise ValueError("线要素至少需要两个坐标")
                yield GeoType.LINE, points, []
            elif child.tag == 'Polygon':
                outer = child.find('outerBoundaryIs/LinearRing')
                if outer is None:
                    raise ValueError("面要素缺少外环")
                inner_rings = [
                    close_ring(self._parse_coordinates(boundary.find('LinearRing')))
                    for boundary in child.findall('innerBoundaryIs')
                ]
                yield GeoType.POLYGON, close_ring(self._parse_coordinates(outer)), inner_rings

    def _parse_coordinates(self, element):
        text = element.findtext('coordinates') if element is not None else None
        points = []
        for part in (text or '').split():
            values = part.split(',')
            if len(values) not in (2, 3):
                raise ValueError("坐标格式应为经度,纬度[,高程]")
            lon, lat = values[:2]
            alt = values[2] if len(values) == 3 else 0
            points.append(GeoPoint.from_values(lon, lat, alt))
        return points

    def _coord_type(self, element, fallback=CoordType.UNKNOWN):
        text = element.findtext('OvCoordType') or element.findtext(
            "ExtendedData/Data[@name='OvCoordType']/value"
        )
        text = (text or '').strip().upper()
        for coord_type, aliases in (
            (CoordType.CGCS2000, ('CGCS2000', '2000')),
            (CoordType.GCJ02, ('GCJ',)),
            (CoordType.WGS84, ('WGS',)),
            (CoordType.BD09, ('BD', '百度')),
        ):
            if any(alias in text for alias in aliases):
                return coord_type
        return fallback

    def _attributes(self, element):
        legacy = element.find('OvAttr')
        attributes = {
            child.tag: child.text for child in legacy
            if not len(child) and child.text is not None
        } if legacy is not None else {}
        for node in element.findall('ExtendedData/Data'):
            if node.get('name'):
                attributes[node.get('name')] = node.findtext('value') or ''
        for node in element.findall('ExtendedData/SchemaData/SimpleData'):
            if node.get('name'):
                attributes[node.get('name')] = node.text or ''
        return attributes

    def _parse_style(self, element):
        style = {}
        for key, path in (
            ('icon_color', 'Style/IconStyle/color'),
            ('icon_href', 'Style/IconStyle/Icon/href'),
            ('line_color', 'Style/LineStyle/color'),
            ('line_width', 'Style/LineStyle/width'),
            ('poly_color', 'Style/PolyStyle/color'),
        ):
            value = element.findtext(path)
            if value:
                style[key] = value
        return style
