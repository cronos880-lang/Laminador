"""Resolve Creality presets (factory and user) and tune them for the chosen part type.

The material profile (temperatures, flow, pressure advance, cooling, retraction) is
always taken untouched from the selected preset, typically the user's own one. The
part type only changes process settings: layer height, walls, shells, infill,
ironing, seam and outer-wall speed.
"""
import csv
import json
import logging
from math import ceil, cos, hypot, radians
from pathlib import Path
import re

from .project import profile_kind, rectangle


MODES = ("Pruebas", "Estándar", "Mecánica", "Visual")
KINDS = ("machine", "filament", "process")
USER_MARK = "★ "
# Spanish label -> Creality 7.x value (InfillPattern enum in PrintConfig.cpp).
PATTERNS = {
    "Giroide": "gyroid",
    "Cúbico": "cubic",
    "Rejilla": "grid",
    "Panal 3D": "3dhoneycomb",
    "Panal de abeja": "honeycomb",
    "Triángulos": "triangles",
    "Cruzado": "crosshatch",
    "Rectilíneo": "zig-zag",
    "Concéntrico": "concentric",
    "Rayo (solo sostiene techos)": "lightning",
}
PATTERN_LABELS = {value: label for label, value in PATTERNS.items()}
# Part type -> (infill %, infill pattern).
MODE_INFILL = {
    "Pruebas": (10, "grid"),
    "Estándar": (20, "cubic"),
    "Mecánica": (40, "gyroid"),
    "Visual": (15, "gyroid"),
}
# Preset bookkeeping that never belongs in project_settings.
META = ("type", "name", "inherits", "from", "version", "instantiation", "compatible_printers",
        "compatible_prints", "setting_id", "filament_id", "base_id", "user_id", "updated_time",
        "is_custom_defined", "description", "renamed_from")


def first(value):
    return value[0] if isinstance(value, list) and value else value


def number(value, default=0.):
    try:
        return float(str(first(value)).strip().rstrip("%"))
    except (TypeError, ValueError):
        return default


def pattern_label(value):
    return PATTERN_LABELS.get(value, value or "")


def line_width(config, key, nozzle):
    raw = str(first(config.get(key, "")) or "")
    if raw.endswith("%"):
        return nozzle * number(raw) / 100
    width = number(raw)
    return width if width > 0 else nozzle * 1.125


def cap(config, key, top):
    """Limit a speed or acceleration, keeping its scalar or list format."""
    def limited(value):
        text = str(value)
        if text.endswith("%") or text in ("", "nil"):
            return value
        try:
            current = float(text)
        except ValueError:
            return value
        return f"{min(current, top) if current > 0 else top:g}"
    value = config.get(key)
    if isinstance(value, list):
        config[key] = [limited(v) for v in value]
    elif value is not None:
        config[key] = limited(value)


class Shape:
    """Geometry facts used to choose layer height and supports."""

    def __init__(self, mesh):
        low, high = mesh.bounds()
        self.height = high[2] - low[2]
        self.area = self.sloped = volume = 0.
        lowest = highest = None
        for face in mesh.faces:
            a, b, c = (mesh.vertices[i] for i in face)
            u = [y-x for x, y in zip(a, b)]
            v = [y-x for x, y in zip(a, c)]
            nx, ny, nz = u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]
            size = hypot(nx, ny, nz)
            if not size:
                continue
            # Cross products are twice the triangle area; tiny bevels are ignored by ratio.
            self.area += size
            vertical = nz / size
            if .01 < abs(vertical) < .9999:
                self.sloped += size
            volume += sum((x-y)*n for x, y, n in zip(a, low, (nx, ny, nz)))
            if max(a[2], b[2], c[2]) > low[2] + 1e-6:
                lowest = vertical if lowest is None else min(lowest, vertical)
                highest = vertical if highest is None else max(highest, vertical)
        # Normals of a mesh with inverted winding point inwards; the volume sign tells.
        self.steepest_down = None
        if volume and lowest is not None:
            self.steepest_down = lowest if volume > 0 else -highest

    def has_slopes(self):
        return self.sloped > self.area * .01

    def overhangs(self, angle):
        """True when a face hangs lower than the support threshold angle (from horizontal)."""
        return (self.steepest_down is not None and 0 < angle < 90
                and self.steepest_down < -cos(radians(angle)))


def choose_layer(mode, nozzle, shape, available=(), default=None, first_layer=None):
    """Return (layer height, explanation)."""
    if mode == "Pruebas":
        layer = max(available) if available else round(nozzle * .6, 2)
        return layer, f"Capa gruesa de {layer:g} mm para imprimir rápido."
    if mode in ("Estándar", "Mecánica"):
        layer = default or round(nozzle * .5, 2)
        why = ("buena unión entre capas para resistir" if mode == "Mecánica"
               else "equilibrio entre tiempo y acabado")
        return layer, f"Capa de {layer:g} mm: {why}."
    candidates = [round(nozzle * f, 2) for f in (.3, .4, .5)]
    if shape is None or shape.has_slopes():
        return candidates[0], (f"Capa fina de {candidates[0]:g} mm para reducir el escalonado"
                               " de las superficies inclinadas y curvas.")
    first_layer = first_layer or candidates[-1]

    def error(layer):
        span = max(0, shape.height - first_layer)
        return round(abs(first_layer + round(span/layer)*layer - shape.height), 6), layer
    layer = min(candidates, key=error)
    return layer, (f"Predominan caras planas: capa de {layer:g} mm, la que mejor reproduce"
                   " la altura total de la pieza.")


def tune(config, mode, shape, layer):
    """Apply the part type to a resolved configuration. Returns explanatory notes."""
    if mode not in MODES:
        raise ValueError("Tipo de pieza desconocido.")
    nozzle = number(config.get("nozzle_diameter"), .4)
    config["layer_height"] = f"{layer:g}"
    infill, pattern = MODE_INFILL[mode]
    config["sparse_infill_density"] = f"{infill}%"
    config["sparse_infill_pattern"] = pattern
    config["ironing_type"] = "no ironing"
    walls = int(number(config.get("wall_loops"), 2))
    notes = []
    if mode == "Pruebas":
        config.update(wall_loops="2", top_shell_layers="3", bottom_shell_layers="2",
                      top_shell_thickness="0", bottom_shell_thickness="0")
        notes.append("2 paredes, 3 capas de techo y 2 de suelo, relleno 10 % en rejilla."
                     " Sirve para comprobar medidas y encajes, no para uso final.")
    elif mode == "Estándar":
        config["wall_loops"] = str(max(3, walls))
        notes.append(f"{config['wall_loops']} paredes y relleno cúbico al 20 %:"
                     " resistente en todas direcciones sin alargar mucho la impresión.")
    elif mode == "Mecánica":
        # About 2.4 mm of perimeter: most of the strength of a printed part is in its walls.
        width = line_width(config, "inner_wall_line_width", nozzle)
        loops = max(4, walls, ceil(2.4 / width - 1e-9))
        top = max(int(number(config.get("top_shell_layers"), 0)), ceil(1.2 / layer - 1e-9))
        bottom = max(int(number(config.get("bottom_shell_layers"), 0)), ceil(1.0 / layer - 1e-9))
        config.update(wall_loops=str(loops), top_shell_layers=str(top),
                      bottom_shell_layers=str(bottom), top_shell_thickness="1.2",
                      bottom_shell_thickness="1")
        notes.append(f"{loops} paredes (unos {loops*width:.1f} mm de contorno macizo), "
                     f"{top} capas de techo y {bottom} de suelo.")
        notes.append("Relleno giroide al 40 %: reparte el esfuerzo por igual en todas"
                     " direcciones. Para piezas muy cargadas sube el relleno al 60-100 %.")
        notes.append("La pieza es más débil entre capas: oriéntala para que la fuerza"
                     " principal no intente separar capas.")
    else:
        config["wall_loops"] = str(max(3, walls))
        config.update(ironing_type="top", seam_position="aligned",
                      wall_sequence="inner wall/outer wall", top_shell_thickness="1")
        cap(config, "outer_wall_speed", 120)
        cap(config, "outer_wall_acceleration", 2000)
        cap(config, "top_surface_speed", 150)
        notes.append("Alisado (ironing) de las superficies superiores para dejarlas lisas.")
        notes.append("Pared exterior más lenta (máx. 120 mm/s y 2000 mm/s²) contra las marcas"
                     " de vibración, costura alineada y pared exterior impresa después de las interiores.")
        notes.append("Relleno giroide al 15 %, que no se marca a través del techo.")
    angle = number(config.get("support_threshold_angle"), 0)
    if shape is not None and shape.overhangs(angle):
        config["enable_support"] = "1"
        if not str(config.get("support_type", "")).endswith("(auto)"):
            config["support_type"] = "normal(auto)"
        notes.append("Hay voladizos en esta orientación: se activan los soportes automáticos.")
    return notes


def template_profile(base, mode, mesh):
    """Tune a profile read from a saved Creality project."""
    application, config = base
    config = dict(config)
    shape = Shape(mesh) if mesh is not None else None
    nozzle = number(config.get("nozzle_diameter"), .4)
    layer, why = choose_layer(mode, nozzle, shape, default=number(config.get("layer_height")) or None,
                              first_layer=number(config.get("initial_layer_print_height")) or None)
    notes = [why] + tune(config, mode, shape, layer)
    return (application, config), notes


def material_summary(config):
    """The material values the user calibrates, as read from the selected preset."""
    def value(key, unit=""):
        raw = first(config.get(key))
        return f"{raw}{unit}" if raw not in (None, "", "nil") else "—"
    pa = (value("pressure_advance") if str(first(config.get("enable_pressure_advance", "0"))) == "1"
          else "el de la impresora")
    return (f"Boquilla {value('nozzle_temperature', ' °C')} (1.ª capa "
            f"{value('nozzle_temperature_initial_layer', ' °C')}) · Cama {value('hot_plate_temp', ' °C')}\n"
            f"Flujo {value('filament_flow_ratio')} · PA {pa} · "
            f"Máx. {value('filament_max_volumetric_speed', ' mm³/s')}")


class Catalog:
    def __init__(self, directory, version, user_dirs=()):
        self.directory = Path(directory) / "Creality"
        index = json.loads((self.directory.parent / "Creality.json").read_text(encoding="utf-8-sig"))
        self.files = {kind: {r["name"]: self.directory / r["sub_path"]
                             for r in index[kind + "_list"]}
                      for kind in KINDS}
        self.user = {kind: {} for kind in KINDS}
        for folder in user_dirs:
            self.load_user(Path(folder))
        self.nozzles = {}
        for name in self.files["machine"]:
            match = re.fullmatch(r"Creality K1C (\d+(?:\.\d+)?) nozzle", name)
            if match:
                self.nozzles[match[1]] = name
        formats = json.loads(Path(__file__).with_name("formats.json").read_text())
        self.formats = {key: fmt for fmt, keys in formats[version[:3]].items() for key in keys.split()}
        self.version = version
        self.cache = {}

    def load_user(self, folder):
        """Read a Creality user folder (user/<id>) with machine, filament and process subfolders."""
        for kind in KINDS:
            for sub in (folder / kind / "base", folder / kind):
                if not sub.is_dir():
                    continue
                for path in sorted(sub.glob("*.json")):
                    try:
                        data = json.loads(path.read_text(encoding="utf-8-sig"))
                    except (OSError, ValueError):
                        logging.warning("Perfil ilegible: %s", path)
                        continue
                    if not isinstance(data, dict) or profile_kind(data) not in (kind, None):
                        continue
                    name = str(data.get("name") or path.stem)
                    if name not in self.files[kind]:
                        self.user[kind].setdefault(name, data)

    def load(self, kind, name):
        if name in self.user[kind]:
            return self.user[kind][name]
        if name in self.files[kind]:
            return json.loads(self.files[kind][name].read_text(encoding="utf-8-sig"))
        raise ValueError(f"No se encuentra el perfil «{name}». Comprueba que existe en Creality Print.")

    def chain(self, kind, name):
        profiles, seen = [], set()
        while name:
            if name in seen:
                raise ValueError("Herencia circular en los perfiles.")
            seen.add(name)
            data = self.load(kind, name)
            profiles.append((name, data))
            name = data.get("inherits")
        return profiles

    def resolve(self, kind, name):
        result = {}
        for _, data in reversed(self.chain(kind, name)):
            result.update(data)
        return result

    def system_parent(self, kind, name):
        """Nearest factory ancestor of a user preset; empty for factory presets."""
        if name not in self.user[kind]:
            return ""
        return next((n for n, _ in self.chain(kind, name) if n in self.files[kind]), "")

    def own_keys(self, kind, name):
        keys = set()
        for n, data in self.chain(kind, name):
            if n in self.files[kind]:
                break
            keys.update(data)
        return sorted(keys - set(META))

    def printers(self, nozzle):
        """Factory printer for the nozzle plus the user's printers derived from it."""
        machine = self.nozzles[nozzle]
        names = [machine]
        for name in sorted(self.user["machine"], key=str.lower):
            try:
                if any(n == machine for n, _ in self.chain("machine", name)):
                    names.append(name)
            except ValueError:
                logging.warning("Perfil de impresora sin base: %s", name)
        return names

    def compatible(self, name, printers):
        try:
            for _, data in self.chain("filament", name):
                allowed = data.get("compatible_printers")
                if isinstance(allowed, str):
                    allowed = [s for s in allowed.split(";") if s]
                if allowed:
                    return bool(set(printers) & set(allowed))
        except ValueError:
            logging.warning("Perfil de material sin base: %s", name)
            return False
        return True

    def hidden(self, nozzle):
        """The user's materials not offered for this nozzle, with the reason."""
        printers = self.printers(nozzle)
        result = {}
        for name in sorted(self.user["filament"], key=str.lower):
            try:
                self.resolve("filament", name)
            except ValueError as error:
                result[name] = str(error)
                continue
            if not self.compatible(name, printers):
                result[name] = "es de otra impresora o boquilla"
        return result

    def materials(self, nozzle):
        """Map display label -> preset name. The user's own materials come first."""
        machine = self.nozzles[nozzle]
        hidden = self.hidden(nozzle)
        mine = {USER_MARK + name: name for name in sorted(self.user["filament"], key=str.lower)
                if name not in hidden}
        suffix = " @" + machine
        factory = {name.removesuffix(suffix): name for name in sorted(self.files["filament"])
                   if name.endswith(suffix)}
        return {**mine, **factory}

    def shape(self, mesh):
        cached = self.cache.get("shape")
        if cached is None or cached[0] is not mesh:
            cached = self.cache["shape"] = mesh, Shape(mesh)
        return cached[1]

    def recommend(self, mesh, nozzle, material, mode="Visual", printer=None):
        machine = self.nozzles[nozzle]
        printer = printer or machine
        filament = self.materials(nozzle).get(material, material)
        suffix = " @" + machine
        presets = [self.resolve("process", name) for name in self.files["process"]
                   if name.endswith(suffix)]
        if not presets:
            raise ValueError("Falta un proceso de la K1C para esta boquilla.")
        printer_data = self.resolve("machine", printer)
        shape = None
        if mesh is not None:
            low, high = mesh.bounds()
            xs, ys, height = rectangle(printer_data)
            if any(b-a > limit for a, b, limit in zip(low, high, (xs[1]-xs[0], ys[1]-ys[0], height))):
                raise ValueError("La pieza excede la base o la altura disponible en esta orientación.")
            shape = self.shape(mesh)
        default = next((p for p in presets if p["name"] == printer_data.get("default_print_profile")),
                       None)
        if default is None:
            default = min(presets, key=lambda p: abs(number(p["layer_height"]) - float(nozzle)/2))
        layer, why = choose_layer(mode, float(nozzle), shape,
                                  sorted({number(p["layer_height"]) for p in presets}),
                                  number(default["layer_height"]),
                                  number(default.get("initial_layer_print_height")) or None)
        # The closest factory process gives speeds tuned for that layer height.
        standard = number(default["layer_height"])
        process = min(presets, key=lambda p: (round(abs(number(p["layer_height"]) - layer), 6),
                                              abs(number(p["layer_height"]) - standard)))
        filament_data = self.resolve("filament", filament)
        config = {**printer_data, **process, **filament_data}
        for key in META:
            config.pop(key, None)
        self.normalize(config)
        config.update({"name": "project_settings", "from": "project", "version": self.version})
        config.update(printer_settings_id=printer, print_settings_id=process["name"],
                      filament_settings_id=[filament])
        filament_id = next((d["filament_id"] for _, d in self.chain("filament", filament)
                            if d.get("filament_id")), None)
        if filament_id:
            config["filament_ids"] = [filament_id]
        before = dict(config)
        notes = [why] + tune(config, mode, shape, layer)
        changed = sorted(k for k in config if config[k] != before.get(k))
        # Lets Creality Print link the project to the user's own presets by name.
        config["inherits_group"] = ["", self.system_parent("filament", filament),
                                    self.system_parent("machine", printer)]
        config["different_settings_to_system"] = [
            ";".join(changed), ";".join(self.own_keys("filament", filament)),
            ";".join(self.own_keys("machine", printer))]
        if mesh is None:
            notes = ["Propuesta inicial. Carga una pieza para analizar su geometría."] + notes[1:]
        return ("Creality_Print V" + self.version, config), notes

    def normalize(self, config):
        for key, value in list(config.items()):
            fmt = self.formats.get(key, "")
            if fmt.startswith("list_"):
                if not isinstance(value, list):
                    if fmt == "list_string":
                        value = next(csv.reader([value], delimiter=";")) if value else []
                    else:
                        value = re.split("[,;]", value) if value else []
                if fmt == "list_percent":
                    value = [n + "%" if n and n != "nil" and not n.endswith("%") else n for n in value]
                config[key] = value
            elif fmt == "percent" and isinstance(value, str) and value and not value.endswith("%"):
                config[key] = value + "%"
        curve = config.get("small_area_infill_flow_compensation_model")
        if isinstance(curve, list):
            config["small_area_infill_flow_compensation_model"] = [s.removeprefix(r"\n") for s in curve]
