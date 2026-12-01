"""Resolve installed Creality presets and choose a process for the loaded mesh."""
import csv
import json
from math import cos, hypot, radians
from pathlib import Path
import re

from .project import rectangle


MODES = ("Pruebas", "Estándar", "Mecánica", "Visual")


def apply_mode(config, mode):
    if mode not in MODES:
        raise ValueError("Modo de laminado desconocido.")
    if mode == "Pruebas":
        config.update(sparse_infill_density="10%", top_shell_layers="2", bottom_shell_layers="2",
                      top_shell_thickness="0", bottom_shell_thickness="0")
    elif mode == "Estándar":
        config["sparse_infill_density"] = "35%"
    elif mode == "Mecánica":
        config["sparse_infill_density"] = "45%"
        config["wall_loops"] = str(max(4, int(config.get("wall_loops", 2))))
    return config


class Catalog:
    def __init__(self, directory, version):
        self.directory = Path(directory) / "Creality"
        index = json.loads((self.directory.parent / "Creality.json").read_text(encoding="utf-8-sig"))
        self.files = {kind: {r["name"]: self.directory / r["sub_path"]
                             for r in index[kind + "_list"]}
                      for kind in ("machine", "filament", "process")}
        self.nozzles = {}
        for name in self.files["machine"]:
            match = re.fullmatch(r"Creality K1C (\d+(?:\.\d+)?) nozzle", name)
            if match:
                self.nozzles[match[1]] = name
        formats = json.loads(Path(__file__).with_name("formats.json").read_text())
        self.formats = {key: fmt for fmt, keys in formats[version[:3]].items() for key in keys.split()}
        self.version = version

    def materials(self, nozzle):
        suffix = " @" + self.nozzles[nozzle]
        return sorted(name.removesuffix(suffix) for name in self.files["filament"]
                      if name.endswith(suffix))

    def resolve(self, kind, name):
        profiles = []
        seen = set()
        while name:
            if name in seen:
                raise ValueError("Herencia circular en los perfiles instalados.")
            seen.add(name)
            path = self.files[kind][name]
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            profiles.append(data)
            name = data.get("inherits")
        result = {}
        for data in reversed(profiles):
            result.update(data)
        return result

    def recommend(self, mesh, nozzle, material, mode="Visual"):
        machine = self.nozzles[nozzle]
        suffix = " @" + machine
        filament = material + suffix
        presets = [self.resolve("process", name) for name in self.files["process"]
                   if name.endswith(suffix)]
        if not presets:
            raise ValueError("Falta un proceso de la K1C para esta boquilla.")
        printer = self.resolve("machine", machine)
        area = sloped_area = volume = 0.
        downward = []
        if mesh is not None:
            low, high = mesh.bounds()
            xs, ys, height = rectangle(printer)
            if any(b-a > limit for a, b, limit in zip(low, high, (xs[1]-xs[0], ys[1]-ys[0], height))):
                raise ValueError("La pieza excede la base o la altura disponible en esta orientación.")
            # Cross products are twice the triangle area; use them to ignore tiny bevels.
            for face in mesh.faces:
                a, b, c = (mesh.vertices[i] for i in face)
                u = [y-x for x, y in zip(a, b)]
                v = [y-x for x, y in zip(a, c)]
                nx, ny, nz = u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]
                size = hypot(nx, ny, nz)
                if not size:
                    continue
                area += size
                vertical = nz / size
                if .01 < abs(vertical) < .9999:
                    sloped_area += size
                volume += sum((x-y)*n for x, y, n in zip(a, low, (nx, ny, nz)))
                if max(a[2], b[2], c[2]) > low[2]+1e-6:
                    downward.append(vertical)
        if mode == "Pruebas":
            process = max(presets, key=lambda p: float(p["layer_height"]))
            reason = "Para la prueba rápida se elige el proceso con la capa más gruesa disponible y un relleno del 10 %. Se reducen las tapas a dos capas por cara."
        elif mode in ("Estándar", "Mecánica"):
            default_name = printer.get("default_print_profile")
            process = next((p for p in presets if p["name"] == default_name), None)
            if process is None:
                process = min(presets, key=lambda p: abs(float(p["layer_height"])-float(nozzle)/2))
            reason = ("Proceso normal de la boquilla y 35 % de relleno para uso funcional."
                      if mode == "Estándar" else
                      "Se refuerza el contorno con al menos cuatro paredes y se propone 45 % de relleno.")
        elif mesh is None or sloped_area > area * .01:
            process = min(presets, key=lambda p: float(p["layer_height"]))
            reason = "Hay superficies inclinadas. Se usa el proceso de capa más fina disponible para reducir el escalonado."
        else:
            def height_error(p):
                layer = float(p["layer_height"])
                first = float(p.get("initial_layer_print_height", layer))
                span = max(0, high[2]-low[2]-first)
                return round(abs(first + round(span/layer)*layer - (high[2]-low[2])), 6), layer
            process = min(presets, key=height_error)
            reason = "Predominan caras planas. Se prioriza la altura de capa que mejor reproduce la altura total, con preferencia por el acabado fino."
        if mesh is None:
            reason = "Propuesta inicial. Carga una pieza para analizar su geometría."
        filament_data = self.resolve("filament", filament)
        config = {**printer, **process, **filament_data}
        for key in ("type", "name", "inherits", "from", "version", "instantiation",
                    "compatible_printers", "compatible_prints", "setting_id", "filament_id"):
            config.pop(key, None)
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
        config.update({"name": "project_settings", "from": "project", "version": self.version})
        config.update(printer_settings_id=machine, print_settings_id=process["name"],
                      filament_settings_id=[filament])
        if filament_data.get("filament_id"):
            config["filament_ids"] = [filament_data["filament_id"]]
        angle = float(process.get("support_threshold_angle", 0))
        if volume and 0 < angle < 90:
            sign = 1 if volume > 0 else -1
            if any(z * sign < -cos(radians(angle)) for z in downward):
                config["enable_support"] = "1"
                config["support_type"] = "normal(auto)"
                reason += " La orientación presenta posibles voladizos. Se activan los soportes automáticos para que el laminador determine su ubicación."
        return ("Creality_Print V" + self.version, apply_mode(config, mode)), reason
