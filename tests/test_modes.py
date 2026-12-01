from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from k1c.automatic import MODES, apply_mode
from k1c.mesh import Mesh, place_flat
from k1c.project import CrealityAdapter, MODEL, OBJECTS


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
        base = dict(printable_area="0x0,220x0,220x220,0x220", printable_height="250",
                    layer_height="0.2", sparse_infill_density="15%", wall_loops="2")
        modes = {name: apply_mode(base.copy(), name) for name in MODES}
        modes["Visual"]["layer_height"] = "0.12"
        mesh = Mesh([(0, 0, 0), (40, 0, 0), (0, 60, 2)], [(0, 1, 2)])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "plate.3mf"
            CrealityAdapter().export(path, mesh, "Test", ("Creality_Print V7.3.3", modes["Estándar"]),
                                     {}, comparison=modes)
            with ZipFile(path) as archive:
                objects = ET.fromstring(archive.read(OBJECTS)).findall("object")
                model = ET.fromstring(archive.read(MODEL))
            fields = [{m.get("key"): m.get("value") for m in o.findall("metadata")} for o in objects]
            self.assertEqual([o["name"] for o in fields], list(MODES))
            self.assertEqual([o["sparse_infill_density"] for o in fields], ["10%", "35%", "45%", "15%"])
            self.assertEqual(fields[2]["wall_loops"], "4")
            self.assertEqual(fields[3]["layer_height"], "0.12")
            self.assertEqual(len({i.get("transform") for i in model.findall(".//{*}item")}), 4)
