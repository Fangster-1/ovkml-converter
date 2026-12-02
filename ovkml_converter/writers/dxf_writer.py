import re

from ..models.geo_objects import GeoDocument, GeoType, close_ring

_CODEPAGE = 'gbk'
_INVALID_LAYER = re.compile(r'[<>/\\":;?*|=`\s]+')
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')


def _line(text):
    return _CONTROL.sub(' ', ' '.join(text.splitlines()))


def _layer_text(text):
    name = _INVALID_LAYER.sub('_', _line(text)).strip('_')
    return name.encode(_CODEPAGE, errors='replace')[:31].decode(_CODEPAGE, errors='ignore').replace('?', '_')


def _dxf_text(text):
    clean = _line(text)
    try:
        clean.encode(_CODEPAGE)
        return clean
    except UnicodeEncodeError:
        parts = []
        for char in clean:
            try:
                char.encode(_CODEPAGE)
                parts.append(char)
            except UnicodeEncodeError:
                data = char.encode('utf-16-be', errors='surrogatepass')
                parts.extend(f'\\U+{data[i:i + 2].hex().upper()}' for i in range(0, len(data), 2))
        return ''.join(parts)


class DxfWriter:
    def write(self, doc: GeoDocument, filepath: str):
        layer_names = self._layer_names(doc)
        with open(filepath, 'w', encoding=_CODEPAGE, newline='\r\n') as stream:
            def emit(*values):
                stream.write('\n'.join(map(str, values)) + '\n')

            emit(999, f'CoordType:{doc.coord_type.value}')
            emit(0, 'SECTION', 2, 'HEADER', 9, '$ACADVER', 1, 'AC1009')
            emit(9, '$DWGCODEPAGE', 3, 'ANSI_936', 0, 'ENDSEC')
            emit(0, 'SECTION', 2, 'TABLES', 0, 'TABLE', 2, 'LAYER', 70, 1 + len(layer_names))
            for layer in ('0', *layer_names.values()):
                emit(0, 'LAYER', 2, layer, 70, 0, 62, 7, 6, 'CONTINUOUS')
            emit(0, 'ENDTAB', 0, 'ENDSEC')
            emit(0, 'SECTION', 2, 'BLOCKS', 0, 'ENDSEC')
            emit(0, 'SECTION', 2, 'ENTITIES')
            for folder in doc.folders:
                layer = layer_names.get(folder.name, '0')
                for obj in folder.objects:
                    if obj.geo_type == GeoType.POINT:
                        point = obj.coordinates[0]
                        emit(0, 'POINT', 8, layer, 10, point.lon, 20, point.lat, 30, point.alt)
                        if obj.name:
                            emit(0, 'TEXT', 8, layer, 10, point.lon, 20, point.lat, 30, point.alt,
                                 40, 0.001, 1, _dxf_text(obj.name))
                    elif obj.geo_type == GeoType.LINE:
                        self._write_polyline(emit, layer, obj.coordinates, closed=False)
                    else:
                        for ring in (obj.coordinates, *obj.inner_rings):
                            self._write_polyline(emit, layer, close_ring(ring)[:-1], closed=True)
            emit(0, 'ENDSEC', 0, 'EOF')

    def _layer_names(self, doc):
        names = {}
        used = {'0'}
        for folder in doc.folders:
            if not folder.name or folder.name in names:
                continue
            base = _layer_text(folder.name) or 'Layer'
            name = base
            index = 1
            while name.casefold() in used:
                suffix = f'_{index}'
                prefix = base.encode(_CODEPAGE)[:31 - len(suffix)].decode(_CODEPAGE, errors='ignore')
                name = prefix + suffix
                index += 1
            used.add(name.casefold())
            names[folder.name] = name
        return names

    def _write_polyline(self, emit, layer, points, closed):
        """按高程选择二维或三维折线，并用标志位闭合边界。"""
        is_3d = any(point.alt for point in points)
        flags = (8 if is_3d else 0) + int(closed)
        emit(0, 'POLYLINE', 8, layer, 66, 1, 10, 0, 20, 0, 30, 0, 70, flags)
        for point in points:
            emit(0, 'VERTEX', 8, layer, 10, point.lon, 20, point.lat, 30, point.alt,
                 70, 32 if is_3d else 0)
        emit(0, 'SEQEND', 8, layer)
