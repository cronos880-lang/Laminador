"""Desktop application entry point."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import re
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .automatic import Catalog, MODES, apply_mode
from .mesh import load_mesh, place_flat
from .project import CrealityAdapter, installations, open_in_creality, output_file, rectangle
from .viewer import Viewer


class App:
    def __init__(self, root):
        self.root = root
        root.title("K1C Print Optimizer · V0.1")
        root.minsize(1000, 580)
        if root.tk.call("tk", "windowingsystem") == "win32":
            root.state("zoomed")
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.adapter = CrealityAdapter()
        self.mesh = self.source = self.template = self.profile = self.exported = None
        self.executable = self.catalog = None
        self.nozzle, self.material = tk.StringVar(), tk.StringVar()
        self.mode = tk.StringVar(value="Estándar")
        self.active_mode = "Estándar"
        self.mode_edits = {}
        self.orientation = ""
        self.template_base = None
        self.preferences = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state") / "K1CPrintOptimizer" / "seleccion.json"
        self.status = tk.StringVar(value="Listo")
        self.engine = tk.StringVar(value="Buscando Creality Print…")
        self.profile_label = tk.StringVar(value="Elige la boquilla y el filamento que tienes montados.")
        self.analysis = tk.StringVar(value="Importa una pieza para calcular sus dimensiones.")
        self.layer, self.infill, self.holes = (tk.StringVar() for _ in range(3))
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root, padding=16)
        left.grid(row=0, column=0, sticky="ns")
        self.button(left, "Importar STL o 3MF", self.import_mesh)
        for label, variable in (("Boquilla montada (mm)", self.nozzle), ("Filamento de la bobina", self.material)):
            ttk.Label(left, text=label).pack(anchor="w", pady=(8, 2))
            combo = ttk.Combobox(left, textvariable=variable, state="readonly", width=25)
            combo.pack(fill="x")
            if variable is self.nozzle:
                self.nozzle_box = combo
                combo.bind("<<ComboboxSelected>>", self.select_nozzle)
            else:
                self.material_box = combo
                combo.bind("<<ComboboxSelected>>", self.select_material)
        ttk.Label(left, text="Modo de laminado").pack(anchor="w", pady=(8, 2))
        self.mode_box = ttk.Combobox(left, textvariable=self.mode, values=MODES, state="readonly")
        self.mode_box.pack(fill="x")
        self.mode_box.bind("<<ComboboxSelected>>", self.select_mode)
        ttk.Label(left, textvariable=self.profile_label, wraplength=230).pack(fill="x", pady=12)
        self.print_fields = []
        for label, variable in (("Altura de capa (mm)", self.layer), ("Relleno (%)", self.infill)):
            ttk.Label(left, text=label).pack(anchor="w", pady=(8, 2))
            entry = ttk.Entry(left, textvariable=variable, state="disabled")
            entry.pack(fill="x")
            self.print_fields.append(entry)
        advanced = tk.Menu(root)
        file_menu = tk.Menu(advanced, tearoff=False)
        advanced.add_cascade(label="Proyecto", menu=file_menu)
        file_menu.add_command(label="Guardar proyecto", command=self.save)
        file_menu.add_command(label="Abrir proyecto", command=self.restore)
        file_menu.add_command(label="Usar plantilla personal", command=self.import_profile)
        file_menu.add_command(label="Localizar Creality Print", command=self.locate)
        file_menu.add_command(label="Editar ajustes", command=self.edit_settings)
        root.config(menu=advanced)
        for variable in (self.layer, self.infill, self.holes):
            variable.trace_add("write", self.mark_edited)

        self.viewer = Viewer(root)
        self.viewer.grid(row=0, column=1, sticky="nsew")
        right = ttk.Frame(root, padding=16)
        right.grid(row=0, column=2, sticky="ns")
        ttk.Label(right, text="Análisis de la pieza", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(right, textvariable=self.analysis, wraplength=205).pack(fill="x", pady=12)
        ttk.Label(right, textvariable=self.engine, wraplength=205).pack(fill="x", pady=12)

        footer = ttk.Frame(root, padding=12)
        footer.grid(row=1, column=0, columnspan=3, sticky="ew")
        for label, command in (
            ("Guardar 3MF preparado", self.export), ("Comparar 4 modos en una cama", self.compare), ("Abrir en Creality Print", self.open_result),
        ):
            ttk.Button(footer, text=label, command=command).pack(side="left", padx=4)
        ttk.Button(footer, text="Salir", command=root.destroy).pack(side="right", padx=4)
        ttk.Label(root, textvariable=self.status, padding=(16, 5)).grid(
            row=2, column=0, columnspan=3, sticky="ew")
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        self.background("Buscando la instalación…", installations, self.set_installation)

    def button(self, master, label, action):
        ttk.Button(master, text=label, command=action).pack(fill="x", pady=4)

    def mark_edited(self, *_):
        self.exported = None

    def background(self, label, job, done):
        if self.busy:
            return
        self.busy = True
        self.mode_box.configure(state="disabled")
        self.nozzle_box.configure(state="disabled")
        self.material_box.configure(state="disabled")
        for entry in self.print_fields:
            entry.state(["disabled"])
        self.status.set(label)
        future = self.pool.submit(job)

        def poll():
            if not future.done():
                self.root.after(70, poll)
                return
            self.busy = False
            self.mode_box.configure(state="readonly")
            self.nozzle_box.configure(state="readonly")
            self.material_box.configure(state="readonly")
            try:
                result = future.result()
                self.status.set("Listo")
                done(result)
            except Exception as error:
                self.fail(error)
            finally:
                self.refresh_fields()
        self.root.after(70, poll)

    def refresh_fields(self):
        for entry in self.print_fields:
            entry.state(["!disabled"] if self.profile and not self.busy else ["disabled"])
        if self.profile is None:
            self.layer.set("")
            self.infill.set("")

    def fail(self, error):
        logging.exception("Operación fallida")
        self.status.set("Operación fallida")
        messagebox.showerror("K1C Print Optimizer", f"{error}\n\nConsulta el registro si el error se repite.")

    def edit_settings(self):
        if self.busy or self.profile is None:
            return
        box = tk.Toplevel(self.root)
        box.title("Ajustes del proyecto")
        for label, variable in (("Altura de capa (mm)", self.layer), ("Relleno (%)", self.infill),
                                ("Compensación de agujeros (mm)", self.holes)):
            ttk.Label(box, text=label).pack(anchor="w", padx=12)
            ttk.Entry(box, textvariable=variable).pack(padx=12, pady=4)
        ttk.Button(box, text="Cerrar", command=box.destroy).pack(pady=8)
        box.grab_set()

    def locate(self):
        if self.busy:
            return
        name = filedialog.askopenfilename(title="Localiza CrealityPrint.exe",
                                          filetypes=[("Creality Print", "CrealityPrint.exe")])
        if name:
            path = Path(name)
            self.set_installation([(path, path.parent.name)])

    def set_installation(self, found):
        for exe, version in found:
            match = re.search(r"(?<![0-9])7\.[23](?:\.\d+)*(?![0-9])", version)
            directory = exe.parent / "resources" / "profiles"
            if not match or not (directory / "Creality.json").is_file():
                continue
            catalog = Catalog(directory, match.group())
            if not catalog.nozzles:
                continue
            self.executable, self.catalog = exe, catalog
            self.engine.set(f"Creality Print · {version}")
            self.nozzle_box.configure(values=sorted(catalog.nozzles))
            try:
                saved = json.loads(self.preferences.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                saved = {}
            saved = saved if isinstance(saved, dict) else {}
            nozzle = saved.get("nozzle", "0.4")
            if nozzle not in catalog.nozzles:
                nozzle = "0.4" if "0.4" in catalog.nozzles else next(iter(sorted(catalog.nozzles)))
            self.nozzle.set(nozzle)
            self.material.set(saved.get("material", "") if saved.get("material_elegido") is True else "")
            self.select_nozzle()
            return
        self.engine.set("Faltan los perfiles instalados de Creality Print 7.2/7.3. Usa Proyecto → Localizar Creality Print o carga una plantilla personal.")

    def select_mode(self, event=None):
        if self.profile:
            self.remember_fields()
        self.active_mode = self.mode.get()
        self.exported = None
        if self.template:
            self.set_profile(self.template, self.template_base)
            self.restore_fields()
        else:
            self.profile = None
            self.prepare()

    def field_values(self):
        return [self.layer.get(), self.infill.get(), self.holes.get()]

    def remember_fields(self):
        defaults = self.profile[1]
        suggested = [str(defaults.get("layer_height", "")),
                     str(defaults.get("sparse_infill_density", "")).rstrip("%"), ""]
        self.mode_edits[self.active_mode] = [value if value != initial else None
                                            for value, initial in zip(self.field_values(), suggested)]

    def restore_fields(self):
        for variable, value in zip((self.layer, self.infill, self.holes),
                                   self.mode_edits.get(self.active_mode, [])):
            if value is not None:
                variable.set(value)

    def select_nozzle(self, event=None):
        self.mode_edits.clear()
        materials = self.catalog.materials(self.nozzle.get())
        self.material_box.configure(values=materials)
        material = self.material.get()
        if material not in materials:
            material = ""
        self.material.set(material)
        self.profile = self.template = self.exported = self.viewer.bed = None
        self.viewer.schedule()
        self.refresh_fields()
        self.profile_label.set("Elige el filamento de la bobina.")
        if material:
            self.select_material()

    def select_material(self, event=None):
        self.mode_edits.clear()
        self.profile = self.exported = self.template = None
        try:
            self.preferences.parent.mkdir(parents=True, exist_ok=True)
            self.preferences.write_text(json.dumps({"nozzle": self.nozzle.get(),
                                                    "material": self.material.get(), "material_elegido": True}), encoding="utf-8")
        except OSError:
            logging.exception("No se pudo recordar la selección")
        self.prepare()

    def prepare(self):
        if self.busy or not self.catalog or not self.material.get():
            return
        mesh = self.mesh
        nozzle, material, mode = self.nozzle.get(), self.material.get(), self.mode.get()
        def apply(result):
            profile, reason = result
            self.set_profile(None, profile)
            self.restore_fields()
            if mesh is None:
                self.analysis.set(reason)
            else:
                self.analyze()
                self.analysis.set(self.analysis.get() + "\n\n" + reason)
        self.background("Preparando los ajustes de la pieza…",
                        lambda: self.catalog.recommend(mesh, nozzle, material, mode), apply)

    def import_mesh(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[("Modelos STL y 3MF", ("*.stl", "*.3mf"))])
        if path:
            def read():
                mesh = load_mesh(path)
                return place_flat(mesh) if Path(path).suffix.lower() == ".stl" else (mesh, "")
            def apply(result):
                mesh, self.orientation = result
                if self.mesh is None and self.profile:
                    self.remember_fields()
                elif self.mesh is not None:
                    self.mode_edits.clear()
                self.set_mesh(path, mesh)
            self.background("Validando geometría…", read, apply)

    def set_mesh(self, path, mesh, prepare=True):
        self.source, self.mesh, self.exported = Path(path), mesh, None
        self.viewer.show(mesh)
        self.analyze()
        if prepare and not self.template:
            self.profile_label.set("Preparando la pieza…" if self.material.get() else "Elige la boquilla y el filamento.")
            self.profile = None
            self.prepare()

    def import_profile(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(title="Proyecto guardado en Creality Print",
                                          filetypes=[("Proyecto 3MF", "*.3mf")])
        if path:
            self.mode_edits.clear()
            self.background("Leyendo perfiles…", lambda: self.adapter.read_profile(path),
                            lambda profile: self.set_profile(path, profile))

    def set_profile(self, path, profile):
        if path:
            self.template_base = profile
            app_name, base = profile
            profile = (app_name, apply_mode(dict(base), self.mode.get()))
        application, config = profile
        xs, ys, _ = rectangle(config)
        self.template, self.profile = Path(path) if path else None, profile
        if path:
            self.material.set("")
            self.nozzle.set("")
        self.viewer.bed = xs[1]-xs[0], ys[1]-ys[0]
        self.viewer.schedule()
        self.layer.set(str(config.get("layer_height", "")))
        self.infill.set(str(config.get("sparse_infill_density", "")).rstrip("%"))
        self.holes.set("")
        self.profile_label.set(
            f"Creality K1C · {config['nozzle_diameter'][0]} mm\n"
            f"{config['filament_type'][0]} · {config['filament_settings_id'][0]}\n"
            f"{config.get('wall_loops', '—')} paredes · "
            f"Soportes {'activados' if config.get('enable_support') == '1' else 'desactivados'}"
        )

    def analyze(self):
        if self.mesh is None:
            return
        lo, hi = self.viewer.bounds
        size = " × ".join(f"{b-a:.2f}" for a, b in zip(lo, hi))
        self.analysis.set(f"{self.source.name}\n\nDimensiones XYZ\n{size} mm\n\n"
                          f"{len(self.mesh.faces):,} triángulos\n\n"
                          + (self.orientation or "Se conserva la orientación original."))

    def changes(self):
        return self.parse_fields(self.profile[1], self.field_values())

    @staticmethod
    def parse_fields(config, fields):
        layer_text, infill_text, holes = fields
        try:
            layer = float(layer_text.replace(",", "."))
            infill = float(infill_text.replace(",", "."))
        except ValueError:
            raise ValueError("Introduce un número en la altura de capa y en el relleno.") from None
        nozzle = float(config["nozzle_diameter"][0])
        if not 0 < layer <= nozzle:
            raise ValueError(f"La altura de capa debe ser mayor que cero y como máximo {nozzle:g} mm.")
        if not 0 <= infill <= 100:
            raise ValueError("El relleno debe estar entre 0 y 100 %.")
        changes = {"layer_height": f"{layer:g}", "sparse_infill_density": f"{infill:g}%"}
        if holes.strip():
            from math import isfinite

            compensation = float(holes.replace(",", "."))
            if not isfinite(compensation):
                raise ValueError("La compensación dimensional debe ser un número finito.")
            changes["xy_hole_compensation"] = f"{compensation:g}"
        return changes

    def compare(self):
        if self.busy:
            return
        if not self.mesh or not self.profile:
            messagebox.showinfo("Comparativa", "Importa la pieza y selecciona la boquilla y el material.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".3mf",
                                           initialfile=self.source.stem + "-cuatro-modos.3mf",
                                           filetypes=[("Comparativa 3MF", "*.3mf")])
        if not path:
            return
        nozzle, material = self.nozzle.get(), self.material.get()
        edits = {**self.mode_edits, self.mode.get(): self.field_values()}
        def generate():
            configs = {}
            for mode in MODES:
                if self.template:
                    application, base = self.template_base
                    config = apply_mode(dict(base), mode)
                else:
                    (application, config), _ = self.catalog.recommend(self.mesh, nozzle, material, mode)
                if mode in edits:
                    defaults = [str(config["layer_height"]), str(config["sparse_infill_density"]).rstrip("%"), ""]
                    fields = [v if v is not None else default for v, default in zip(edits[mode], defaults)]
                    config.update(self.parse_fields(config, fields))
                configs[mode] = config
            self.adapter.export(path, self.mesh, self.source.stem,
                                (application, configs["Estándar"]), {}, comparison=configs)

        def ready(_):
            self.status.set(f"Comparativa guardada en {path}")
            if messagebox.askyesno("Comparativa guardada", "¿Abrir las cuatro piezas en Creality Print?"):
                if self.executable:
                    open_in_creality(self.executable, path)
                else:
                    messagebox.showinfo("Comparativa", f"Abre este archivo en Creality Print:\n{path}")
        self.background("Preparando cuatro objetos con sus ajustes…", generate, ready)

    def export(self, open_after=False):
        if self.busy:
            return
        if self.mesh is None or self.profile is None:
            messagebox.showinfo("Generar 3MF", "Carga la pieza y elige tu boquilla y filamento.")
            return
        try:
            changes = self.changes()
        except ValueError as error:
            messagebox.showerror("Ajustes de impresión", str(error))
            return
        path = filedialog.asksaveasfilename(defaultextension=".3mf",
                                           initialfile=self.source.stem + "-k1c.3mf",
                                           filetypes=[("Proyecto 3MF", "*.3mf")])
        if path:
            mesh, name, profile = self.mesh, self.source.stem, self.profile
            self.background("Generando proyecto 3MF…",
                            lambda: self.adapter.export(path, mesh, name, profile, changes),
                            lambda _: self.export_complete(path, changes, open_after))

    def export_complete(self, path, changes, open_after):
        try:
            current = self.changes()
        except ValueError:
            current = None
        self.exported = Path(path) if current == changes else None
        self.status.set(f"Archivo guardado en {path}")
        if open_after and self.exported:
            self.open_result()

    def open_result(self):
        if self.busy:
            return
        if self.exported is None:
            self.export(open_after=True)
            return
        if self.executable is None:
            selected = filedialog.askopenfilename(title="Selecciona CrealityPrint.exe",
                                                  filetypes=[("CrealityPrint.exe", "CrealityPrint.exe")])
            if not selected:
                return
            self.executable = Path(selected)
        try:
            open_in_creality(self.executable, self.exported)
        except (OSError, ValueError) as error:
            self.executable = None
            self.fail(error)

    def save(self):
        if self.busy or self.source is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".k1c.json",
                                           filetypes=[("Proyecto K1C", "*.k1c.json")])
        if not path:
            return
        data = {"schema": 1, "mode": self.mode.get(), "flat": bool(self.orientation),
                "mode_edits": {**self.mode_edits, self.mode.get(): self.field_values()}, "source": str(self.source),
                "nozzle": self.nozzle.get(), "material": self.material.get(),
                "template": str(self.template) if self.template else None,
                "layer": self.layer.get(), "infill": self.infill.get(), "holes": self.holes.get()}
        try:
            output_file(path, lambda stream: stream.write(json.dumps(data, ensure_ascii=False,
                                                                       indent=2).encode("utf-8")))
            self.status.set(f"Proyecto guardado en {path}")
        except OSError as error:
            self.fail(error)

    def restore(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[("Proyecto K1C", "*.k1c.json")])
        if not path:
            return

        def read():
            project = Path(path)
            if project.stat().st_size > 64 * 1024:
                raise ValueError("El archivo de proyecto supera 64 KiB.")
            data = json.loads(project.read_text(encoding="utf-8"))
            if data["schema"] != 1 or not all(isinstance(data[key], str)
                                             for key in ("source", "layer", "infill", "holes")):
                raise ValueError("Formato de proyecto incompatible.")
            mode = data.get("mode", "Visual")
            edits = data.get("mode_edits", {})
            if (mode not in MODES or not isinstance(edits, dict)
                    or any(k not in MODES or not isinstance(v, list) or len(v) != 3
                           or not all(s is None or isinstance(s, str) for s in v) for k, v in edits.items())):
                raise ValueError("Ajustes de modo inválidos.")
            mesh = load_mesh(data["source"])
            mesh, orientation = place_flat(mesh) if data.get("flat") else (mesh, "")
            profile = self.adapter.read_profile(data["template"]) if data["template"] else None
            if not profile and data.get("material"):
                if not self.catalog:
                    raise ValueError("Localiza Creality Print para recuperar los perfiles de este proyecto.")
                profile, _ = self.catalog.recommend(mesh, data["nozzle"], data["material"], mode)
            return data, mesh, profile, orientation

        def apply(result):
            data, mesh, profile, self.orientation = result
            self.active_mode = data.get("mode", "Visual")
            self.mode.set(self.active_mode)
            self.mode_edits = data.get("mode_edits", {})
            self.nozzle.set(data.get("nozzle", ""))
            self.material.set(data.get("material", ""))
            if self.catalog and self.nozzle.get() in self.catalog.nozzles:
                self.material_box.configure(values=self.catalog.materials(self.nozzle.get()))
            if profile:
                self.set_profile(data["template"], profile)
            else:
                self.profile = self.template = self.viewer.bed = None
                self.profile_label.set("Elige la boquilla y el filamento que tienes montados.")
            self.set_mesh(data["source"], mesh, prepare=False)
            self.layer.set(data["layer"])
            self.infill.set(data["infill"])
            self.holes.set(data["holes"])

        self.background("Abriendo proyecto…", read, apply)


def main():
    import os
    from logging.handlers import RotatingFileHandler

    log_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state") / "K1CPrintOptimizer"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "diagnostico.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    root = tk.Tk()
    app = App(root)
    try:
        root.mainloop()
    finally:
        app.pool.shutdown(cancel_futures=True)


if __name__ == "__main__":
    main()
