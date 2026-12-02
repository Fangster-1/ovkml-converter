import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, mkdtemp

from ..models.geo_objects import CoordType, GeoDocument
from ..parsers import OvkmlParser, OvobjParser, OvjsnParser
from ..transforms.coordinate_transform import out_of_china, transform_document
from ..writers import DxfWriter, KmlWriter, ShpWriter

_AUTO_CRS_EXTS = (".ovkml", ".ovkmz", ".ovjsn")
SUPPORTED_EXTS = (*_AUTO_CRS_EXTS, ".ovobj")
_WRITERS = {"kml": KmlWriter, "shp": ShpWriter, "dxf": DxfWriter}


def _read_ovkmz_kml(filepath) -> bytes:
    with zipfile.ZipFile(filepath) as archive:
        entries = [
            entry for entry in archive.infolist()
            if not entry.is_dir() and PurePosixPath(entry.filename).suffix.lower() in (".kml", ".ovkml")
        ]
        if not entries:
            raise ValueError("OVKMZ 内未找到 KML 文件")
        canonical = [entry for entry in entries if entry.filename.casefold() == "doc.kml"]
        if canonical:
            entries = canonical
        if len(entries) != 1:
            raise ValueError("OVKMZ 中有多个 KML 文件，无法确定主文件")
        return archive.read(entries[0])


def parse_input(filepath) -> GeoDocument:
    """解析四种奥维输入格式，返回统一的地理要素。"""
    path = Path(filepath)
    ext = path.suffix.lower()
    if ext == ".ovkmz":
        return OvkmlParser().parse_string(_read_ovkmz_kml(path), path.stem)
    parsers = {".ovkml": OvkmlParser, ".ovjsn": OvjsnParser, ".ovobj": OvobjParser}
    parser = parsers.get(ext)
    if parser is None:
        raise ValueError(f"不支持的格式: {ext}")
    return parser().parse(path)


def resolve_source_crs(filepath, parsed_doc, ovobj_src_crs, sibling_files=None):
    source = Path(filepath)
    if source.suffix.lower() in _AUTO_CRS_EXTS:
        if parsed_doc.coord_type != CoordType.UNKNOWN:
            return parsed_doc.coord_type
        return ovobj_src_crs

    try:
        siblings = source.parent.iterdir()
        candidates = sorted(
            (path for path in siblings
             if path.stem.casefold() == source.stem.casefold()
             and path.suffix.lower() in _AUTO_CRS_EXTS and path.is_file()),
            key=lambda path: (_AUTO_CRS_EXTS.index(path.suffix.lower()), path.name),
        )
    except OSError:
        return ovobj_src_crs
    detected = {crs for path in candidates if (crs := detect_input_crs(path)) is not None}
    return next(iter(detected)) if len(detected) == 1 else ovobj_src_crs


def detect_input_crs(filepath):
    """返回文本格式中统一且已标注的源坐标系。"""
    if Path(filepath).suffix.lower() not in _AUTO_CRS_EXTS:
        return None
    try:
        coord_type = parse_input(filepath).coord_type
    except (OSError, ValueError, ET.ParseError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return None
    return coord_type if coord_type != CoordType.UNKNOWN else None


def _stamp_source(doc: GeoDocument, src: CoordType, override_all: bool) -> None:
    for obj in doc.get_all_objects():
        if override_all or obj.coord_type == CoordType.UNKNOWN:
            obj.coord_type = src
    doc.coord_type = src


def _crs_class(crs: CoordType):
    return CoordType.WGS84 if crs == CoordType.CGCS2000 else crs


def batch_output_names(files):
    """为同一批次的同名文件分配稳定的输出文件名。"""
    files = [Path(file) for file in files]
    reserved = {file.name.casefold() for file in files}
    names = {}
    used = set()
    suffixes = {}
    for file in files:
        if file in names:
            continue
        name = file.name
        key = name.casefold()
        if key in used:
            index = suffixes.get(key, 2)
            while True:
                name = f"{file.stem}_{index}{file.suffix}"
                if name.casefold() not in reserved and name.casefold() not in used:
                    break
                index += 1
            suffixes[key] = index + 1
        names[file] = name
        used.add(name.casefold())
    return names


def _publish_outputs(stage: Path, out: Path):
    """先暂存旧文件，发布失败时恢复之前的输出。"""
    files = sorted(stage.iterdir())
    backup = Path(mkdtemp(dir=out, prefix=".ovconvert-backup-"))
    published = []
    try:
        for path in files:
            destination = out / path.name
            if destination.is_dir():
                raise IsADirectoryError(f"输出文件名已被文件夹占用：{destination.name}")
            if destination.exists() or destination.is_symlink():
                destination.replace(backup / path.name)
        for path in files:
            destination = out / path.name
            path.replace(destination)
            published.append(destination)
    except OSError:
        try:
            for destination in published:
                previous = backup / destination.name
                if not (previous.exists() or previous.is_symlink()):
                    destination.unlink()
            for path in backup.iterdir():
                path.replace(out / path.name)
            backup.rmdir()
        except OSError as exc:
            raise OSError(f"无法完全恢复输出文件，已有文件备份保留在 {backup}") from exc
        raise
    else:
        shutil.rmtree(backup)


def convert_file(filepath, target_crs, ovobj_src_crs, formats, out_dir,
                 sibling_files=None, *, output_names=None):
    """转换单个文件，全部写入器成功后再发布输出。"""
    source = Path(filepath)
    formats = tuple(dict.fromkeys(formats))
    if not formats or any(fmt not in _WRITERS for fmt in formats):
        raise ValueError("请选择 KML、SHP 或 DXF 输出格式")
    doc = parse_input(source)
    objects = doc.get_all_objects()
    if not objects:
        if source.suffix.lower() == ".ovobj":
            raise ValueError("OVOBJ 仅能识别部分点对象。请改用 OVKML / OVKMZ / OVJSN 转换线、面或其他数据")
        raise ValueError("输入文件没有可转换的点、线或面")

    fallback = resolve_source_crs(source, doc, ovobj_src_crs, sibling_files)
    _stamp_source(doc, fallback, override_all=False)
    source_crs = {obj.coord_type for obj in objects}
    if CoordType.UNKNOWN in source_crs:
        raise ValueError("无法识别部分要素的源坐标系，请指定输入坐标系")
    doc.coord_type = doc.infer_coord_type()

    output_crs = {
        fmt: CoordType.WGS84 if fmt == "kml" else (
            doc.coord_type if target_crs == CoordType.UNKNOWN else target_crs
        )
        for fmt in formats
    }
    if CoordType.UNKNOWN in output_crs.values():
        raise ValueError("输入包含不同的坐标系，请为 SHP 或 DXF 选择统一的输出坐标系")

    if output_names is None:
        output_names = batch_output_names(sibling_files or ())
    base = output_names.get(source, source.name)
    if Path(base).name != base or base in (".", ".."):
        raise ValueError("输出文件名无效")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    docs = {doc.coord_type: doc}
    with TemporaryDirectory(dir=out, prefix=".ovconvert-") as directory:
        stage = Path(directory)
        for fmt, coord_type in output_crs.items():
            if coord_type not in docs:
                docs[coord_type] = transform_document(doc, coord_type)
            _WRITERS[fmt]().write(docs[coord_type], stage / f"{base}.{fmt}")
        _publish_outputs(stage, out)

    offsets = {_crs_class(coord_type) for coord_type in output_crs.values()}
    skipped = any(
        offsets - {_crs_class(obj.coord_type)}
        and any(out_of_china(point.lon, point.lat)
                for ring in (obj.coordinates, *obj.inner_rings) for point in ring)
        for obj in objects
    )
    target = set(output_crs.values())
    return {
        "source_crs": doc.coord_type,
        "target_crs": next(iter(target)) if len(target) == 1 else CoordType.UNKNOWN,
        "output_crs": output_crs,
        "out_of_china": skipped,
    }
