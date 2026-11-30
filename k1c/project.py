"""Creality project adapter. Profiles are read from a locally saved project."""
import json
from math import isfinite
import os
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .mesh import CORE, MODEL_REL, open_archive, xml

MODEL = "3D/3dmodel.model"
SETTINGS = "Metadata/project_settings.config"
OBJECTS = "Metadata/model_settings.config"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPE_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def output_file(path, writer):
    """Create a new file exclusively and clean up a failed write."""
    with Path(path).open("xb") as stream:
        try:
            writer(stream)
        except BaseException:
            stream.close()
            Path(path).unlink(missing_ok=True)
            raise


def rectangle(config):
    area = config["printable_area"]
    points = [tuple(map(float, value.split("x")))
              for value in (area.split(",") if isinstance(area, str) else area)]
    if len(points) != 4 or any(len(point) != 2 or not all(map(isfinite, point)) for point in points):
        raise ValueError("El perfil debe declarar una base rectangular.")
    xs, ys = (sorted(set(axis)) for axis in zip(*points))
    if len(xs) != 2 or len(ys) != 2 or len(set(points)) != 4:
        raise ValueError("El perfil debe declarar una base rectangular.")
    height = float(config["printable_height"])
    if not isfinite(height) or height <= 0:
        raise ValueError("La altura imprimible del perfil es inválida.")
    return xs, ys, height


class CrealityAdapter:
    def read_profile(self, path):
        with open_archive(path) as archive:
            root = xml(archive.read(MODEL))
            application = next((item.text for item in root.iter()
                                if item.get("name") == "Application"), "") or ""
            if not re.search(r"Creality[_ ]Print\s+V?7\.[23](?!\d)", application, re.I):
                raise ValueError("Usa un proyecto guardado en Creality Print 7.2 o 7.3.")
            config = json.loads(archive.read(SETTINGS))
        if not isinstance(config, dict) or config.get("printer_model") != "Creality K1C":
            raise ValueError("La plantilla debe usar un perfil Creality K1C.")
        for key in ("filament_type", "filament_settings_id", "nozzle_diameter"):
            values = config[key]
            if not isinstance(values, list) or len(values) != 1 or not values[0]:
                raise ValueError("La V0.1 admite un solo filamento y una sola boquilla por plantilla.")
        nozzle = float(config["nozzle_diameter"][0])
        if not isfinite(nozzle) or nozzle <= 0:
            raise ValueError("El diámetro de boquilla es inválido.")
        rectangle(config)
        return application, config

    def export(self, path, mesh, name, profile, changes):
        application, original = profile
        config = {**original, **changes}
        xs, ys, height = rectangle(config)
        low, high = mesh.bounds()
        dimensions = tuple(b - a for a, b in zip(low, high))
        if any(size > limit for size, limit in zip(dimensions, (xs[1]-xs[0], ys[1]-ys[0], height))):
            raise ValueError("La pieza no cabe en el volumen imprimible del perfil.")
        offset = ((sum(xs)-low[0]-high[0])/2, (sum(ys)-low[1]-high[1])/2, -low[2])
        root = ET.Element("model", {"xmlns": CORE, "unit": "millimeter"})
        ET.SubElement(root, "metadata", name="Application").text = application
        ET.SubElement(root, "metadata", name="BambuStudio:3mfVersion").text = "1"
        resources = ET.SubElement(root, "resources")
        model_object = ET.SubElement(resources, "object", id="1", type="model")
        model_mesh = ET.SubElement(model_object, "mesh")
        vertices = ET.SubElement(model_mesh, "vertices")
        for point in mesh.vertices:
            ET.SubElement(vertices, "vertex", {axis: format(n, ".12g")
                                              for axis, n in zip("xyz", point)})
        triangles = ET.SubElement(model_mesh, "triangles")
        for a, b, c in mesh.faces:
            ET.SubElement(triangles, "triangle", v1=str(a), v2=str(b), v3=str(c))
        assembly = ET.SubElement(resources, "object", id="2", type="model")
        ET.SubElement(ET.SubElement(assembly, "components"), "component", objectid="1")
        build = ET.SubElement(root, "build")
        placement = "1 0 0 0 1 0 0 0 1 " + " ".join(format(n, ".12g") for n in offset)
        ET.SubElement(build, "item", objectid="2", transform=placement, printable="1")

        settings = ET.Element("config")
        obj = ET.SubElement(settings, "object", id="2")
        ET.SubElement(obj, "metadata", key="name", value=name)
        ET.SubElement(obj, "metadata", key="extruder", value="1")
        part = ET.SubElement(obj, "part", id="1", subtype="normal_part")
        ET.SubElement(part, "metadata", key="name", value=name)
        ET.SubElement(part, "metadata", key="matrix", value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1")
        plate = ET.SubElement(settings, "plate")
        ET.SubElement(plate, "metadata", key="plater_id", value="1")
        instance = ET.SubElement(plate, "model_instance")
        for key, value in (("object_id", "2"), ("instance_id", "0"), ("identify_id", "1")):
            ET.SubElement(instance, "metadata", key=key, value=value)
        ET.SubElement(settings, "assemble")

        creality = ET.Element("config")
        version = re.search(r"7\.[23](?:\.\d+)*", application).group()
        for key, value in (("Company", "Creality"), ("Application", "Creality_Print"),
                           ("AppVersion", version)):
            ET.SubElement(creality, "metadata", key=key, value=value)

        rels = ET.Element("Relationships", xmlns=REL_NS)
        ET.SubElement(rels, "Relationship", Target="/" + MODEL, Id="rel-1", Type=MODEL_REL)
        types = ET.Element("Types", xmlns=TYPE_NS)
        for extension, mime in (
            ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
            ("model", "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"),
            ("config", "application/octet-stream"),
        ):
            ET.SubElement(types, "Default", Extension=extension, ContentType=mime)

        def write(stream):
            with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
                for entry, tree in ((MODEL, root), (OBJECTS, settings),
                                    ("Metadata/creality.config", creality),
                                    ("_rels/.rels", rels), ("[Content_Types].xml", types)):
                    archive.writestr(entry, ET.tostring(tree, encoding="utf-8", xml_declaration=True))
                archive.writestr(SETTINGS, json.dumps(config, ensure_ascii=False))
        output_file(path, write)


def installations():
    if os.name != "nt":
        return []
    import winreg

    found = {}
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, uninstall, access=winreg.KEY_READ | view) as base:
                    for idx in range(winreg.QueryInfoKey(base)[0]):
                        try:
                            with winreg.OpenKey(base, winreg.EnumKey(base, idx)) as record:
                                if not winreg.QueryValueEx(record, "DisplayName")[0].startswith("Creality Print"):
                                    continue
                                folder = winreg.QueryValueEx(record, "InstallLocation")[0].strip('"')
                                version = winreg.QueryValueEx(record, "DisplayVersion")[0]
                                exe = Path(folder) / "CrealityPrint.exe"
                                if exe.is_absolute() and exe.is_file():
                                    found[exe] = version
                        except OSError:
                            continue
            except OSError:
                continue
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        folder = os.environ.get(variable)
        if folder:
            for exe in (Path(folder) / "Creality").glob("Creality Print*/CrealityPrint.exe"):
                found.setdefault(exe, f"carpeta {exe.parent.name}; versión exacta no confirmada")
    return sorted(found.items(), key=lambda entry: (not entry[1].startswith("7."), str(entry[0])), )


def open_in_creality(executable, path):
    if os.name != "nt" or executable.name.lower() != "crealityprint.exe" or not executable.is_file():
        raise ValueError("Selecciona CrealityPrint.exe en Windows.")
    subprocess.Popen([str(executable.resolve()), str(Path(path).resolve())],
                     cwd=executable.parent)
