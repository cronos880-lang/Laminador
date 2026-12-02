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
# Creality PrintObjectConfig and PrintRegionConfig fields serialized inside <object>.
OBJECT_OPTIONS = (
    "layer_height", "wall_loops", "sparse_infill_density", "sparse_infill_pattern",
    "top_shell_layers", "bottom_shell_layers", "top_shell_thickness", "bottom_shell_thickness",
    "support_line_width", "enable_support", "support_type", "support_threshold_angle",
    "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "top_surface_speed",
    "bridge_flow", "ironing_flow", "xy_hole_compensation",
    "ironing_type", "ironing_spacing", "ironing_speed", "seam_position", "wall_sequence",
    "outer_wall_acceleration", "top_surface_pattern", "wall_generator", "precise_outer_wall",
    "wipe_before_external_loop", "infill_wall_overlap", "seam_slope_type", "seam_slope_conditional",
    "scarf_joint_speed", "brim_type", "brim_width", "fuzzy_skin", "inner_wall_speed",
    "internal_solid_infill_speed",
)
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

    def export(self, path, mesh, name, profile, changes, *, comparison=None):
        """For a comparison the global process is Standard and each object has its own overrides."""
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
        build = ET.SubElement(root, "build")
        settings = ET.Element("config")
        plate = ET.Element("plate")
        ET.SubElement(plate, "metadata", key="plater_id", value="1")
        positions = [(0, 0)]
        objects = [(name, config)]
        if comparison is not None:
            from .automatic import COMPARE_MODES as MODES

            if set(comparison) != set(MODES):
                raise ValueError("Se necesitan los cuatro modos para comparar.")
            objects = [(mode, comparison[mode]) for mode in MODES]
            # Reserve space for brim around each part, between copies and at bed edges.
            margin = max(6., max(float(c.get("brim_width", 0)) + 3 for _, c in objects))
            dx, dy = dimensions[0]/2 + margin, dimensions[1]/2 + margin
            if 4*dx > xs[1]-xs[0] or 4*dy > ys[1]-ys[0]:
                raise ValueError("Las cuatro copias con margen no caben en una cuadrícula de 2 × 2.")
            positions = [(-dx, -dy), (dx, -dy), (-dx, dy), (dx, dy)]
            config["print_sequence"] = "by layer"
        for index, ((label, values), (dx, dy)) in enumerate(zip(objects, positions)):
            object_id = str(index+2)
            assembly = ET.SubElement(resources, "object", id=object_id, type="model", name=label)
            ET.SubElement(ET.SubElement(assembly, "components"), "component", objectid="1")
            placement = (offset[0]+dx, offset[1]+dy, offset[2])
            transform = "1 0 0 0 1 0 0 0 1 " + " ".join(format(n, ".12g") for n in placement)
            ET.SubElement(build, "item", objectid=object_id, transform=transform, printable="1")

            obj = ET.SubElement(settings, "object", id=object_id)
            ET.SubElement(obj, "metadata", key="name", value=label)
            ET.SubElement(obj, "metadata", key="extruder", value="1")
            for key in OBJECT_OPTIONS:
                if key in values:
                    value = values[key]
                    if isinstance(value, list):
                        value = ",".join(value)
                    ET.SubElement(obj, "metadata", key=key, value=str(value))
            part = ET.SubElement(obj, "part", id="1", subtype="normal_part")
            ET.SubElement(part, "metadata", key="name", value=label)
            ET.SubElement(part, "metadata", key="matrix", value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1")
            instance = ET.SubElement(plate, "model_instance")
            for key, value in (("object_id", object_id), ("instance_id", "0"), ("identify_id", str(index+1))):
                ET.SubElement(instance, "metadata", key=key, value=value)
        settings.append(plate)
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


def own_profiles():
    """Folder where profiles imported by hand are kept (same layout as a Creality user folder)."""
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state"
    return Path(base) / "K1CPrintOptimizer" / "perfiles"


def user_preset_dirs(version):
    """Creality user folders, %APPDATA%\\Creality\\Creality Print\\<7.0|7.3>\\user\\<id>.

    7.2 keeps its data in the 7.0 folder and 7.3 in 7.3. The folder of the running
    version goes first so its presets win over older copies with the same name.
    """
    folders = [own_profiles()]
    appdata = os.environ.get("APPDATA")
    if appdata:
        root = Path(appdata) / "Creality" / "Creality Print"
        preferred = "7.0" if version.startswith("7.2") else version[:3]
        versions = sorted((d for d in root.glob("*") if d.is_dir()),
                          key=lambda d: (d.name != preferred, d.name), reverse=False)
        for folder in versions:
            folders.extend(sorted(d for d in (folder / "user").glob("*") if d.is_dir()))
    return folders


def profile_kind(data):
    """machine, filament or process; older exports may omit "type"."""
    if not isinstance(data, dict):
        return None
    if data.get("type") in ("machine", "filament", "process"):
        return data["type"]
    if "type" in data:
        return None
    for kind, key in (("filament", "filament_type"), ("filament", "nozzle_temperature"),
                      ("machine", "printable_area"), ("process", "wall_loops")):
        if key in data:
            return kind
    return None


def import_profiles(path):
    """Copy Creality preset JSON files (single file or exported ZIP) to own_profiles()."""
    path = Path(path)
    items = []
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.filename.lower().endswith(".json") and entry.file_size < 4 * 1024 * 1024:
                    items.append(archive.read(entry))
    else:
        if path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("El perfil supera 4 MiB.")
        items.append(path.read_bytes())
    saved = []
    for raw in items:
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except ValueError:
            continue
        kind = profile_kind(data)
        if kind not in ("machine", "filament", "process") or not data.get("name"):
            continue
        name = re.sub(r'[<>:"/\\|?*]', "_", str(data["name"]))
        target = own_profiles() / kind / (name + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        saved.append((kind, data["name"]))
    if not saved:
        raise ValueError("No se encontraron perfiles de Creality Print (JSON con «type» y «name»).")
    return saved


def open_in_creality(executable, path):
    if os.name != "nt" or executable.name.lower() != "crealityprint.exe" or not executable.is_file():
        raise ValueError("Selecciona CrealityPrint.exe en Windows.")
    subprocess.Popen([str(executable.resolve()), str(Path(path).resolve())],
                     cwd=executable.parent)
