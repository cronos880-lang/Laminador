import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from k1c.mesh import CORE, MODEL_REL, Mesh, load_mesh, xml
from k1c.project import CrealityAdapter, MODEL, OBJECTS, SETTINGS


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / "piece.stl"
        self.source.write_bytes(bytes(80) + struct.pack(
            "<I12fH", 1, 0, 0, 1, 0, 0, 0, 20, 0, 0, 0, 10, 0, 0
        ))
        self.config = {
            "printer_model": "Creality K1C",
            "printable_area": "0x0,220x0,220x220,0x220",
            "printable_height": "250",
            "filament_type": ["PETG"],
            "filament_settings_id": ["PETG de prueba"],
            "nozzle_diameter": ["0.4"],
            "nozzle_temperature": ["235"],
            "layer_height": "0.2",
            "sparse_infill_density": "15%",
        }
        self.adapter = CrealityAdapter()

    def template(self, version="7.3.3"):
        path = self.folder / "template.3mf"
        with ZipFile(path, "w") as archive:
            archive.writestr(MODEL, f'<model xmlns="{CORE}"><metadata name="Application">'
                             f'Creality_Print V{version} Release</metadata></model>')
            archive.writestr(SETTINGS, json.dumps(self.config))
        return path

    def test_export_and_reimport(self):
        for version in ("7.2.1", "7.3.3"):
            with self.subTest(version=version):
                template = self.template(version)
                original = template.read_bytes()
                profile = self.adapter.read_profile(str(template))
                result = self.folder / f"{version}.3mf"
                mesh = load_mesh(self.source)
                changes = {"layer_height": "0.16", "sparse_infill_density": "25%",
                           "xy_hole_compensation": "0.05"}
                self.adapter.export(result, mesh, "Pieza & base", profile, changes)
                with ZipFile(result) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(json.loads(archive.read(SETTINGS)), self.config | changes)
                    self.assertEqual(xml(archive.read(OBJECTS)).find("object/metadata").get("value"),
                                     "Pieza & base")
                    self.assertFalse(any("gcode" in name for name in archive.namelist()))
                self.assertEqual(load_mesh(result).bounds(), ((100, 105, 0), (120, 115, 0)))
                self.assertEqual(self.adapter.read_profile(result)[1], self.config | changes)
                self.assertEqual(template.read_bytes(), original)
                with self.assertRaises(FileExistsError):
                    self.adapter.export(result, mesh, "other", profile, {})

    def test_ascii_stl_and_invalid_input(self):
        self.source.write_text("""solid example
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 0 0
vertex 0 1 0
endloop
endfacet
endsolid example
""")
        self.assertEqual(load_mesh(self.source).bounds(), ((0, 0, 0), (1, 1, 0)))
        self.source.write_text("invalid")
        with self.assertRaises(ValueError):
            load_mesh(self.source)

    def test_multifilament_and_overflow_are_rejected(self):
        self.config["filament_type"].append("PLA")
        with self.assertRaises(ValueError):
            self.adapter.read_profile(self.template())
        profile = "Creality_Print V7.3.3", {**self.config, "filament_type": ["PETG"]}
        mesh = Mesh([(0, 0, 0), (221, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        result = self.folder / "oversize.3mf"
        with self.assertRaises(ValueError):
            self.adapter.export(result, mesh, "large", profile, {})
        self.assertFalse(result.exists())

    def test_rejects_entity_declaration_and_cyclic_components(self):
        with self.assertRaises(ValueError):
            xml(b'<!DOCTYPE model [<!ENTITY x "x">]><model>&x;</model>')
        result = self.folder / "cycle.3mf"
        with ZipFile(result, "w") as archive:
            archive.writestr("_rels/.rels",
                             f'<Relationships><Relationship Type="{MODEL_REL}" Target="/{MODEL}"/></Relationships>')
            archive.writestr(MODEL, f'<model xmlns="{CORE}"><resources><object id="1">'
                             '<components><component objectid="1"/></components></object>'
                             '</resources><build><item objectid="1"/></build></model>')
        with self.assertRaises(ValueError):
            load_mesh(result)


if __name__ == "__main__":
    unittest.main()
