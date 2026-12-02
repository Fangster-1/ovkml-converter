# 奥维数据格式转换工具

将奥维地图导出的 `.ovkml`、`.ovkmz`、`.ovjsn` 和 `.ovobj` 批量转换为 KML、Shapefile 或 DXF。支持通过 Tkinter 图形界面添加多个文件或一个文件夹。

## 安装和运行

需要 Python 3.9 或更高版本，并安装 Tkinter。

```bash
python -m pip install -r requirements.txt
python main.py
```

1. 点击「添加文件」或「添加文件夹」，选择待转换的文件。文件夹方式会读取当前层。
2. 选择 KML、SHP、DXF 或「全部」。
3. 在「未标注时使用」中设置缺少坐标系标记的要素所用的输入坐标系。
4. 为 SHP 和 DXF 选择输出坐标系。默认保留源坐标系。混合坐标系文件需要指定统一的输出坐标系。
5. 选择输出目录，点击「开始转换」。

输出名包含源扩展名，例如 `测试点.ovkml.kml`。同一批次中，不同目录的同名输入会添加编号，例如 `测试点_2.ovkml.kml`。单个输入的全部所选格式写入成功后才发布输出。

## 输入格式

| 格式 | 支持范围 | 源坐标系 |
| --- | --- | --- |
| OVKML | 点、线、面。读取文档直属要素、嵌套文件夹、多部件几何和面内环 | 读取 `OvCoordType`，要素可继承文档或文件夹标记 |
| OVKMZ | 解压 ZIP 并复用 OVKML 解析。优先选择根目录的 `doc.kml` | 同 OVKML |
| OVJSN | 点、线、面。支持 UTF-8 BOM，保留 `ObjID`、`tmModify` 和 `Time` | 读取 `ObjectDetail.Gcj02`，`1` 表示 GCJ02，`0` 表示 CGCS2000 |
| OVOBJ | 从已知二进制布局中尽力识别中国范围内的点及图标编号。线面请改用 OVKML、OVKMZ 或 OVJSN | 参考同目录同名文件的一致标记，否则采用界面设置 |

OVJSN 点坐标位于 `ObjectDetail.Lat`、`Lng` 和 `Altitude`。线面使用 `ObjectDetail.Latlng`，顺序为纬度、经度。对象类型 `7`、`8`、`13` 分别表示点、线、面，类型字段可以位于 `Object` 内或外层记录中。

嵌套文件夹以 `父 / 子` 路径保留。多部件几何按点、线、面分别导出，保留原要素名称和属性。遇到可识别几何的无效坐标或不完整顶点时，会报告该文件的错误。

## 输出格式

- **KML 2.2** 固定使用 WGS84 经纬度，属性通过 `ExtendedData` 输出，保留多边形外环和内环。
- **Shapefile** 按点、线、面拆分，写出 `.shp`、`.shx`、`.dbf`、`.prj` 和 `.cpg`。DBF 固定列为 `NAME`、`DESC`、`FOLDER`，其他属性按 DBF 字段名规则裁剪并去重。含非零高程的图层使用 Z 类型。
- **DXF R12** 使用 ANSI_936 编码保存常用中文图层及点名。有高程的线以三维多段线输出，多边形外环和内环分别输出为闭合多段线。经纬度以十进制度写入图形坐标。

坐标转换支持 WGS84、CGCS2000、GCJ02 和 BD09。WGS84 与 CGCS2000 之间使用恒等近似。偏移仅对经度 73.66°–135.05°、纬度 3.86°–53.55° 的矩形范围内的坐标应用。

## Windows 打包

```bat
python -m pip install pyinstaller
build.bat
```

打包生成 `dist/奥维数据格式转换.exe`。预编译版本可在 [GitHub Releases](https://github.com/Fangster-1/ovkml-converter/releases) 中下载。

## 运行测试

```bash
python -m pip install pytest
python -m pytest -q
```

转换入口位于 `ovkml_converter/convert`。`parsers` 将数据读入 `models`，`transforms` 处理坐标，`writers` 生成输出，`ui` 提供图形界面。测试使用 `tests/fixtures` 下的奥维导出样本。
