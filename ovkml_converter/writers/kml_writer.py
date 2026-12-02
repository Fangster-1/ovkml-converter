import re
import xml.etree.ElementTree as ET

from ..models.geo_objects import CoordType, GeoDocument, GeoType, orient_ring
from ..transforms.coordinate_transform import transform_document

_INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def _text(parent, tag, value):
    ET.SubElement(parent, tag).text = _INVALID_XML.sub('', str(value))


class KmlWriter:
    KML_NS = "http://www.opengis.net/kml/2.2"

    def write(self, doc: GeoDocument, filepath: str):
        """KML 2.2 始终使用 WGS84 经纬度。"""
        if doc.coord_type != CoordType.WGS84 or any(
            obj.coord_type not in (CoordType.UNKNOWN, CoordType.WGS84)
            for obj in doc.get_all_objects()
        ):
            doc = transform_document(doc, CoordType.WGS84)

        root = ET.Element('kml', xmlns=self.KML_NS)
        document = ET.SubElement(root, 'Document')
        _text(document, 'name', doc.name)
        self._write_data(document, {'OvCoordType': CoordType.WGS84.value})

        for folder in doc.folders:
            container = ET.SubElement(document, 'Folder')
            _text(container, 'name', folder.name)
            for obj in folder.objects:
                self._write_placemark(container, obj)

        ET.indent(root, space='\t')
        ET.ElementTree(root).write(filepath, encoding='utf-8', xml_declaration=True)

    def _write_placemark(self, parent, obj):
        placemark = ET.SubElement(parent, 'Placemark')
        _text(placemark, 'name', obj.name)
        if obj.description:
            _text(placemark, 'description', obj.description)
        if obj.style:
            self._write_style(placemark, obj.style)
        if obj.attributes:
            self._write_data(placemark, obj.attributes)

        geometry = ET.SubElement(placemark, obj.geo_type.value)
        if obj.geo_type == GeoType.POLYGON:
            self._write_ring(geometry, 'outerBoundaryIs', obj.coordinates, clockwise=False)
            for ring in obj.inner_rings:
                self._write_ring(geometry, 'innerBoundaryIs', ring, clockwise=True)
        else:
            self._write_coordinates(geometry, obj.coordinates)

    def _write_data(self, parent, attributes):
        extended_data = ET.SubElement(parent, 'ExtendedData')
        for key, value in attributes.items():
            data = ET.SubElement(extended_data, 'Data', name=_INVALID_XML.sub('', str(key)))
            _text(data, 'value', value if value is not None else '')

    def _write_ring(self, parent, boundary_type, points, clockwise):
        boundary = ET.SubElement(parent, boundary_type)
        ring = ET.SubElement(boundary, 'LinearRing')
        self._write_coordinates(ring, orient_ring(points, clockwise))

    def _write_coordinates(self, parent, points):
        _text(parent, 'coordinates', ' '.join(f"{p.lon},{p.lat},{p.alt}" for p in points))

    def _write_style(self, parent, style):
        element = ET.SubElement(parent, 'Style')
        if 'icon_color' in style or 'icon_href' in style:
            icon_style = ET.SubElement(element, 'IconStyle')
            if 'icon_color' in style:
                _text(icon_style, 'color', style['icon_color'])
            if 'icon_href' in style:
                _text(ET.SubElement(icon_style, 'Icon'), 'href', style['icon_href'])
        if 'line_color' in style or 'line_width' in style:
            line_style = ET.SubElement(element, 'LineStyle')
            if 'line_color' in style:
                _text(line_style, 'color', style['line_color'])
            if 'line_width' in style:
                _text(line_style, 'width', style['line_width'])
        if 'poly_color' in style:
            _text(ET.SubElement(element, 'PolyStyle'), 'color', style['poly_color'])
