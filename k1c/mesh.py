"""STL and 3MF geometry in millimetres."""
from dataclasses import dataclass
from math import isfinite
from pathlib import Path, PurePosixPath
import re
import struct
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import ZipFile

MAX_FILE = 96 * 1024 * 1024
MAX_FACES = 400_000
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MODEL_REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
UNITS = {"micron": .001, "millimeter": 1, "centimeter": 10,
         "inch": 25.4, "foot": 304.8, "meter": 1000}


def tag(name):
    return f"{{{CORE}}}{name}"


@dataclass(frozen=True)
class Mesh:
    vertices: list
    faces: list

    def __post_init__(self):
        if not self.faces or len(self.faces) > MAX_FACES:
            raise ValueError(f"La malla debe tener entre 1 y {MAX_FACES:,} triángulos.")
        if not self.vertices or any(not isfinite(n) or abs(n) > 1e9
                                    for point in self.vertices for n in point):
            raise ValueError("La malla tiene coordenadas inválidas.")
        for face in self.faces:
            if len(set(face)) != 3 or any(i < 0 or i >= len(self.vertices) for i in face):
                raise ValueError("La malla contiene índices de triángulo inválidos.")

    def bounds(self):
        axes = tuple(zip(*self.vertices))
        return tuple(min(axis) for axis in axes), tuple(max(axis) for axis in axes)


def read_limited(path):
    if path.stat().st_size > MAX_FILE:
        raise ValueError("El archivo excede el límite de 96 MiB.")
    return path.read_bytes()


def stl(path):
    data = read_limited(path)
    count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if count and len(data) == 84 + 50 * count:
        if count > MAX_FACES:
            raise ValueError("El STL contiene demasiados triángulos.")
        rows = (values[3:12] for values in struct.iter_unpack("<12fH", data[84:]))
    else:
        try:
            source = data.decode("ascii").strip()
        except UnicodeDecodeError:
            raise ValueError("El STL está dañado: no es un STL binario completo ni un STL de texto.") from None
        match = re.fullmatch(r"solid[^\r\n]*[\r\n]+(.*)\bendsolid[^\r\n]*", source, re.S)
        if not match:
            raise ValueError("El STL no tiene una estructura válida.")
        pattern = re.compile(
            r"\s*facet\s+normal(?:\s+\S+){3}\s+outer\s+loop"
            + r"\s+vertex\s+(\S+)\s+(\S+)\s+(\S+)" * 3
            + r"\s+endloop\s+endfacet"
        )
        body = match[1].strip()
        rows = []
        offset = 0
        while offset < len(body):
            facet = pattern.match(body, offset)
            if facet is None or len(rows) >= MAX_FACES:
                raise ValueError("El STL contiene facetas inválidas o supera el límite.")
            rows.append(tuple(map(float, facet.groups())))
            offset = facet.end()

    indices, faces = {}, []
    for row in rows:
        corners = (tuple(row[start:start + 3]) for start in (0, 3, 6))
        face = tuple(indices.setdefault(corner, len(indices)) for corner in corners)
        if len(set(face)) == 3:
            faces.append(face)
    return Mesh(list(indices), faces)


def open_archive(path):
    path = Path(path)
    if path.stat().st_size > MAX_FILE:
        raise ValueError("El archivo 3MF excede el límite de 96 MiB.")
    archive = ZipFile(path)
    entries = archive.infolist()
    if (len(entries) > 4096 or len({entry.filename for entry in entries}) != len(entries)
            or sum(entry.file_size for entry in entries) > MAX_FILE):
        archive.close()
        raise ValueError("El contenido del 3MF excede los límites o contiene duplicados.")
    return archive


def xml(data):
    # Force UTF-8 before checking for declarations that enable entity expansion.
    source = data.decode("utf-8-sig")
    if "<!DOCTYPE" in source.upper() or "<!ENTITY" in source.upper():
        raise ValueError("El XML contiene declaraciones no admitidas.")
    return ET.fromstring(source)


def target(value):
    name = unquote(value).lstrip("/")
    if not name or "\\" in name or ":" in name or ".." in PurePosixPath(name).parts:
        raise ValueError("Referencia de modelo 3MF inválida.")
    return name


def transform(element):
    values = tuple(map(float, element.get("transform", "").split())) or IDENTITY
    if len(values) != 12 or not all(isfinite(n) for n in values):
        raise ValueError("Transformación 3MF inválida.")
    return values


def apply(point, matrix):
    x, y, z = point
    return tuple(x * matrix[i] + y * matrix[i + 3] + z * matrix[i + 6]
                 + matrix[i + 9] for i in range(3))


def three_mf(path):
    with open_archive(path) as archive:
        relations = xml(archive.read("_rels/.rels"))
        root_names = [target(rel.attrib["Target"]) for rel in relations
                      if rel.get("Type") == MODEL_REL and rel.get("TargetMode") != "External"]
        if len(root_names) != 1:
            raise ValueError("El 3MF debe tener una relación principal de modelo.")
        main = root_names[0]
        documents, vertices, faces = {}, [], []

        def load(name):
            if name not in documents:
                root = xml(archive.read(name))
                resources = root.findall(f"{tag('resources')}/{tag('object')}")
                objects = {int(obj.attrib["id"]): obj for obj in resources}
                if root.tag != tag("model") or len(objects) != len(resources):
                    raise ValueError("Recursos 3MF inválidos.")
                documents[name] = root, objects
            return documents[name]

        def expand(name, object_id, matrices, active):
            key = name, object_id
            if key in active or len(active) >= 32:
                raise ValueError("Referencias cíclicas o demasiado profundas en el 3MF.")
            obj = load(name)[1][object_id]
            mesh = obj.find(tag("mesh"))
            if mesh is None:
                components = obj.findall(f"{tag('components')}/{tag('component')}")
                if not components:
                    raise ValueError("El objeto 3MF no contiene una malla ni componentes.")
                for component in components:
                    part = next((value for attr, value in component.attrib.items()
                                 if attr.endswith("}path")), None)
                    expand(target(part) if part else name, int(component.attrib["objectid"]),
                           (transform(component), *matrices), active | {key})
                return
            points = mesh.findall(f"{tag('vertices')}/{tag('vertex')}")
            triangles = mesh.findall(f"{tag('triangles')}/{tag('triangle')}")
            if (not triangles or len(faces) + len(triangles) > MAX_FACES
                    or len(vertices) + len(points) > MAX_FACES * 3):
                raise ValueError("La geometría 3MF supera los límites o está vacía.")
            start = len(vertices)
            for vertex in points:
                point = tuple(float(vertex.attrib[axis]) for axis in "xyz")
                for matrix in matrices:
                    point = apply(point, matrix)
                vertices.append(tuple(n * unit for n in point))
            for triangle in triangles:
                indices = tuple(int(triangle.attrib[f"v{i}"]) for i in (1, 2, 3))
                if any(i < 0 or i >= len(points) for i in indices):
                    raise ValueError("Un triángulo 3MF referencia un vértice inexistente.")
                faces.append(tuple(start + i for i in indices))

        root = load(main)[0]
        unit = UNITS[root.get("unit", "millimeter")]
        for item in root.findall(f"{tag('build')}/{tag('item')}"):
            expand(main, int(item.attrib["objectid"]), (transform(item),), set())
        return Mesh(vertices, faces)


def load_mesh(path):
    extension = Path(path).suffix.lower()
    if extension == ".stl":
        return stl(Path(path))
    if extension == ".3mf":
        return three_mf(Path(path))
    raise ValueError("Elige un archivo STL o 3MF.")


def place_flat(mesh):
    """Rotate a plate-like part only if a broad planar side gives better contact."""
    low, high = mesh.bounds()
    sizes = [b-a for a, b in zip(low, high)]
    axis = sizes.index(min(sizes))
    spans = sorted(sizes)
    if axis == 2 or not (0 < spans[0] <= spans[1]/4):
        return mesh, ""
    contact = {}
    tolerance = max(sizes) * 1e-6
    for direction, side in ((axis, 0), (axis, 1), (2, 0)):
        level = (low, high)[side][direction]
        i, j = (direction+1) % 3, (direction+2) % 3
        area = 0.
        for face in mesh.faces:
            a, b, c = (mesh.vertices[n] for n in face)
            if max(abs(p[direction]-level) for p in (a, b, c)) <= tolerance:
                area += abs((b[i]-a[i])*(c[j]-a[j]) - (c[i]-a[i])*(b[j]-a[j]))/2
        contact[direction, side] = area
    side = max((0, 1), key=lambda s: contact[axis, s])
    area = contact[axis, side]
    if area < spans[1]*spans[2]*.25 or area <= 2*contact[2, 0]:
        return mesh, ""
    sign = 1 if side == 0 else -1
    if axis == 1:
        vertices = [(x, -sign*z, sign*y) for x, y, z in mesh.vertices]
    else:
        vertices = [(-sign*z, y, sign*x) for x, y, z in mesh.vertices]
    return Mesh(vertices, mesh.faces), f"Pieza plana tumbada. Contacto plano estimado: {area:.0f} mm²."
