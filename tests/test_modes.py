import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from k1c.automatic import COMPARE_MODES, MODES, Catalog, Shape, stand_up, template_profile
from k1c.mesh import Mesh, place_flat
from k1c.project import SETTINGS, CrealityAdapter, MODEL, OBJECTS, import_profiles

MACHINE = "Creality K1C 0.4 nozzle"


def box(top_shift=0.):
    """20 mm cube; top_shift > 0 tilts the top face."""
    v = [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
         (0, 0, 20), (20, 0, 20), (20, 20, 20 - top_shift), (0, 20, 20 - top_shift)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return Mesh(v, f)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def factory(root):
    """A miniature Creality resources/profiles tree with the real naming scheme."""
    base = root / "Creality"
    index = {"machine_list": [], "process_list": [], "filament_list": []}

    def add(kind, name, data):
        write(base / kind / f"{name}.json", {"name": name, "type": kind, **data})
        index[kind + "_list"].append({"name": name, "sub_path": f"{kind}/{name}.json"})

    add("machine", MACHINE, {"printable_area": ["0x0", "220x0", "220x220", "0x220"],
                             "printable_height": "250", "nozzle_diameter": ["0.4"],
                             "printer_model": "Creality K1C",
                             "default_print_profile": "0.20mm Standard @" + MACHINE})
    common = {"wall_loops": "2", "top_shell_layers": "5", "bottom_shell_layers": "3",
              "sparse_infill_density": "15%", "sparse_infill_pattern": "grid",
              "outer_wall_speed": "200", "outer_wall_acceleration": "3000",
              "top_surface_speed": "200", "inner_wall_line_width": "0.45",
              "support_threshold_angle": "30", "enable_support": "0",
              "support_type": "normal(auto)", "initial_layer_print_height": "0.2",
              "ironing_type": "no ironing", "seam_position": "aligned"}
    add("process", "fdm_process_common", common)
    for layer in ("0.08", "0.16", "0.20", "0.24"):
        add("process", f"{layer}mm Standard @{MACHINE}",
            {"inherits": "fdm_process_common", "layer_height": layer.rstrip("0").rstrip(".")})
    add("filament", "fdm_filament_pla", {"filament_type": ["PLA"], "nozzle_temperature": ["220"],
                                         "filament_flow_ratio": ["0.98"], "filament_id": "GFL99"})
    add("filament", "Generic PLA @" + MACHINE, {"inherits": "fdm_filament_pla",
                                                "compatible_printers": [MACHINE]})
    add("filament", "Generic PETG @Creality K1 0.4 nozzle",
        {"inherits": "fdm_filament_pla", "filament_type": ["PETG"],
         "compatible_printers": ["Creality K1 0.4 nozzle"]})
    write(root / "Creality.json", index)


class Profiles(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        factory(self.root / "profiles")
        self.user = self.root / "user" / "1234"
        write(self.user / "filament" / "Mi PLA.json",
              {"type": "filament", "name": "Mi PLA", "inherits": "Generic PLA @" + MACHINE,
               "from": "User", "nozzle_temperature": ["212"], "filament_flow_ratio": ["0.95"],
               "compatible_printers": []})
        write(self.user / "filament" / "PETG de otra.json",
              {"type": "filament", "name": "PETG de otra",
               "inherits": "Generic PETG @Creality K1 0.4 nozzle", "from": "User"})
        write(self.user / "machine" / "Mi K1C.json",
              {"type": "machine", "name": "Mi K1C", "inherits": MACHINE, "z_offset": "0.05"})
        self.catalog = Catalog(self.root / "profiles", "7.3.3", [self.user])

    def test_user_material_values_are_kept_in_every_mode(self):
        materials = self.catalog.materials("0.4")
        self.assertEqual(list(materials)[0], "★ Mi PLA")
        self.assertNotIn("★ PETG de otra", materials)
        self.assertEqual(list(self.catalog.hidden("0.4")), ["PETG de otra"])
        self.assertEqual(self.catalog.printers("0.4"), [MACHINE, "Mi K1C"])
        for mode in MODES:
            (_, config), notes = self.catalog.recommend(box(), "0.4", "★ Mi PLA", mode, "Mi K1C")
            self.assertEqual(config["nozzle_temperature"], ["212"])
            self.assertEqual(config["filament_flow_ratio"], ["0.95"])
            self.assertEqual(config["filament_settings_id"], ["Mi PLA"])
            self.assertEqual(config["filament_ids"], ["GFL99"])
            self.assertEqual(config["printer_settings_id"], "Mi K1C")
            self.assertEqual(config["z_offset"], "0.05")
            self.assertEqual(config["inherits_group"], ["", "Generic PLA @" + MACHINE, MACHINE])
            self.assertIn("nozzle_temperature", config["different_settings_to_system"][1])
            self.assertTrue(notes)

    def test_part_types_change_process_settings(self):
        result = {mode: self.catalog.recommend(box(), "0.4", "★ Mi PLA", mode)[0][1] for mode in MODES}
        self.assertEqual(result["Pruebas"]["layer_height"], "0.24")
        self.assertEqual(result["Pruebas"]["sparse_infill_density"], "10%")
        self.assertEqual(result["Estándar"]["layer_height"], "0.2")
        self.assertEqual(result["Estándar"]["sparse_infill_pattern"], "cubic")
        strong = result["Mecánica"]
        self.assertEqual((strong["wall_loops"], strong["sparse_infill_pattern"]), ("6", "cubic"))
        self.assertEqual(strong["wall_sequence"], "inner-outer-inner wall")
        self.assertEqual((strong["top_shell_layers"], strong["bottom_shell_layers"]), ("6", "5"))
        visual = result["Visual"]
        self.assertEqual(visual["ironing_type"], "top")
        self.assertEqual(visual["wall_generator"], "classic")
        self.assertEqual(visual["wall_sequence"], "inner-outer-inner wall")
        self.assertEqual(visual["infill_wall_overlap"], "15%")
        self.assertEqual(visual["outer_wall_speed"], ["120"])
        self.assertEqual(visual["outer_wall_acceleration"], ["2000"])
        # Flat-sided 10.1 mm block after a 0.2 mm first layer: 0.16 mm layers fit best.
        low = Mesh([(x, y, z * 10.1 / 20) for x, y, z in box().vertices], box().faces)
        flat = self.catalog.recommend(low, "0.4", "Generic PLA", "Visual")[0][1]
        self.assertEqual(flat["layer_height"], "0.16")
        tilted = self.catalog.recommend(box(5), "0.4", "Generic PLA", "Visual")[0][1]
        self.assertEqual(tilted["layer_height"], "0.12")
        self.assertEqual(tilted["print_settings_id"], "0.16mm Standard @" + MACHINE)
        self.assertEqual(tilted["inherits_group"], ["", "", ""])

    def test_overhang_enables_supports(self):
        # A T: the arms hang horizontally above the bed.
        self.assertFalse(Shape(box()).overhangs(30))
        stand = [(8, 8, 0), (12, 8, 0), (12, 12, 0), (8, 12, 0),
                 (8, 8, 10), (12, 8, 10), (12, 12, 10), (8, 12, 10)]
        top = [(0, 0, 10), (20, 0, 10), (20, 20, 10), (0, 20, 10),
               (0, 0, 14), (20, 0, 14), (20, 20, 14), (0, 20, 14)]
        faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
                 (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
        mesh = Mesh(stand + top, faces + [tuple(i + 8 for i in f) for f in faces])
        config = self.catalog.recommend(mesh, "0.4", "Generic PLA", "Estándar")[0][1]
        self.assertEqual(config["enable_support"], "1")

    def test_template_profile_and_import(self):
        base = ("Creality_Print V7.3.3", {"nozzle_diameter": ["0.4"], "layer_height": "0.16",
                                          "wall_loops": "2", "outer_wall_speed": ["250"]})
        (_, config), _ = template_profile(base, "Visual", box(5))
        self.assertEqual((config["layer_height"], config["outer_wall_speed"]), ("0.12", ["120"]))
        (_, config), _ = template_profile(base, "Estándar", box())
        self.assertEqual(config["layer_height"], "0.16")
        self.assertEqual(base[1]["wall_loops"], "2")

        exported = self.root / "export.zip"
        with ZipFile(exported, "w") as archive:
            archive.writestr("filament/Bobina nueva.json", json.dumps(
                {"name": "Bobina nueva", "inherits": "Generic PLA @" + MACHINE,
                 "nozzle_temperature": ["205"]}))
            archive.writestr("bundle_structure.json", json.dumps({"bundle_id": "x"}))
        import os
        previous = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(self.root / "local")
        try:
            self.assertEqual(import_profiles(exported), [("filament", "Bobina nueva")])
            from k1c.project import own_profiles
            catalog = Catalog(self.root / "profiles", "7.3.3", [own_profiles()])
            config = catalog.recommend(None, "0.4", "★ Bobina nueva", "Estándar")[0][1]
            self.assertEqual(config["nozzle_temperature"], ["205"])
        finally:
            if previous is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = previous


def plate(width=60, depth=40, thin=0.8, thick=3.0, n=30):
    """Lithophane-like relief plate lying flat: thickness varies across X."""
    vertices, faces = [], []
    for side in (0, 1):
        for j in range(n + 1):
            for i in range(n + 1):
                z = 0 if side == 0 else thin + (thick - thin) * (i % 6) / 5
                vertices.append((width * i / n, depth * j / n, z))
    m = n + 1
    for j in range(n):
        for i in range(n):
            a = j*m + i
            faces += [(a, a+m+1, a+1), (a, a+m, a+m+1)]                  # bottom, facing down
            b = a + m*m
            faces += [(b, b+1, b+m+1), (b, b+m+1, b+m)]                  # relief, facing up
    def edge(p, q):  # side wall between bottom edge p-q and the top copies
        faces.extend(((p, q, q + m*m), (p, q + m*m, p + m*m)))
    for i in range(n):
        edge(i + 1, i)                                    # front y=0
        edge(n*m + i, n*m + i + 1)                        # back
        edge(i*m, (i + 1)*m)                              # left x=0
        edge((i + 1)*m + n, i*m + n)                      # right
    return Mesh(vertices, faces)


class Geometry(unittest.TestCase):
    def test_overhang_decides_wall_order(self):
        stand = [(8, 8, 0), (12, 8, 0), (12, 12, 0), (8, 12, 0),
                 (8, 8, 10), (12, 8, 10), (12, 12, 10), (8, 12, 10)]
        top = [(0, 0, 10), (20, 0, 10), (20, 20, 10), (0, 20, 10),
               (0, 0, 14), (20, 0, 14), (20, 20, 14), (0, 20, 14)]
        faces = list(box().faces)
        mesh = Mesh(stand + top, faces + [tuple(i + 8 for i in f) for f in faces])
        base = ("Creality_Print V7.3.3", {"nozzle_diameter": ["0.4"], "layer_height": "0.2",
                                          "wall_loops": "3", "support_threshold_angle": "30"})
        visual = template_profile(base, "Visual", mesh)[0][1]
        self.assertEqual(visual["wall_sequence"], "inner wall/outer wall")
        self.assertEqual(visual["precise_outer_wall"], "1")
        self.assertEqual(visual["enable_support"], "1")

    def test_thin_features_choose_arachne(self):
        self.assertLess(Shape(box()).thin_fraction(1.35), .05)
        fin = Mesh([(x, y, z * 0.04) for x, y, z in box().vertices], box().faces)  # 20x20x0.8 slab
        self.assertGreater(Shape(fin).thin_fraction(1.35), .5)
        base = ("Creality_Print V7.3.3", {"nozzle_diameter": ["0.4"], "layer_height": "0.2",
                                          "wall_loops": "3", "outer_wall_line_width": "0.42"})
        self.assertEqual(template_profile(base, "Visual", fin)[0][1]["wall_generator"], "arachne")

    def test_lithophane_stands_up_and_is_solid(self):
        flat = plate()
        self.assertGreater(Shape(flat).outward * 1, 0)
        standing, turned = stand_up(flat)
        self.assertTrue(turned)
        low, high = standing.bounds()
        size = [round(b - a, 6) for a, b in zip(low, high)]
        self.assertEqual(size, [60, 3, 40])
        self.assertGreater(Shape(standing).outward, 0)  # winding kept: normals still outward
        base = ("Creality_Print V7.3.3", {"nozzle_diameter": ["0.4"], "layer_height": "0.2",
                                          "wall_loops": "3", "outer_wall_speed": ["200"],
                                          "support_threshold_angle": "30"})
        (_, config), notes = template_profile(base, "Litofanía", standing)
        self.assertEqual((config["layer_height"], config["sparse_infill_density"]), ("0.12", "100%"))
        self.assertEqual((config["wall_generator"], config["enable_support"]), ("arachne", "0"))
        self.assertEqual((config["brim_type"], config["outer_wall_speed"]), ("outer_only", ["60"]))
        self.assertEqual(stand_up(standing)[1], False)


class Comparison(unittest.TestCase):
    def test_flat_contact(self):
        points = [(x, y, z) for x in (0, 40) for y in (0, 2) for z in (0, 60)]
        mesh = Mesh(points, [(0, 1, 5), (0, 5, 4), (2, 6, 7), (2, 7, 3)])
        placed, reason = place_flat(mesh)
        self.assertTrue(reason)
        self.assertEqual(placed.bounds()[1][2]-placed.bounds()[0][2], 2)
        self.assertEqual(place_flat(placed)[1], "")
        self.assertEqual(mesh.bounds()[1][2], 60)

    def test_object_settings_and_positions_are_independent(self):
        base = ("Creality_Print V7.3.3", dict(
            printable_area="0x0,220x0,220x220,0x220", printable_height="250", nozzle_diameter=["0.4"],
            layer_height="0.2", sparse_infill_density="15%", wall_loops="2", outer_wall_speed=["200"]))
        mesh = Mesh([(0, 0, 0), (40, 0, 0), (0, 60, 2)], [(0, 1, 2)])
        modes = {name: template_profile(base, name, mesh)[0][1] for name in COMPARE_MODES}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "plate.3mf"
            CrealityAdapter().export(path, mesh, "Test", ("Creality_Print V7.3.3", modes["Estándar"]),
                                     {}, comparison=modes)
            with ZipFile(path) as archive:
                objects = ET.fromstring(archive.read(OBJECTS)).findall("object")
                model = ET.fromstring(archive.read(MODEL))
                settings = json.loads(archive.read(SETTINGS))
            fields = [{m.get("key"): m.get("value") for m in o.findall("metadata")} for o in objects]
            self.assertEqual([o["name"] for o in fields], list(COMPARE_MODES))
            self.assertEqual([o["sparse_infill_density"] for o in fields], ["10%", "20%", "40%", "15%"])
            self.assertEqual(fields[2]["wall_loops"], "6")
            self.assertEqual(fields[3]["wall_sequence"], "inner-outer-inner wall")
            self.assertEqual(fields[3]["outer_wall_speed"], "120")
            self.assertEqual(settings["sparse_infill_pattern"], "cubic")
            self.assertEqual(len({i.get("transform") for i in model.findall(".//{*}item")}), 4)


if __name__ == "__main__":
    unittest.main()
